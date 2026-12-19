"""Runs one ServiceJob: asks the AI engines, stores the answers, and records what every call cost.

The engine logic itself (asking each assistant, analysing answers, grading, auditing, planning) is the
existing code in app/, reused unchanged. This module adds organisations, plan limits, storage and the
cost ledger. A job either finishes or fails with a reason staff can act on; nothing is skipped quietly.
"""
from __future__ import annotations

import contextvars
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from app import advisor, analyzer, auditor, engines as engine_mod, factcheck, usage
from billing.models import live_subscription

from . import costs
from .limits import FACTS_PER_CHECK, LimitError, allowance
from .models import AICall, FactCheckAnswer, ServiceJob, TrackingAnswer

log = logging.getLogger(__name__)

STALE_AFTER = timedelta(hours=2)

# engine name: (function in app/engines.py, environment variables that enable it)
ENGINES = {
    "claude": ("ask_claude", ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")),
    "chatgpt": ("ask_openai", ("OPENAI_API_KEY",)),
    "perplexity": ("ask_perplexity", ("PERPLEXITY_API_KEY",)),
    "gemini": ("ask_gemini", ("GEMINI_API_KEY",)),
}


class JobError(Exception):
    """The job cannot finish; the message says why and what to fix (shown to staff, not customers)."""


def configured_engines() -> dict:
    """Every engine in settings.SERVICE_ENGINES, or an error naming the missing keys. Never a partial set."""
    missing = [name for name in settings.SERVICE_ENGINES
               if not any(os.getenv(var) for var in ENGINES[name][1])]
    if missing:
        raise JobError("Missing API keys for: " + ", ".join(
            f"{name} ({' or '.join(ENGINES[name][1])})" for name in missing))
    return {name: getattr(engine_mod, ENGINES[name][0]) for name in settings.SERVICE_ENGINES}


def _profile(organisation):
    profile = getattr(organisation, "service_profile", None)
    if profile is None:
        raise JobError("The customer has not filled in the setup form yet (no service profile).")
    return profile


def _parallel(fn, items):
    """Run fn over items in threads. Each task runs in a copy of THIS thread's context, taken here before
    submitting, so the AI usage it records reaches the job's ledger."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(contextvars.copy_context().run, fn, item) for item in items]
        return [f.result() for f in futures]


def _split(names: str) -> list[str]:
    return [n.strip() for n in names.split(",") if n.strip()]


# ------------------------------------------------------------------ the four kinds of job
def run_track(job: ServiceJob) -> None:
    org = job.organisation
    profile = _profile(org)
    limit = allowance(org, "questions_per_week", allow_lapsed=job.requested_by_id is not None)
    active = list(org.tracked_questions.filter(active=True))
    questions = active[:limit]
    if not questions:
        raise JobError("No tracked questions yet. Add them with: manage.py service questions --add")
    engines = configured_engines()
    competitors = profile.competitor_list()
    aliases = _split(profile.other_names)

    def work(pair):
        q, (name, ask) = pair
        ans = ask(q.text)
        metrics = (analyzer.analyze(ans.text, ans.citations, profile.brand_name, aliases, profile.website,
                                    competitors) if not ans.error else
                   {"mentioned": False, "cited": False, "position": None, "sentiment": None,
                    "competitors_mentioned": []})
        return {"question": q, "prompt_text": q.text, "engine": name, "answer": ans.text,
                "citations": ans.citations, "error": ans.error, **metrics}

    results = _parallel(work, [(q, e) for q in questions for e in engines.items()])
    TrackingAnswer.objects.bulk_create(TrackingAnswer(
        job=job, question=r["question"], question_text=r["prompt_text"], engine=r["engine"],
        answer=r["answer"] or "", citations=r["citations"], mentioned=r["mentioned"], cited=r["cited"],
        position=r["position"], sentiment=r["sentiment"] or "",
        competitors_mentioned=r["competitors_mentioned"], error=r["error"] or "") for r in results)
    summary = analyzer.summarize(results, competitors)
    summary["over_limit"] = max(0, len(active) - limit)
    job.result = summary
    if summary["answers"] == 0:
        raise JobError("Every AI call failed. First error: " + next(r["error"] for r in results if r["error"]))


def run_factcheck(job: ServiceJob) -> None:
    org = job.organisation
    profile = _profile(org)
    facts = list(org.facts.filter(approved=True).exclude(answer="")[:FACTS_PER_CHECK])
    if not facts:
        raise JobError("No approved facts yet. Draft and approve them with: manage.py service facts")
    engines = configured_engines()
    sheet = [{"question": f.question, "answer": f.answer} for f in facts]

    def work(pair):
        fact, (name, ask) = pair
        base = {"fact": fact, "question": fact.question, "expected": fact.answer, "engine": name,
                "answer": "", "citations": [], "verdict": None, "explanation": "", "wrong_claims": []}
        ans = ask(fact.question)
        if ans.error:
            return base | {"error": ans.error}
        base |= {"answer": ans.text, "citations": ans.citations}
        try:
            g = factcheck.grade(profile.brand_name, sheet, fact.question, fact.answer, ans.text)
        except Exception as e:  # noqa: BLE001 - recorded on the answer and counted as an error
            return base | {"error": f"Grading failed: {type(e).__name__}: {e}"}
        return base | {"verdict": g["verdict"], "explanation": g["explanation"],
                       "wrong_claims": g["wrong_claims"], "error": None}

    results = _parallel(work, [(f, e) for f in facts for e in engines.items()])
    FactCheckAnswer.objects.bulk_create(FactCheckAnswer(
        job=job, fact=r["fact"], question=r["question"], expected=r["expected"], engine=r["engine"],
        answer=r["answer"], citations=r["citations"], verdict=r["verdict"] or "",
        explanation=r["explanation"], wrong_claims=r["wrong_claims"], error=r["error"] or "") for r in results)
    job.result = factcheck.summarize(results)
    if job.result["answers"] == 0:
        raise JobError("Every AI call failed. First error: " + next(r["error"] for r in results if r["error"]))


def run_audit_plan(job: ServiceJob) -> None:
    org = job.organisation
    profile = _profile(org)
    data = auditor.audit(profile.website, public=True)   # SSRF guard on: public addresses only
    if data.get("error"):
        raise JobError(f"Website audit of {data.get('url')} failed: {data['error']}")
    last_track = (org.service_jobs.filter(kind=ServiceJob.Kind.TRACK, status=ServiceJob.Status.DONE)
                  .order_by("-finished_at").first())
    client_row = {"brand": profile.brand_name, "domain": profile.website, "industry": profile.industry,
                  "competitors": ", ".join(profile.competitor_list())}
    plan = advisor.action_plan(client_row, data, last_track.result if last_track else None)
    job.result = {k: v for k, v in data.items() if k != "page_text"} | {"page_excerpt": data.get("page_text", "")[:8000]}
    if not plan.strip() or plan.startswith("_The model declined"):
        raise JobError("Claude did not write the action plan (declined or empty). The audit is saved.")
    job.output_text = plan


def run_report(job: ServiceJob) -> None:
    """Summarises one calendar month (period_key YYYY-MM; a manual run reports this month). No AI calls."""
    org = job.organisation
    if job.period_key.startswith("manual-"):
        now = timezone.localtime()
        year, month = now.year, now.month
    else:
        year, month = (int(x) for x in job.period_key.split("-")[:2])
    done = list(org.service_jobs.filter(status=ServiceJob.Status.DONE, finished_at__year=year,
                                        finished_at__month=month)
                .exclude(kind=ServiceJob.Kind.REPORT).order_by("finished_at"))
    if not done:
        raise JobError(f"Nothing finished in {year}-{month:02d}, so there is nothing to report.")
    keep = ("visibility", "citation_rate", "share_of_voice", "avg_position", "answers", "errors")
    tracks = [{"period": j.period_key, **{k: j.result.get(k) for k in keep}}
              for j in done if j.kind == ServiceJob.Kind.TRACK]
    checks = [{"period": j.period_key, "accuracy": j.result.get("accuracy"),
               "wrong_answers": j.result.get("wrong_answers")} for j in done if j.kind == ServiceJob.Kind.FACTCHECK]
    last_track = next((j for j in reversed(done) if j.kind == ServiceJob.Kind.TRACK), None)
    plan = next((j for j in reversed(done) if j.kind == ServiceJob.Kind.AUDIT_PLAN), None)
    job.result = {
        "month": f"{year}-{month:02d}",
        "tracking": tracks,
        "latest_tracking": last_track.result if last_track else None,
        "factchecks": checks,
        "audit_score": plan.result.get("score") if plan else None,
        "plan_job_id": plan.pk if plan else None,
    }


RUNNERS = {
    ServiceJob.Kind.TRACK: run_track,
    ServiceJob.Kind.FACTCHECK: run_factcheck,
    ServiceJob.Kind.AUDIT_PLAN: run_audit_plan,
    ServiceJob.Kind.REPORT: run_report,
}


# ------------------------------------------------------------------ running and the cost ledger
def record_calls(organisation, job: ServiceJob | None, kind: str, calls: list[dict]) -> None:
    AICall.objects.bulk_create(AICall(
        organisation=organisation, job=job, kind=kind, provider=c["provider"], model=c["model"][:80],
        input_tokens=c["input_tokens"], output_tokens=c["output_tokens"], searches=c["searches"],
        usage_missing=c["usage_missing"],
        cost_micro_usd=costs.cost_micro_usd(c["model"], c["input_tokens"], c["output_tokens"], c["searches"]),
    ) for c in calls)


def claim_next() -> ServiceJob | None:
    """Take the oldest queued job. Safe with several workers: a locked row is skipped, not shared."""
    with transaction.atomic():
        job = (ServiceJob.objects.select_for_update(skip_locked=True)
               .filter(status=ServiceJob.Status.QUEUED).order_by("created_at").first())
        if job is None:
            return None
        job.status, job.started_at = ServiceJob.Status.RUNNING, timezone.now()
        job.save(update_fields=["status", "started_at"])
    return job


def run(job: ServiceJob) -> ServiceJob:
    """Run a claimed (RUNNING) job to DONE, FAILED or SKIPPED."""
    if job.requested_by_id is None and live_subscription(job.organisation) is None:
        job.status, job.error = ServiceJob.Status.SKIPPED, "The subscription is no longer live."
    else:
        try:
            with usage.collect() as calls:
                try:
                    RUNNERS[job.kind](job)
                finally:
                    record_calls(job.organisation, job, job.kind, calls)
        except (JobError, LimitError) as e:
            job.status, job.error = ServiceJob.Status.FAILED, str(e)
        except Exception as e:  # noqa: BLE001 - kept on the job for staff, and logged with the traceback
            log.exception("service job %s failed", job.pk)
            job.status, job.error = ServiceJob.Status.FAILED, f"Unexpected error: {type(e).__name__}: {e}"
        else:
            job.status = ServiceJob.Status.DONE
    job.finished_at = timezone.now()
    job.save(update_fields=["status", "error", "result", "output_text", "finished_at"])
    return job


def fail_stale(now=None) -> int:
    """A job left RUNNING by a stopped worker is failed, not retried, so nothing is paid for twice."""
    now = now or timezone.now()
    return ServiceJob.objects.filter(status=ServiceJob.Status.RUNNING, started_at__lt=now - STALE_AFTER).update(
        status=ServiceJob.Status.FAILED, finished_at=now,
        error="The worker stopped during this job. It was not retried automatically; run it again by hand if needed.")
