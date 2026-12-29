# Report evals

Checks that the paid audit report (core/report.py) is complete, correct in shape, and not steered by text on the
customer's website. Production readiness item 17.

- `cases.py`: ten test sites (strong, empty, typical, blocks AI bots, three injection attempts, a huge title,
  half done, a Hindi site). They are scanned offline by the real scanner, so they always match today's checks.
- `score.py`: the scorer. No AI: every failed check must be in the plan, every check explained in order, valid
  impact and effort, 2-5 steps, a short summary, no repeated injected text, and no percentages that the scan
  didn't contain.
- `reference.py`: a correct plan built by code, used by the CI tests to prove the scorer passes good plans and
  catches each kind of mistake (`core/tests/test_evals.py`). CI never calls Claude.

## Running it

```
python manage.py run_evals                 # free: scans the cases and shows each prompt's size
python manage.py run_evals --real          # calls Claude: about $0.03 on Haiku 5.5, stops before $0.50
python manage.py run_evals --real --model claude-sonnet-5-5 --max-usd 1
```

Run `--real` after changing the report prompt, the schema or the model, and before changing
`AUDIT_REPORT_MODEL` or `AUDIT_REPORT_FALLBACK_MODEL`. Answers are saved under `evals/results/` (not committed).
