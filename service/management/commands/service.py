"""Staff tools for the service engine, until the staff console (Phase 5). Every change is audit-logged.

    manage.py service run --org 7 --kind track --staff you@example.com [--force]
    manage.py service questions --org 7 [--add "best dentist in Pune" ...] [--suggest] [--deactivate 12]
              --staff you@example.com
    manage.py service facts --org 7 [--add "What are your hours?" "9–6, Mon–Sat"] [--draft] [--approve all|ID]
              --staff you@example.com
Without changes, `questions` and `facts` only list. `run` ignores the schedule and spends real money.
"""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum
from django.utils import timezone

from accounts.models import Organisation, User
from accounts.signals import record
from app import advisor, auditor, factcheck, usage
from billing.models import live_subscription
from service import jobs
from service.limits import FACTS_PER_CHECK, LimitError, add_fact, add_questions, allowance
from service.models import ServiceJob


class Command(BaseCommand):
    help = "Run service jobs and manage tracked questions and fact sheets by hand."

    def add_arguments(self, parser):
        sub = parser.add_subparsers(dest="action", required=True)
        for name in ("run", "questions", "facts"):
            p = sub.add_parser(name)
            p.add_argument("--org", type=int, required=True, help="Organisation id")
            p.add_argument("--staff", help="Your staff email (required for any change)")
            if name == "run":
                p.add_argument("--kind", required=True, choices=ServiceJob.Kind.values)
                p.add_argument("--force", action="store_true", help="Run even without a live subscription")
            if name == "questions":
                p.add_argument("--add", nargs="+", default=[])
                p.add_argument("--suggest", action="store_true", help="Claude drafts questions up to the plan limit")
                p.add_argument("--deactivate", type=int, nargs="+", default=[])
            if name == "facts":
                p.add_argument("--add", nargs=2, metavar=("QUESTION", "ANSWER"))
                p.add_argument("--draft", action="store_true", help="Claude drafts facts from the website")
                p.add_argument("--approve", nargs="+", default=[], help="Fact ids, or 'all'")

    def handle(self, *args, action, org, staff=None, **opts):
        try:
            self.org = Organisation.objects.get(pk=org)
        except Organisation.DoesNotExist:
            raise CommandError(f"No organisation with id {org}") from None
        self.staff_email = staff
        try:
            getattr(self, f"do_{action}")(**opts)
        except LimitError as e:
            raise CommandError(str(e)) from None

    def staff_user(self) -> User:
        user = User.objects.filter(email__iexact=self.staff_email or "", is_staff=True, is_active=True).first()
        if user is None:
            raise CommandError("Pass --staff with the email of an active staff account.")
        return user

    def log(self, action, **detail):
        record(action, user=self.staff_user(), organisation=self.org.pk, **detail)

    # ------------------------------------------------------------------ run
    def do_run(self, kind, force=False, **_):
        user = self.staff_user()
        if live_subscription(self.org) is None and not force:
            raise CommandError("This organisation has no live subscription. Add --force to run it anyway.")
        job = ServiceJob.objects.create(organisation=self.org, kind=kind, requested_by=user,
                                        status=ServiceJob.Status.RUNNING, started_at=timezone.now(),
                                        period_key=f"manual-{timezone.now():%Y%m%d-%H%M%S-%f}")
        self.log("service_job_manual", kind=kind, job=job.pk)
        job = jobs.run(job)
        cost = job.ai_calls.aggregate(c=Sum("cost_micro_usd"))["c"] or 0
        self.stdout.write(f"Job {job.pk}: {job.status}{' - ' + job.error if job.error else ''}")
        self.stdout.write(f"AI calls: {job.ai_calls.count()}, estimated cost ${cost / 1_000_000:.4f}")
        self.stdout.write(json.dumps(job.result, indent=1, default=str)[:4000])

    # ------------------------------------------------------------------ questions
    def do_questions(self, add, suggest, deactivate, **_):
        if add:
            self.staff_user()
            created = add_questions(self.org, add)
            self.log("service_questions_added", count=len(created))
        if suggest:
            self.staff_user()
            profile = jobs._profile(self.org)
            room = allowance(self.org, "questions_per_week") - self.org.tracked_questions.filter(active=True).count()
            if room <= 0:
                raise CommandError("The plan's question limit is already reached.")
            with usage.collect() as calls:
                try:
                    texts = advisor.suggest_prompts(profile.brand_name, profile.industry, profile.website, n=room)
                finally:
                    jobs.record_calls(self.org, None, "suggest_questions", calls)
            created = add_questions(self.org, [t[:300] for t in texts][:room])
            self.log("service_questions_suggested", count=len(created))
        if deactivate:
            self.staff_user()
            n = self.org.tracked_questions.filter(pk__in=deactivate).update(active=False)
            self.log("service_questions_deactivated", count=n)
        for q in self.org.tracked_questions.all():
            self.stdout.write(f"{q.pk:>6}  {'active ' if q.active else 'off    '} {q.text}")

    # ------------------------------------------------------------------ facts
    def do_facts(self, add, draft, approve, **_):
        if add:
            self.staff_user()
            add_fact(self.org, *add, approved=False)
            self.log("service_fact_added")
        if draft:
            self.staff_user()
            profile = jobs._profile(self.org)
            room = FACTS_PER_CHECK - self.org.facts.count()
            if room <= 0:
                raise CommandError(f"The fact sheet already holds {FACTS_PER_CHECK} facts.")
            page = auditor.audit(profile.website, public=True)   # SSRF guard on
            if page.get("error"):
                raise CommandError(f"Could not read {page.get('url')}: {page['error']}")
            with usage.collect() as calls:
                try:
                    drafted = factcheck.draft_fact_sheet(profile.brand_name, profile.website, page["page_text"])
                finally:
                    jobs.record_calls(self.org, None, "draft_facts", calls)
            for f in drafted[:room]:
                add_fact(self.org, f["question"][:500], f["answer"][:2000], approved=False)
            self.log("service_facts_drafted", count=min(room, len(drafted)))
        if approve:
            self.staff_user()
            facts = self.org.facts.all() if approve == ["all"] else self.org.facts.filter(
                pk__in=[int(a) for a in approve if a.isdigit()])
            n = facts.update(approved=True)
            self.log("service_facts_approved", count=n)
        for f in self.org.facts.all():
            self.stdout.write(f"{f.pk:>6}  {'approved' if f.approved else 'draft   '}  {f.question}  ->  {f.answer}")
