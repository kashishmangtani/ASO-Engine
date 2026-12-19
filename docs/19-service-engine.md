# 19. The service engine (redevelopment phase 3)

The service engine does the work each subscribed customer pays for. It asks the AI assistants their
customers' questions, fact-checks what they say, audits the website, writes the action plan and puts
together the monthly report. It is the Django app `service/`. The AI logic it uses (asking each
assistant, analysing answers, grading, the website audit, Claude's action plan) is the existing code in
`app/`, reused unchanged.

## What runs, and when

| Job | When | What it does | AI calls |
|---|---|---|---|
| `track` | Once per ISO week (`2026-W51`) | Asks every active tracked question in every assistant; stores each answer with mention, citation, position, sentiment and competitors; summary = visibility, citation rate, share of voice | questions × 4 |
| `factcheck` | The plan's number per month: the month is split into equal windows (`2026-12-f1`, `-f2`, …) | Asks each **approved** fact-sheet question in every assistant; Claude Haiku grades each answer against the sheet | facts × 4, plus one grading each |
| `audit_plan` | Once per month (`2026-12`) | Audits the website for AI-readiness (SSRF guard on), then Claude Opus writes the action plan from the audit and the latest tracking | 1 |
| `report` | The first pass of a new month, for the month before, if any work was done | Gathers the month's tracking, fact-checks and audit into one summary for the customer report (shown in Phase 4) | none |

**Who gets work:** only organisations with a **live** subscription (active, authenticated, or pending,
which is the payment-retry grace period) and a filled-in setup form. If a subscription stops before a
queued job runs (halted, cancelled), the job is marked `skipped` and nothing is spent.

**Never twice:** each job is unique per (organisation, kind, period). Queuing again does nothing, and a
job that a stopped worker left half-done is marked `failed` after 2 hours. It is not retried
automatically, so an AI bill can't be paid twice. Staff can run it again by hand.

**Never quietly less:** a job fails with a reason if an assistant's API key is missing (it never asks
fewer assistants), if there are no questions or approved facts, if the website can't be read, or if
every AI call failed. If some calls fail, the job finishes and the summary counts the errors. The error
text is for staff. The customer pages (Phase 4) must show a plain message, never the raw error.

## Plan limits
The limits come from `core.pricing.PLAN_CONTENTS`, the same numbers the pricing page shows.
- Active tracked questions: Starter 10, Pro 30, Enterprise 100. Adding more is refused. After a downgrade,
  only the first N questions run and the summary says how many were left out (`over_limit`).
- Fact-checks per month: 1 / 2 / 4, by the scheduling windows above. A fact sheet holds up to 12 facts.
- Articles per month (1 / 2 / 5): there is no article job yet. Articles are staff work until the staff
  console (Phase 5); `service.limits.allowance(org, "articles_per_month")` gives the number.

## The cost ledger
Every AI API call writes one `AICall` row: organisation, job, provider, model, input and output tokens,
searches, and estimated cost in millionths of a dollar. Prices are in `service/costs.py`, checked on
2026-12-20:

| Model | Input / output per million tokens | Per search or request |
|---|---|---|
| `claude-haiku-5-5` (tracking answers, grading) | $0.10 / $0.50 | $10 per 1,000 searches |
| `claude-opus-5-5` (action plans, question ideas) | $4 / $20 | n/a |
| `gpt-6.2-sol` (ChatGPT) | $2 / $10 | $10 per 1,000 searches |
| `gemini-3.5-flash-lite` (Gemini) | $0.30 / $2.50 | $14 per 1,000 searches (5,000 a month free, ignored here) |
| `sonar` (Perplexity) | $1 / $1 | $5 per 1,000 requests |

A call whose response has no token counts is flagged `usage_missing`, so it is never guessed. A model
missing from the table has an empty cost; a test fails if any default model is unpriced. When a provider
changes a price or retires a model, update `app/config.py` and `service/costs.py` together.

The response fields read for usage: Claude `usage.input_tokens/output_tokens/server_tool_use.web_search_requests`;
OpenAI `usage.input_tokens/output_tokens` and the count of `web_search_call` items; Gemini
`usageMetadata.promptTokenCount/candidatesTokenCount/thoughtsTokenCount` and
`groundingMetadata.webSearchQueries`; Perplexity `usage.prompt_tokens/completion_tokens`. The OpenAI and
Gemini names come from their API references. Check them against the first real responses (any
`usage_missing` rows show a mismatch).

## Running it
- **The worker** (`worker` container, `python manage.py run_service_worker`): every minute it fails stale
  jobs, queues what is due, and runs queued jobs one at a time. On SIGTERM it finishes the job in hand
  first. `--once` does one pass. Jobs are stored in Postgres, not Redis: this server's Redis keeps no data
  across restarts and may evict keys, so it is the wrong place for paid work.
- **Staff commands** (until the staff console in Phase 5). Each needs `--staff <your staff email>` for any
  change and is written to the audit log:
  - `manage.py service questions --org 7 --suggest`: Claude drafts questions up to the plan limit (`--add "…"`, `--deactivate 12`)
  - `manage.py service facts --org 7 --draft`: Claude drafts facts from the website; they stay drafts until the customer confirms them, then `--approve all` (or ids)
  - `manage.py service run --org 7 --kind track`: runs one job now, outside the schedule, and prints its result and cost. `--force` runs it without a live subscription (for testing)

## Security (rules touched)
- **Rule 8:** every row belongs to an organisation; jobs read only their own organisation's data.
- **Rules 5, 3:** question and fact lengths are capped; job kinds and engines are whitelisted (`SERVICE_ENGINES` is checked at start-up).
- **SSRF:** the website audit and fact drafting always go through `auditor.audit(..., public=True)`.
- **Rule 12:** every staff change and manual run is in `audit_log`, with the staff account.
- **Rule 6:** ORM only. **Rule 2:** no new web routes in this phase.
- **Secrets:** the AI keys are read from the environment only, never stored or logged.
