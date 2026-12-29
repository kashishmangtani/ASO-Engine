# 16 · Security Rules & Status

**Owner's 19 rules are mandatory for all work** (also in `CLAUDE.md`, so every Claude session follows them). Each rule below shows how it is met today, which automated test proves it, and what future features must do.

**Status at a glance:** 16 implemented and tested · 3 apply to features not built yet (RLS on Postgres, storage buckets, file uploads); their rules are set below.

| # | Rule | Status | How it's met | Proof |
|---|---|---|---|---|
| 1 | Row-level security | ✅ Django (Postgres) | Every table holding an organisation's data has a forced `tenant_isolation` policy; each request is limited to the signed-in user's organisations; the site connects as `topnotch_app`, which can't skip the policies or change tables, and refuses to start as a superuser. The legacy FastAPI app (SQLite, one admin, no customer logins) has no cross-tenant path and retires at the cutover | `accounts/tests/test_rls.py`, `core.checks` (`topnotch.E001`) |
| 2 | Auth on every API route | ✅ | All admin routes use `Depends(auth)`; auth **fails closed** (503) in production if no password is set | `test_every_non_public_route_requires_auth`, `test_admin_fails_closed_without_password` |
| 3 | Never trust the frontend | ✅ | Server-side validation; error messages are fixed codes, never echoed text; enum whitelists (lead status, plan name); the tracking endpoint checks Origin itself | `test_error_messages_are_never_reflected`, `test_lead_status_whitelist` |
| 4 | Rate limiting | ✅ | Free check 5/h, contact 10/h, tracking 600/h per IP; **sign-in locked for 15 min after 10 failures**; uses the proxy-verified IP, so a faked `X-Forwarded-For` can't bypass it | `test_login_brute_force_is_blocked`, `test_rate_limit_ignores_spoofed_forwarded_for` |
| 5 | Sanitise input | ✅ | `max_length` on every form field; URL and email regex; Jinja autoescape; AI markdown rendered with HTML off; SSRF guard on every fetched URL | `test_invalid_inputs_rejected`, `test_ssrf_guard_blocks_internal_addresses` |
| 6 | Parameterised queries | ✅ | Every query uses `?` placeholders | `test_sql_injection_in_token_is_inert`, code review |
| 7 | Lock down CORS | ✅ | No `*` anywhere; tracking CORS echoes only the client's own verified domain; CSRF origin check on every state-changing request | `test_no_wildcard_cors_anywhere`, `test_tracking_cors_only_for_client_domain`, `test_csrf_cross_site_admin_post_blocked` |
| 8 | Stop IDOR | ✅ now / rule for portal | Public results and tracking keys are random 96-bit tokens; sequential IDs are admin-only | `test_public_results_need_unguessable_token` |
| 9 | HTTPS everywhere | ✅ | Production redirects HTTP→HTTPS (308) and sends HSTS (2 years, preload); `PUBLIC_URL` must be https | `test_http_redirects_to_https` |
| 10 | Debug off in production | ✅ | `APP_ENV=production` by default; `/docs`, `/redoc`, `/openapi.json` disabled; app refuses to start with unsafe config; no server banner | `test_api_docs_disabled`, `test_unsafe_production_config_detected` |
| 11 | CAPTCHA on public forms | ✅ | Cloudflare Turnstile on the free check and contact form (fails closed) + hidden honeypot field | `test_public_forms_require_captcha`, `test_honeypot_blocks_bots`, `test_turnstile_fails_closed_without_network` |
| 12 | Log admin actions | ✅ | `audit_log` records every admin change, failed sign-in and blocked cross-site request; viewable at `/app/audit-log` | `test_admin_actions_and_failed_logins_are_logged` |
| 13 | Private storage buckets | ⏳ Phase 2 (R2) | No file storage yet. Rule: bucket private, no public URLs, downloads via 5-minute signed URLs after an auth check | Design below |
| 14 | Hide admin pages | ✅ | Auth on every admin path, `X-Robots-Tag: noindex`, `Cache-Control: no-store`, disallowed in `robots.txt`, never linked from the public site | `test_admin_hidden_from_search_engines` |
| 15 | Update vulnerable packages | ✅ | Versions pinned; on every PR and weekly: `pip-audit`, Trivy image scan, Bandit, CodeQL, Gitleaks; Dependabot opens update PRs against `dev`; images pinned by digest, Actions by commit | `.github/workflows/security.yml`, `codeql.yml`, `.github/dependabot.yml` |
| 16 | Check file upload types | ⏳ when uploads arrive | No uploads exist. Rule: allow-list (e.g. `.csv` and `.pdf` only), check magic bytes, 5 MB cap, random file names, store in a private bucket, never execute or render | Design below |
| 17 | Security review every step and after deploy | ✅ | Every PR: `pytest -q tests/` + `pip-audit` (CI) + a review of the diff against these rules in the PR description. Every deploy: `python scripts/post_deploy_check.py https://<site>` | CI workflow, post-deploy script |
| 18 | Security headers | ✅ | CSP (no `unsafe-inline` at all: no inline scripts or styles, `frame-ancestors 'none'`), HSTS, `nosniff`, `X-Frame-Options: DENY`, Referrer-Policy, Permissions-Policy, COOP | `test_security_headers`, `test_templates_have_no_inline_handlers` |
| 19 | Verify webhook signatures | ✅ Cal.com live; Razorpay live (Django) | `security.verify_webhook_signature()` (HMAC-SHA256, constant time). Every webhook route goes under `/webhooks/`, verifies first, then processes idempotently. `/webhooks/cal` checks `X-Cal-Signature-256`, refuses when no secret is set, caps the body at 64 KB, and de-duplicates retries via `booking_events`. Booking links carry a signed lead reference, never the private result-page token. Django `/webhooks/razorpay` (`core/views_audit.py`) checks `X-Razorpay-Signature` against the raw body with `RAZORPAY_WEBHOOK_SECRET`, caps the body at 64 KB, de-duplicates on `X-Razorpay-Event-Id` (`WebhookEvent`, unique), and marks an order paid only when link id, reference, amount and currency all match; the Payment Link callback is also signature-checked but never marks payment. Subscription events (`billing/webhooks.py`) go through the same signature check and event de-duplication, then change a subscription only when its id is ours and its plan id matches the one we created it with; a charge is recorded only when captured for exactly the subscription's amount and currency, unique per payment id | `test_webhook_signature_verification`, `tests/test_booking.py`, `core/tests/test_payments.py` |

---

## Production configuration (the app refuses to start without it)
| Variable | Requirement |
|---|---|
| `APP_ENV` | `production` (the default when unset) |
| `ADMIN_PASSWORD` | 12+ characters (use a password manager) |
| `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` | From Cloudflare → Turnstile (free) |
| `ALLOWED_HOSTS` | e.g. `app.yourbrand.com,www.yourbrand.com` |
| `PUBLIC_URL` | `https://…` |
| `DEMO_MODE` | `0` |

On your own computer, set `APP_ENV=development` in `.env` (already in `.env.example`).

## Django accounts and 2FA (PR B)
Customer and staff accounts live in the Django app (`accounts/`, built on django-allauth with its built-in 2FA). How the rules apply:

| Rule | How it's met | Proof (`accounts/tests/`) |
|---|---|---|
| 2 · Auth on every route | Every URL needs a login unless it is listed as public in `test_routes.PUBLIC` (sign in, sign up, reset, email-code steps). Staff must set up 2FA before any page works and can't turn it off; staff sessions end 12 hours after sign-in | `test_every_private_url_redirects_anonymous_visitors_to_sign_in`, `StaffTests` |
| 3 · Never trust the frontend | Server-side Django forms; a failed CAPTCHA shows a fixed message; no email enumeration (sign-up, reset and code requests look the same for unknown emails) | `test_existing_email_gets_no_second_account_and_no_hint`, `test_unknown_email_for_code_looks_the_same` |
| 4 · Rate limiting | allauth limits in the shared cache (Redis in production): 5 failed sign-ins per email per 5 min and 10/min per IP; sign-up 10/h per IP; reset 3/h per email; sign-in codes 3 per 15 min per email; plus 30/min per IP on every public account form. No account lockout, so nobody can lock a customer out on purpose | `test_failed_logins_are_rate_limited_per_email` |
| 5 · Sanitise input | Every allauth form comes from `accounts/forms.py`, which gives every text field a max length; passwords 12+ characters; Jinja2 templates with autoescape | `test_every_allauth_form_has_length_limits`, `test_terms_password_length_and_field_limits_are_enforced` |
| 8 · Stop IDOR | Every customer query goes through `accounts.tenancy.scoped()` / `get_scoped_or_404()`, filtered by the signed-in user's `Membership` rows; another organisation's row is a 404 | `test_tenancy.py` |
| 9, 18 · HTTPS, cookies | Session and CSRF cookies are `__Host-` prefixed, Secure, HttpOnly, SameSite=Lax; session id rotated at sign-in; sessions are server-side and revocable; email sent over TLS only | `test_session_cookie_is_secure_and_host_only` |
| 11 · CAPTCHA | Turnstile + honeypot checked before allauth runs on sign in, sign up, reset and code requests (`accounts.views.human_checked`) | `test_captcha_and_honeypot_block_bots_before_allauth` |
| 12 · Audit log | `core.AuditLog` records sign-ins, sign-outs, failed sign-ins (email only, never the password), sign-ups, password and email changes, wrong codes, 2FA added/removed/failed and expired staff sessions | `test_wrong_password_is_logged_without_the_password`, 2FA tests |
| — · Secrets at rest | Passwords: Argon2. Authenticator secrets: encrypted (Fernet, key derived from `DJANGO_SECRET_KEY`; `SECRET_KEY_FALLBACKS` keeps 2FA working while rotating it) | `test_activate_totp_encrypts_secrets_and_makes_recovery_codes` |

## Rule 1: Row-level security (go-live hardening)
`accounts/tenancy.py` filters every customer query in the app. Postgres row-level security is the second lock:
even a query that forgets to filter sees only the signed-in user's organisations. Implementation: `accounts/rls.py`.

- **Policies.** Each table with an organisation's data has `ENABLE` + `FORCE ROW LEVEL SECURITY` and a policy
  `tenant_isolation`, created in that app's migration with `accounts.rls.enable_sql()`:
  organisation, membership, service profile, order, subscription, subscription charge, AI spend.
  `USING` decides which rows a request sees, `WITH CHECK` which rows it may write. A membership is also visible to
  its own user (that is how the user's organisations are found), but can only be written for one of them.
- **Per request.** `RowLevelSecurityMiddleware` (right after authentication) sets `app.user_id`, `app.org_ids` and
  `app.rls_bypass=off` on the connection, and restores the previous values afterwards. Nothing set = nothing visible.
- **Reviewed exceptions.** Signed webhooks, private token links, sign-up (creating a new organisation), the AI budget
  totals and the nightly retention job act across organisations through `system_access("reason")`.
  `test_system_access_is_used_only_in_reviewed_places` lists every one; adding one fails the tests until it is
  reviewed and added to the list.
- **Database roles** (`deploy/db/init-roles.sh`): `topnotch` (superuser: bootstrap and backups only),
  `topnotch_owner` (owns the tables, runs migrations in the one-shot `migrate` service) and `topnotch_app` (the
  website: rows only). Neither of the last two is a superuser or has `BYPASSRLS`, so the forced policies apply to
  both. The website never holds the owner's password, and `check --deploy --database default` refuses to start the
  site if its role could skip the policies (`topnotch.E001`).
- **Tests** run as a non-superuser role (CI creates `topnotch_test`), so the policies are active in every test.
  `test_rls.py` proves cross-organisation reads and writes fail with an unfiltered query, checks every model that
  points at an organisation has a forced policy (so a new table can't be forgotten), and fails loudly if the tests
  connect as a superuser. Test set-up code starts with the policies bypassed (`RLS_TEST_SYSTEM_DEFAULT`, test
  settings only); requests through the test client always run under them.
- **New table with organisation data?** Add `enable_sql("<table>")` to its migration; `test_rls` fails until you do.

Running the tests locally (Postgres in Docker, once):
```bash
docker exec <postgres container> psql -U postgres -c "CREATE ROLE topnotch_test LOGIN PASSWORD 'topnotch_test' NOSUPERUSER NOBYPASSRLS CREATEDB" -c "CREATE DATABASE topnotch_rls OWNER topnotch_test"
```
then `TEST_DATABASE_URL=postgres://topnotch_test:topnotch_test@localhost:5432/topnotch_rls`.

## Go-live hardening: alerts, AI spending, your data, scanning
| Area | What protects it | Proof |
|---|---|---|
| Error alerts | Every ERROR log (server errors, failed or mismatched payments, refused AI calls, bad webhook signatures) is emailed to `ALERT_EMAILS` by `topnotch.alerts`: at most `ALERTS_PER_HOUR` per problem, never form data, cookies, headers or query strings | `AlertTests` |
| Uptime | `/healthz` checks the database and Redis (Docker and deploys); `/readyz` adds migrations, the worker's heartbeat and the AI breakers, rate limited (503 `unavailable` otherwise, details only in the log); an external monitor pings `/readyz`; backups and the monthly restore drill ping heartbeat URLs | `HealthTests`, `ReadyzTests` |
| Logs and error tracking | JSON logs with a request ID; a filter blanks emails, keys and tokens in messages, tracebacks and extra fields; the request line logs the URL pattern, never the token in the path or the query string. Sentry (optional) gets no personal data: user details, cookies, headers, query strings, bodies, AI prompts and local variables are off, and the same scrubber runs on every event. `/client-errors` takes only capped fields, is rate limited and reflects nothing | `test_observability`, `test_sentry` |
| Analytics | Funnel events in our own database hold only the step, product, currency and time (no person, organisation, email or IP). Cloudflare Web Analytics is cookieless, off unless its token is set, never on staging, and left off pages with private links and signed-in pages; the CSP adds exactly its script host and report endpoint (docs/analytics.md) | `test_funnel` |
| AI spending | Every paid AI call goes through `core/ai_budget.py`: it reserves the call's worst-case cost first and refuses when today's total would pass `AI_DAILY_BUDGET_USD` or, per organisation, `AI_DAILY_BUDGET_PER_ORG_USD`. `AI_KILL_SWITCH=true` stops every call; an unpriced model is refused. Each refusal emails an alert | `AiBudgetTests` |
| Your data (India's DPDP Act 2023) | `/account/data/`: download everything we hold (JSON) and close the account. Both need the password again (allauth reauthentication), are rate limited and audit-logged. Closing deletes personal details and keeps payment and order records (tax law), without the person's details. An owner with an active plan cancels first | `accounts/tests/test_data_rights.py` |
| Retention | `manage.py purge_old_data` (nightly): free-check leads after 365 days, unpaid orders after 90, webhook records after 400, security log after 365 (never under 180: CERT-In), expired sessions | `RetentionTests` |
| Scanning (rule 15) | Every PR: `pip-audit`, Bandit (Python security lint), Gitleaks (secrets in the whole history), Trivy (image vulnerabilities and Docker misconfiguration), CodeQL (Python and workflows). Dependabot proposes updates for packages, base images and Actions; Actions are pinned by commit and images by digest | `.github/workflows/security.yml`, `codeql.yml`, `.github/dependabot.yml` |
| Containers | Read-only file systems, all Linux capabilities dropped (Caddy keeps only port binding), no privilege escalation, memory/CPU/process limits, pip removed from the runtime image, local and private files kept out by `.dockerignore` | `deploy/docker-compose.yml`, image scan |

## Rule 8: IDOR rules for the client portal
- Never take a `client_id` from the URL or a form as proof of access. Always intersect it with the signed-in user's `client_members`.
- Report PDFs and downloads use signed, expiring URLs, checked against the user before signing.
- Every portal route gets a test that user A cannot load user B's page, PDF or API data.

## Rules 13 & 16: storage and uploads
- R2 bucket: no public access, a separate bucket per environment, access keys scoped to that bucket only.
- Uploads (e.g. a client's CSV of questions): allow-list extensions **and** check content (magic bytes), 5 MB max, parse in memory, store under a random key, never serve back as HTML.

## Rule 17: the review routine
**Every change (before commit / in the PR):**
1. `python -m pytest -q tests/` (all security tests must pass).
2. `pip-audit -r requirements.txt` (no known vulnerabilities).
3. Review the diff against all 19 rules; write a short "Security review" section in the PR.
4. New route? Add it to a test. New public route? Rate limit + validation + CAPTCHA if it's a form.

**Every deploy:**
1. `python scripts/post_deploy_check.py https://app.yourbrand.com` (must report all checks passing).
2. Glance at `/app/audit-log` for unexpected failed sign-ins.
3. Monthly: check Dependabot/CI alerts and rotate `ADMIN_PASSWORD` if anyone else ever had it.

## Subscriptions and checkout (phase 2)
- Every checkout, billing, cancel and setup view requires sign-in; only an organisation's **owner** can buy or cancel. All queries go through the signed-in user's organisation (rule 8); another organisation's subscription is invisible.
- The browser sends only whitelisted `plan`, `period` and `currency`; prices come from `core.pricing` and must match a stored `RazorpayPlan` at that exact amount (rule 3). No card data touches the server: payment happens on Razorpay's hosted pages.
- Subscription status changes only in the signed webhook, never from the redirect back. Razorpay ids and checkout URLs are pattern-checked before they are stored or shown.
- Checkout is rate limited (10 an hour per user) and cancel (5 an hour). Checkout started, cancel requested and setup saved are written to `audit_log` (rule 12).
- Setup form: `max_length` on every field, website regex, at most 10 competitors, no markup in the business name; the team email is plain text.

## Cookies and consent (production readiness item 13)
Every cookie the site sets is strictly necessary, so no consent banner is needed yet. The list is published in the
Privacy Policy (`templates/jinja2/legal/privacy.html`) and tested in `core/tests/test_payments.py`:

| Cookie | Set by | Purpose | Lifetime |
| --- | --- | --- | --- |
| `__Host-sessionid` (`sessionid` locally) | Django | keeps you signed in | 30 days or sign-out |
| `__Host-csrftoken` (`csrftoken` locally) | Django | form forgery protection | 1 year |
| `messages` | Django | one-time notices after a redirect | session |
| `cur` | `core/pricing.py` | chosen display currency | 1 year |
| `__cf_bm`, `cf_clearance` | Cloudflare, Turnstile | bot detection | Cloudflare's |

Adding analytics or any non-essential cookie (Phase 6) means adding a consent banner first, and updating this
table and the Privacy Policy in the same pull request.

## Known limits (accepted for now, with a plan)
- Rate limits and the sign-in lockout are kept in memory: they reset on restart and don't share across instances. **Phase 1:** move them to Postgres or Cloudflare rate-limiting rules.
- The legacy FastAPI admin still uses HTTP Basic (one admin). Django accounts with Argon2 + TOTP 2FA now exist (section above); the admin moves onto them at the cutover.
- Account emails are sent during the request (no background worker yet), with a 10-second SMTP timeout. They move to Celery in the jobs PR.
- Row-level security protects against a query that forgets to filter, not against SQL injection: injected SQL could
  set `app.rls_bypass` itself. Rule 6 (parameterised queries only) is what stops injection. A later step can make the
  bypass require a secret only the server knows.
- Resolved: `style-src` no longer allows `'unsafe-inline'` (the last style attribute became a CSS class); the CSP
  has no `unsafe-inline` anywhere (`StrictCspTests`).
