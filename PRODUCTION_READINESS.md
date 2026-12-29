# Production readiness: TopNotchListing

Audit date: 2026-12-23. Audited branch: `feature/go-live-hardening` (PR #24, open against `dev`, not merged yet).
Last updated: 2026-12-23, after Phase 1 (branch `feature/phase1-safety-nets`): items 1–7 closed, plus the report queue and Claude time limit from item 14.
Statuses: **DONE**, **PARTIAL**, **MISSING**, **NEEDS HUMAN** (only you can do it, from a dashboard or by hand).
The "Closed by" column stays empty until a phase PR closes the item.

## 1. What the platform is today

| Area | What is in the repo | Evidence |
|---|---|---|
| App serving production | **Django 5.2** (Jinja2 templates, ASGI under uvicorn) | `deploy/entrypoint.sh`, `topnotch/` |
| ~~Legacy app still in the repo~~ | **Retired 2026-12-26** (FastAPI retirement PR). The scanner and the Claude helpers moved to `core/auditor.py` and `core/llm.py`, static files to `static/`; the rest of `app/`, the legacy `tests/`, the root `Dockerfile`, `run_all.py`, `fastapi`, `python-multipart` and `pytest` were removed | `core/auditor.py`, `core/llm.py` |
| Database and cache | Postgres 16 with row-level security (owner, app and superuser roles), Redis | `deploy/docker-compose.yml`, `accounts/rls.py` |
| Auth | django-allauth 65 with MFA (TOTP and recovery codes), Argon2, staff must use 2FA | `topnotch/settings.py`, `accounts/middleware.py` |
| Hosting | One Oracle Cloud Always Free Arm server (Mumbai), Docker Compose, Caddy, Cloudflare in front (Full strict) | `docs/18-deployment.md`, `deploy/Caddyfile` |
| Payments | Razorpay: Payment Links for one-off orders, Subscriptions for plans, called over httpx (no SDK) | `core/razorpay.py`, `billing/razorpay_subs.py` |
| LLM | Anthropic only in Django: `claude-haiku-5-5` writes the paid report, with daily spend caps | `core/report.py`, `core/ai_budget.py` |
| Email | Generic SMTP, always encrypted; **Resend recommended** (free plan), with SPF/DKIM/DMARC steps and a DNS checker in `docs/email-security.md`. Production refuses to start without SMTP settings | `topnotch/settings.py:250-263` |
| CAPTCHA | Cloudflare Turnstile plus a honeypot | `core/security.py` |
| Backups | Nightly encrypted `pg_dump` to a private Cloudflare R2 bucket | `deploy/backup/backup.sh` |
| Tests | About 268: about 190 Django tests (`*/tests/`, on Postgres as a non-superuser) and 74 pytest tests (`tests/`, legacy) | — |
| CI | `security.yml`: tests, `check --deploy`, `makemigrations --check`, pip-audit, Bandit, gitleaks, Trivy. Also `codeql.yml`, `dependabot.yml`, and `deploy.yml` (production deploy waits for approval) | `.github/` |
| Live? | **Not yet.** `deploy.yml` stops with "Production server not configured yet" until the `DEPLOY_*` secrets exist | `.github/workflows/deploy.yml` |

**How the checklist maps onto this repo:**
- **No Node frontend.** Items that assume one (source maps, a framework error boundary, an image component, `npm audit`) are adapted to server-rendered Django pages.
- **Only one place in Django calls the LLM today:** the paid report (`core/report.py`). The crawl-and-audit engine your checklist describes is mostly still in the legacy FastAPI app. Phases 3 and 4 below treat "every LLM call" as every call reachable from Django, plus any we move over.
- **Branch flow differs from the checklist.** The checklist says "on merge to main, deploy to staging, then promote". This repo's agreed flow is feature → `dev` → `main`, with your approval before production. I propose: **merge to `dev` deploys staging and runs smoke tests; merge to `main` waits for your approval, deploys production and runs smoke tests again.** See decision 2.

**Secrets check:** gitleaks scanned the full git history (29 commits): **no real secrets found.** The single finding is a made-up test password (`pw-alice-123456` in `accounts/tests/test_data_rights.py`), marked as a reviewed false positive in `.gitleaksignore`. Nothing needs rotating. `geo.db` (legacy SQLite) is git-ignored and was never committed.

## 2. Checklist status

### Phase 1: Safety nets (secrets, security, auth)

| # | Item | Status | Evidence and gaps | Closed by |
|---|---|---|---|---|
| 1 | Secrets out of the repo | DONE | Settings read only env vars, and production refuses to start without required secrets. `.gitignore` now ignores `.env`, `.env.*` and `*.env` (examples are kept). A gitleaks pre-commit hook (`.pre-commit-config.yaml`), and the CI scan proves itself on every run: it plants a fake Anthropic key in a scratch repo and fails if gitleaks misses it. Every variable in all three example files has a description, and `core/tests/test_env_docs.py` fails if code reads a variable the examples don't document, or if an example holds a real-looking secret. Full history scan: clean. | Phase 1 PR: `2918313` |
| 2 | Leaked-key runbook | DONE | `docs/runbooks/key-rotation.md`: revoke, re-issue, redeploy and verify for Anthropic, the three database roles, Redis, the Django secret key (old keys stay in the fallbacks: 2FA secrets depend on them), Razorpay key and webhook secret, SMTP, Turnstile, R2, the backup passphrase, the GitHub deploy key and the cloud accounts. Linked from docs/18. | Phase 1 PR: `f1c506a` |
| 3 | Auth on every endpoint | DONE (Django) | Deny by default: Django's `LoginRequiredMiddleware` makes every view private unless marked `@login_not_required`. `accounts/tests/test_routes.py` fails if any other view opts out, checks GET and POST, and fails if a route is missing from the written route table (`docs/routes.md`). `accounts/tests/test_route_matrix.py`: a signed-in user from another organisation hits every private route (GET and POST) and never sees or changes the first organisation's data. The legacy FastAPI app was retired on 2026-12-26 (decision 1). | Phase 1 PR: `0813914` |
| 4 | Rate limiting | DONE (Django) | Every limit answers **429 with `Retry-After` and `no-store`** and a friendly page (`core/ratelimits.py`, `templates/jinja2/429.html`); allauth's limits use the same page via `handler429`. Limits: free check 5/h, contact 10/h, order, payment, callback 30/m, webhook 300/m, report page 60/m, report "Try again" 6/h per order, checkout 10/h, cancel 5/h, export and delete 5/h, plus allauth's login, signup, reset, code and resend limits. Every one has a test (`accounts/tests/test_rate_limits.py` and others). Note: allauth's failed-login lockout and login-code limit are form errors (200), by allauth's design. | Phase 1 PR: `7a1eeac`, `98cb3d8` |
| 5 | Crawler safety (SSRF) | DONE | `core/auditor.py` fetches through a pinned transport: the host is resolved once, refused if **any** address is not public (private, loopback, link-local/metadata, CGNAT, multicast, reserved, and IPv6 forms that wrap IPv4: mapped, 6to4, Teredo, NAT64), then the connection goes to that exact IP with the real name in Host and TLS SNI, so DNS rebinding can't get through. Redirects followed by hand (max 5), each re-checked. Ports 80/443 only. 3 MB body cap, 20 s per fetch, 5 s connect. Configurable User-Agent (`CRAWLER_USER_AGENT`, neutral until the brand reveal). `core/tests/test_crawler.py` covers each rule; a live fetch of real sites was also checked. The fetch now runs in the background worker, not the web request. | Phase 1 PR: `232f7b8` |
| 6 | Security headers and basics | DONE (Django) | HTTPS redirect and HSTS for 2 years with preload. CSP with no unsafe-inline and `frame-ancestors 'none'`. nosniff, Referrer-Policy, COOP, CORP and Permissions-Policy. `__Host-` session and CSRF cookies (Secure, HttpOnly, SameSite=Lax). CSRF on all forms. Every `CharField` has `max_length`. `check --deploy` runs in CI, and `post_deploy_check.py` checks the live site. (The legacy FastAPI CSP still allows inline styles.) | |
| 7 | Dependency audit | DONE | pip-audit, Bandit, Trivy and CodeQL on every PR and weekly; Dependabot for pip, docker, compose and actions. `requirements-dev.txt` (new, pinned) is audited too. | Phase 1 PR: `2918313` |

### Phase 2: Accounts, email and user rights

| # | Item | Status | Evidence and gaps | Closed by |
|---|---|---|---|---|
| 8 | Email verification | DONE (manual test NEEDS HUMAN) | Mandatory, by emailed code. Codes last 15 minutes and are cancelled after 3 wrong tries, set explicitly in `topnotch/settings.py`. Tests: `accounts/tests/test_email_codes.py` (expiry, attempt limit), plus the existing confirmation tests. **Trying it by hand on staging needs an email provider** (Needs human). | `1d34472` |
| 9 | Password reset | DONE | Reset by code: 15 minutes, 3 tries, single use. Enumeration is prevented and a "password changed" email is sent. A reset signs out every other session; a password change keeps the current one and signs out the rest. All tested in `accounts/tests/test_email_codes.py`. | `1d34472` |
| 10 | Delete account and data | DONE | `accounts/personal_data.py` `close_account`: orders bought with any of the person's verified or former addresses keep amount and date but lose the email; free-check and contact leads are deleted; security-log entries keep the event but lose IP, browser and email; a goodbye email is sent after the deletion commits. `DeletionLeavesNothingTests` searches every text column of every table for the email, old email and name. A live plan still blocks deletion (owner's decision: keeps a paid period from being lost by accident). | `add4029` |
| 11 | Data export | DONE | JSON or a zip of CSV files (formula cells defused). Adds orders and free checks made with any verified address, plus audit results and reports. Unverified addresses are never used. Tests in `accounts/tests/test_data_rights.py`. | `03164f2` |
| 12 | Privacy Policy and Terms | DONE in code / NEEDS HUMAN | Privacy Policy lists what we hold, every processor (Cloudflare, Oracle, Razorpay, Anthropic, the email provider once chosen), every cookie, and retention periods read from `RETENTION_DAYS`, with a link to self-serve download and deletion. Terms gain an account section. **Still drafts with [bracket] placeholders (legal business name, region, grievance officer, tax retention years, email provider); legal review is yours.** | `7ea0900` |
| 13 | Cookie consent | DONE (not needed today) | Every cookie is strictly necessary; the list is in the Privacy Policy and `docs/16-security.md`, and tested. **A banner becomes required the moment item 36 adds analytics**; it ships in the same PR. | `7ea0900` |

### Phase 3: AI reliability

| # | Item | Status | Evidence and gaps | Closed by |
|---|---|---|---|---|
| 14 | Model API fallback | DONE | Phase 1 (`98cb3d8`): background worker, 120 s timeout, 2 SDK retries, automatic retries with backoff, "delayed, we'll email you". Phase 3: if the main model (Haiku 5.5) is down, the report falls back once to `AUDIT_REPORT_FALLBACK_MODEL` (Sonnet 5.5). A circuit breaker (`core/ai_breaker.py`, Redis) skips a model for 5 minutes after 5 outage errors in 10 minutes and emails an alert; with both open the job makes no call and retries later. The order records which model wrote it. Tests: `core/tests/test_ai_fallback.py`. The legacy FastAPI AI modules were retired on 2026-12-26 (decision 1). | `98cb3d8`, `996a4b8` |
| 15 | Token limits | DONE | Only scan results are sent, never page text. Site-controlled text is cut to 200 characters per value and a prompt over 24,000 characters is never sent; `max_tokens` 16,000; daily, per-company and monthly per-plan dollar caps. A very large page is tested. `count_tokens` isn't needed: the 3-characters-a-token estimate over-reserves on prompts this small. | `6cbcae3` |
| 16 | Prompt injection | DONE | Hidden elements (`hidden`, `aria-hidden`, `display:none`, `visibility:hidden`, `template`, `noscript`) are removed before any check reads the page. Site text is sent as `found_on_site` and the system prompt says to ignore instructions in it. Structured output, coverage validation, and the model can't trigger tools, links or emails. Six hostile pages tested (`core/tests/test_prompt_injection.py`) plus three injection cases in the evals. Limit: text hidden by a CSS class can't be detected without running stylesheets. | `6cbcae3` |
| 17 | Evals | DONE (first real run NEEDS HUMAN) | `evals/`: ten cases scanned offline by the real scanner, a code-only scorer, and `manage.py run_evals --real` (about $0.03 on Haiku, stops before $0.50). CI proves the scorer passes correct plans and catches each kind of mistake, without calling Claude (`core/tests/test_evals.py`). | `ea903b1` |
| 18 | LLM spend control | DONE | Each AI call is linked to its order. Monthly AI limit per company by live plan (no plan $1, Starter $2, Pro $5, Enterprise $20; paid one-off reports exempt). Staff-only `/staff/ai-spend/` (2FA, 404 for customers, noindex, robots.txt disallow, audit-logged) shows today and this month against the caps, spend by purpose, model and company, recent calls and breaker state. No per-user cap: AI only runs per paid order or per company today. | `6cad457` |

### Phase 4: Testing and CI/CD

| # | Item | Status | Evidence and gaps | Closed by |
|---|---|---|---|---|
| 19 | Unit tests for core logic | DONE | Every one of the 17 audit checks on passing, failing and boundary pages; the robots.txt, llms.txt, sitemap and JSON-LD readers (including broken files); weights, score and category summary (`core/tests/test_audit_rules.py`). coverage.py measures the Django app: 94% today, and CI fails below that floor (`.coveragerc`). | `cd6150a` |
| 20 | Integration/API tests | DONE | Every private route × signed out (`test_routes.py`), another customer (`AnotherCustomerMatrixTests`) and the owner (`OwnerMatrixTests`, driven by a table that must list every private route, so a new route can't skip its access rules). Staff pages: `core/tests/test_ai_spend.py`. | `91ac609` |
| 21 | Smoke tests after deploy | DONE | `post_deploy_check.py` adds working-site checks (health, free-check form and CAPTCHA, pricing, sign-in, legal pages, `/staff/` hidden) and fixes the admin check, which counted Django's `/app` → `/app/` redirect as a failure. `deploy.sh` rolls back to the previous version when the new one isn't healthy or fails the checks, re-checks it and emails the owner. Only code is rolled back; the migration rule is in `docs/18-deployment.md`. Tested against the app and with stand-in git/docker (`tests/test_deploy_script.py`). | `912917d` |
| 22 | End-to-end regression tests | DONE | Playwright (`e2e/`, run with `E2E=1`), against the live test server over real HTTPS with production settings; Turnstile and Razorpay are stand-ins, nothing leaves the machine. Journeys: free check, currency switch, sign-up with emailed code, sign-in with 2FA, paid audit to the payment page, delayed report, download data and close account. | `a8fd8b1` |
| 23 | Multiple browsers and devices | DONE (real devices NEEDS HUMAN) | Every journey in Chromium, Firefox and WebKit (Safari's engine). iPhone 15, Pixel 7, iPad and Galaxy S24 profiles: no sideways scroll on six pages, free check one tap from the first screen, buttons at least 44px (found and fixed: the header button was 40px on phones). | `a8fd8b1` |
| 24 | Slow networks | DONE | Page weight budgets (home 425 KB, others 190–270 KB; today 156–353 KB); home and sign-in load on simulated slow 3G (7.6 s and 6 s); a double click plus Enter on a slow connection creates one order (found and fixed: the two contact forms could be sent twice). | `a8fd8b1` |
| 25 | CI/CD pipeline | DONE (branch protection NEEDS HUMAN) | Every PR and push: Ruff lint, tests under coverage with a floor, browser tests in three engines, deploy and migration checks, pip-audit, Bandit, gitleaks, Trivy and CodeQL. Evals' scorer runs inside the Django tests. Every merge to `dev` deploys to staging (skipped until its secrets are set); `main` deploys to production after approval, with automatic rollback. Fixed: staging and production shared the image tag `topnotch-web`, so a staging build could put staging code into production. Deploying the CI-built image instead of rebuilding on the server is Phase 5. | `e281e2e`, `feda802` |

### Phase 5: Environments, deploys and data safety

| # | Item | Status | Evidence and gaps | Closed by |
|---|---|---|---|---|
| 26 | Staging environment | DONE (server NEEDS HUMAN) | Own database, Redis, checkout and image (`topnotch-web-staging`); deploys every merge to `dev` once connected. `SITE_ENVIRONMENT=staging`: STAGING banner on every page, noindex on every response, robots.txt disallows all. **Email allow-list** (`topnotch/mail.py`): only listed addresses or `@domains` get email, from any sender; others are dropped and counted. `seed_staging` adds fake companies, paid sample reports, orders and leads, and refuses on production. Still shares the production server (moving it is a cost decision). | `64ed2f1` |
| 27 | Rollback plan | DONE | One image per commit, built and scanned once in CI and published as `ghcr.io/kashishmangtani/aso-engine:sha-<commit>`; the server runs that exact image (never rebuilds). Automatic rollback re-tags the previous image (Phase 4's checks trigger it). `docs/runbooks/rollback.md`: automatic, by hand, with migrations. `core/tests/test_migration_safety.py` fails on migrations that would break the previous release unless `ROLLBACK_SAFE` explains why. | `b6297e8` |
| 28 | Database backups | DONE (bucket lock and second copy NEEDS HUMAN) | Encrypted dumps **every hour** (kept 48 h; at most an hour of data lost, was a day) and daily (kept 30 days), run by the always-on `scheduler` service: **no cron entry needed**. Size checked after upload before any pruning; heartbeat URL per schedule. Optional second copy at another provider (`OFFSITE_*`), off until set up. Nightly data clean-up moved to the worker's Celery beat. Point-in-time recovery (WAL archiving) deliberately not added (approved plan). | `670203e` |
| 29 | Tested restore | DONE | Every PR: the `backup-restore` CI job builds the backup image and runs backup, a drill with a wrong passphrase (must fail), the drill, and a restore into a fresh database with matching row counts (`scripts/backup_roundtrip.sh`). On the server, `drill.sh` runs on the 1st of each month: restores the newest backup into a throwaway database, checks tables and age, times it, stores the result in R2 and emails it. `docs/runbooks/restore.md` with a drill log (first entry: 2026-12-24, PASS, 3 s, fake data). | `670203e`, `b8c7c66` |
| 30 | Health endpoints | DONE | `/healthz` unchanged (Docker, deploys). New `/readyz` for the uptime monitor: database, cache, pending migrations, the worker's heartbeat (Celery beat, every minute) and at least one AI model's breaker closed. Never calls Claude; answers only ok/unavailable; rate limited. | `22aa6cb`, `411c780` |

### Phase 6: Observability

| # | Item | Status | Evidence and gaps | Closed by |
|---|---|---|---|---|
| 31 | Structured logging | DONE | JSON lines in production and staging (`LOG_FORMAT`), text locally. Every line has a request ID (taken from a safe `X-Request-ID` or made fresh, sent back on the response, carried into background jobs) and the user's numeric ID. One line per request: method, URL **pattern** (never the token in a link or the query string), status, duration. A filter blanks emails, keys, tokens and `key=value` secrets in messages, tracebacks and extra fields; Django's request object is never written. Alert emails get the same scrubbing. | `4bf827c` |
| 32 | Error tracking | DONE (Sentry account NEEDS HUMAN) | Sentry (`sentry-sdk`, free plan), on when `SENTRY_DSN` is set: grouped errors tagged with environment and release (the image's commit, `GIT_SHA` build arg). No personal data: user details, cookies, headers, query strings, bodies, database values, AI prompts and replies, and local variables are all off, and the log scrubber runs on every event and breadcrumb. Browser errors: `app.js` reports errors from our own scripts (max 5 per page) to `/client-errors` (rate limited, capped fields, empty 204). The throttled alert email stays. | `52ba483` |
| 33 | Performance monitoring | DONE | Each AI call keeps `latency_ms` and `succeeded` (shown on the staff AI page, and logged). Each background job logs its duration and outcome. Sentry samples 10% of requests and jobs (`SENTRY_TRACES_SAMPLE_RATE`). Core Web Vitals come from Cloudflare Web Analytics (item 36). | `e654d52` |
| 34 | Alerting | DONE (slow-page alert NEEDS HUMAN) | Health watch every 5 minutes (`core/watch.py`): paid reports stuck in the queue, AI failure rate ≥ 30% (≥ 5 calls in the hour), AI spend past 80% of the daily cap or twice the 7-day average. Each alert at most once an hour, with a link to its section of the new `docs/runbooks/incidents.md`, which covers every alert (also errors, site down, backups). Slow-page alerts are set up in Sentry. | `2606a60` |
| 35 | Uptime monitoring | NEEDS HUMAN | Steps in Needs human 0f: a free Better Stack or UptimeRobot monitor on `/readyz` and the home page; it links to the site-down runbook. | |
| 36 | Product analytics | DONE (Cloudflare token NEEDS HUMAN) | Anonymous funnel events in our own database (free check started and completed, sign-up, checkout started, paid, report delivered): only step, product, currency and time. Staff page `/staff/funnel/` with step-to-step conversion. Cloudflare Web Analytics (cookieless; page views and Core Web Vitals) when its token is set, never on staging or pages with private links; the CSP adds exactly its two hosts. `docs/analytics.md` lists every event and what is never collected. | `89ca6e8` |

### Phase 7: Billing and cost protection

| # | Item | Status | Evidence and gaps | Closed by |
|---|---|---|---|---|
| 37 | Spend caps and billing alerts | NEEDS HUMAN | In-app AI caps exist. Only one line in the docs ("set a monthly limit in the Anthropic console"). No steps for Oracle, Cloudflare/R2, the email provider or Razorpay. | |
| 38 | Payment safety | DONE (small gaps) | HMAC-SHA256 checked in constant time (`core/razorpay.py:34`). Idempotency through a unique `WebhookEvent` row. 10 subscription events handled, with amount, currency and plan checks. Grace period and pause on halt. Cancel at the end of the billing cycle. Replay, bad-signature and state tests. **Gaps:** no customer email on a failed or halted payment, and no reconciliation job for missed webhooks. | |

### Phase 8: Frontend polish and performance

| # | Item | Status | Evidence and gaps | Closed by |
|---|---|---|---|---|
| 39 | Error and empty states | PARTIAL | `handler404` and `handler500` return **plain text** (`core/views.py:166-172`). Empty states exist on the dashboard and billing pages. Friendly report errors exist (`REPORT_ERRORS`, including `site_unreachable`). No loading states for the report wait (manual reload). | |
| 40 | Accessibility (WCAG 2.2 AA) | PARTIAL | Labels, `:focus-visible`, `prefers-reduced-motion` (CSS and JS), alt text and ARIA where used. **Gaps:** no skip link, no axe checks, no contrast audit. | |
| 41 | Favicon and social images | MISSING | No favicon set or web manifest. Only `og:title` and `og:description` on the landing page; no `og:image` or Twitter tags. | |
| 42 | Image optimisation | N/A today | The site uses only 3 SVGs and fonts. No raster images yet. This becomes relevant when the scroll-video landing page ships. | |
| 43 | Caching | PARTIAL | Caddy serves `/static/` with a 1-hour cache. Private pages are `no-store`. **Gaps:** no hashed filenames (`ManifestStaticFilesStorage`), so no immutable caching. No Cloudflare cache rules. No server-side caching of fetches or results. | |
| 44 | Our own SEO | PARTIAL | `robots.txt` exists but has no Sitemap line. Meta description on the landing page. **Missing:** `sitemap.xml`, our own `llms.txt`, canonical tags, Organization or SoftwareApplication JSON-LD. | |

### Phase 9: Documentation

| # | Item | Status | Evidence and gaps | Closed by |
|---|---|---|---|---|
| 45 | README | MISSING (stale) | `README.md` still describes the old FastAPI "GEO Platform" (Railway, Render or Fly deploy; admin password). Mermaid diagrams exist only in `docs/12` and `docs/13`. Nothing on Django setup, compose deploy, staging, rollback, monitoring or runbooks. | |

**Score:** 36 done (some with a step left for you), 4 partial (39, 40, 43, 44), 2 missing (41, 45), 2 needing only you (35, 37), 1 not applicable yet (42).

## 3. Biggest risks, in order
1. ~~**The paid report is generated inside a web request, while holding a database lock, with no LLM timeout** (items 14 and 30). One slow Claude call ties up a worker for up to 10 minutes, and a few at once can take the site down. A background queue fixes this, and the "delayed, we'll email you" state comes with it.~~ **Fixed in Phase 1.**
2. ~~**The crawler has no response-size cap and no DNS pinning** (item 5). A hostile site can send a huge body to exhaust memory, or use DNS rebinding to get past the private-address check.~~ **Fixed in Phase 1.**
3. **Account deletion leaves the person's email on orders and leads** (item 10). This is a DPDP Act / GDPR gap.
4. **No rollback, no tested restore, no point-in-time recovery** (items 27 to 29).
5. **No staging deploy and no functional smoke test** (items 21, 25 and 26): a broken release reaches production unnoticed.
6. ~~**Logs aren't structured and there's no error grouping** (items 31 and 32): incidents would be hard to diagnose.~~ **Fixed in Phase 6.**

## 4. Decisions (all four approved 2026-12-23)
1. **Legacy FastAPI app (`app/`).** I recommend **not** hardening it. Retire it in the planned Phase 6 cutover, and keep only the modules Django imports (`llm.py`, `auditor.py`). That removes most legacy gaps in items 3, 4, 14 and 18, instead of fixing code we're deleting. **Done 2026-12-26** in its own PR after Phase 6.
2. **Branch flow.** I propose that `dev` deploys staging automatically and `main` waits for your approval, instead of the checklist's main → staging → promote. This keeps the two-environment setup you asked for.
3. **New dependencies and accounts** (each will get a one-line reason in its PR; the free tiers cover our size):
   - **Phase 3:** Celery (already planned in docs/18; uses the Redis we run) for the report queue.
   - **Phase 4:** Playwright (Python) plus axe-core, only in CI and dev.
   - **Phase 6:** `sentry-sdk` (a Sentry free account), `python-json-logger`.
   - **Phase 6:** a privacy-friendly analytics tool: Plausible (paid) or self-hosted Umami / PostHog Cloud free (your choice).
4. **Phase order.** I'd follow your order, with one change: move **"report queue + LLM timeout"** (from Phase 3) into Phase 1, because it's the top risk.

## 5. Needs human (priority order; full click-by-click steps come with each phase)
0. **Phase 1 (this PR), before or right after it is merged:**
   - Run `pip install -r requirements-dev.txt`, then `pre-commit install` once in your checkout, so gitleaks checks each commit locally.
   - When the next deploy runs, `docker compose up -d --build` also starts the new `worker` service. Check `docker compose ps worker` shows `healthy`.
   - Optional: set `CRAWLER_USER_AGENT` in `deploy/.env` after the brand reveal (for example `Mozilla/5.0 (compatible; TopNotchListingBot/1.0; +https://<site>/bot)`).
   - Email for "your report is ready" uses the SMTP settings you already need for item 2 below. Until an email provider is set up, the report still appears on the page; only the email fails (logged as an error).
0b. **Phase 2 (accounts PR):** once an email provider is set up on staging, try by hand: sign up and confirm the code; reset a password; close a test account and check the goodbye email arrives. Fill in the Privacy Policy placeholders during legal review (item 3).
0c. **Phase 3 (AI PR):** run the first real eval once your Anthropic key is set locally: `python manage.py run_evals --real` (about $0.03). Make yourself staff to see `/staff/ai-spend/` (`python manage.py shell`, then set `is_staff=True` on your user; you'll be asked to turn on 2FA). Adjust `AI_MONTHLY_BUDGET_*_USD` in `deploy/.env` if the plan limits need changing.
0d. **Phase 4 (testing PR):** (1) In GitHub **Settings → Branches**, protect `dev` and `main` so these checks must pass before merging: `tests-and-audit`, `browser-tests`, `secret-scan`, `image-scan`, `branch-flow`, `analyze`. (2) When the server exists, connect staging (`docs/18-deployment.md`, "Connecting the staging deploy": its own checkout, a second deploy key, three secrets). If staging is already running on the server, rebuild it once so it uses its new image name `topnotch-web-staging`. (3) Before launch, try the main journeys on a real iPhone and Android phone.
0e. **Phase 5 (deploys and data PR):** (1) After the first push to `dev` with this PR, open GitHub → your profile → **Packages → aso-engine → Package settings** and check its visibility is **Public** (the repository is public and the image holds no secrets); if GitHub made it private, either make it public or the server needs `docker login ghcr.io` with a read-only token. (2) Cloudflare → R2 → `topnotch-backups` → **Settings → Bucket lock rules**: add a rule keeping `postgres/` objects for at least 2 days, so a stolen key can't delete recent backups. (3) Optional: a Backblaze B2 bucket and key for the second copy (`OFFSITE_*` in `deploy/.env`). (4) If you ever added the old backup/purge cron entries on a server, remove them. (5) Read the first monthly drill email on 1 February (or run `drill.sh` by hand once the server exists) and add a line to the drill log in `docs/runbooks/restore.md`. (6) On staging: set `SITE_ENVIRONMENT=staging` and `STAGING_EMAIL_ALLOWLIST`, then run `seed_staging`.
0f. **Phase 6 (observability PR):** (1) **Sentry** (free Developer plan): sentry.io → sign up → Create project → Django → name it `topnotch` → copy the DSN from Settings → Projects → topnotch → Client Keys. Put it in `deploy/.env` as `SENTRY_DSN=` on the server yourself (staging can use the same DSN; errors are tagged `staging`), then redeploy. In Sentry → Alerts → Create alert: (a) "Issues: a new issue is created" → email you; (b) "Performance: transaction duration p95 above 3 s for 10 minutes" → email you. (2) **Cloudflare Web Analytics**: Cloudflare dashboard → Analytics & Logs → Web Analytics → Add a site → your domain → copy the token from the snippet (32 letters and digits) into `CLOUDFLARE_WEB_ANALYTICS_TOKEN=` in production's `deploy/.env`, then redeploy. If Cloudflare offers to "automatically inject" the script, say no (our pages add it themselves and keep it off private pages). (3) **Uptime monitor** (Better Stack free or UptimeRobot free): HTTP monitor on `https://<site>/readyz` every 3 minutes, expecting status 200 and the text `ok`, alerting your email (and phone, if offered); a second monitor on the home page. Put `https://github.com/kashishmangtani/ASO-Engine/blob/main/docs/runbooks/incidents.md#site-down` in the monitor's notes. (4) After the first production deploy with this PR, open `/staff/funnel/` and `/staff/ai-spend/` once to check they load.

0g. **Discovery call PR:** set up a free Cal.com event and webhook as in `docs/discovery-call.md` (20 minutes, three booking questions with the exact identifiers, your weekly limit), then put `CAL_BOOKING_URL` and `CAL_WEBHOOK_SECRET` in `deploy/.env` yourself and redeploy. Book a test call and check it appears on `/staff/calls/`.

0h. **Email security PR:** pick the email provider (Resend's free plan recommended, see `docs/email-security.md`), add its DKIM and SPF records and your DMARC record in Cloudflare DNS yourself (proxy off), put the SMTP settings in `deploy/.env` yourself, redeploy, and run `python scripts/check_email_dns.py <domain> --dkim-selector resend --spf-domain send.<domain> --spf-include amazonses.com`. Tighten DMARC from `p=none` to `quarantine`, then `reject`, two weeks apart.

0i. **Pen-test pack PR:** before the pen test, follow `docs/pentest-pack.md` → "Before the test": run `seed_pentest --reset` on staging into a protected file, add Razorpay **test-mode** keys and webhook to staging only, add the tester to `STAGING_EMAIL_ALLOWLIST`, decide on Turnstile keys and any WAF skip rule, and get a signed authorisation naming staging as the only target.

0j. **Load test PR:** once staging is up, run `scripts/load_test.py` against it as in `docs/load-test.md` (temporary Cloudflare skip rule for your IP, then 10 and 30 visitors) and note the results here.
1. **Spend caps:** Anthropic console monthly limit; Oracle Cloud budget plus alerts; Cloudflare billing notifications (R2); email provider plan limit.
2. **Choose an email provider** (Resend or Postmark) and verify the domain's DNS (SPF, DKIM, DMARC). Needed before verification and reset can be tested on staging.
3. **Legal review** of `/privacy`, `/terms` and `/refunds` (drafts with placeholders).
4. **GitHub settings:** branch protection on `dev` and `main` (require the CI checks), and required reviewers on the `production` environment.
5. **Uptime monitor** (UptimeRobot or Better Stack) on `/readyz`, home and sign-in, plus the three heartbeat checks (daily backup, hourly backup, monthly drill).
6. **Server setup:** `DEPLOY_*` secrets, `deploy/.env` values, Cloudflare WAF rules (`docs/21`).
7. **Real-device testing** after Phase 4 (an iPhone, an Android phone, an iPad).
8. **Secrets to rotate:** none found.
9. **DNS:** no changes needed until go-live.
