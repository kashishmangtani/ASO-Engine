"""Run the report evals: `python manage.py run_evals` (free, checks the cases scan) or `--real` (calls Claude).

--real sends each of the ten cases to the report model once, scores every answer with evals/score.py, saves the
answers under evals/results/ (not committed), and stops before the run could cost more than --max-usd.
It reads ANTHROPIC_API_KEY like the app does and makes no database writes.
"""
import json
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from app import llm
from core import ai_budget, report
from evals import cases, score

RESULTS = Path(settings.BASE_DIR) / "evals" / "results"


class Command(BaseCommand):
    help = "Score the paid-report prompt against the ten eval cases."

    def add_arguments(self, parser):
        parser.add_argument("--real", action="store_true", help="Call Claude (costs money; see --max-usd).")
        parser.add_argument("--model", default=None, help="Model to test (default AUDIT_REPORT_MODEL).")
        parser.add_argument("--max-usd", type=float, default=0.50, help="Stop before spending more than this.")

    def handle(self, *args, real=False, model=None, max_usd=0.50, **options):
        model = model or settings.AUDIT_REPORT_MODEL
        if model not in settings.AI_MODEL_PRICES:
            raise CommandError(f"{model} has no price in AI_MODEL_PRICES")
        loaded = cases.load()
        if not real:
            for name, data in loaded.items():
                self.stdout.write(f"{name}: {len(data['checks'])} checks, score {data['score']}, "
                                  f"prompt {len(report.build_prompt(data))} characters")
            self.stdout.write("Scan only. Add --real to call Claude and score its answers.")
            return
        if not llm.claude_enabled():
            raise CommandError("ANTHROPIC_API_KEY is not set")

        spent, failures, answers = 0, 0, {}
        cap = round(max_usd * 1_000_000)
        for name, data in loaded.items():
            prompt = report.build_prompt(data)
            worst = ai_budget.cost_microusd(model, (len(prompt) + len(report.SYSTEM)) // ai_budget.CHARS_PER_TOKEN
                                            + ai_budget.INPUT_ALLOWANCE, llm.STRUCTURED_MAX_TOKENS)
            if spent + worst > cap:
                self.stdout.write(self.style.WARNING(f"Stopped before '{name}': it could pass the ${max_usd} limit."))
                break
            tokens = {}
            try:
                plan = llm.structured(prompt, report.SCHEMA, report.SYSTEM, effort="low", model=model,
                                      on_usage=lambda i, o, tokens=tokens: tokens.update(input=i, output=o))
                problems = score.score(plan, data)
            except Exception as e:  # noqa: BLE001 (an eval run reports every failure and carries on)
                plan, problems = None, [f"no usable answer: {type(e).__name__}: {e}"]
            spent += ai_budget.cost_microusd(model, tokens.get("input", 0), tokens.get("output", 0))
            failures += bool(problems)
            answers[name] = {"plan": plan, "problems": problems}
            mark = self.style.SUCCESS("PASS") if not problems else self.style.ERROR("FAIL")
            self.stdout.write(f"{mark} {name}" + "".join(f"\n     - {p}" for p in problems))

        RESULTS.mkdir(exist_ok=True)
        out = RESULTS / f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{model}.json"
        out.write_text(json.dumps({"model": model, "spent_usd": spent / 1e6, "answers": answers}, indent=1,
                                  ensure_ascii=False), encoding="utf-8")
        self.stdout.write(f"{len(answers) - failures}/{len(answers)} passed; spent about ${spent / 1e6:.4f}; "
                          f"answers saved to {out}")
        if failures:
            raise CommandError(f"{failures} case(s) failed")
