# 16 · Security Rules & Status

**Owner's 19 rules are mandatory for all work** (also in `CLAUDE.md`, so every Claude session follows them). Each rule below shows how it is met today, which automated test proves it, and what future features must do.

**Status at a glance:** 16 implemented and tested · 3 apply to features not built yet (RLS on Postgres, storage buckets, file uploads); their rules are set below.

| # | Rule | Status | How it's met | Proof |
|---|---|---|---|---|
| 1 | Row-level security | ⏳ Phase 1–2 (Postgres) | SQLite has no RLS. Today there is one admin and no client logins, so there is no cross-tenant access path. On the move to Postgres, RLS is switched on for every client-owned table (below) | Design below |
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
| 15 | Update vulnerable packages | ✅ | Versions pinned; `pip-audit` clean today; CI runs it on every PR and weekly | `pip-audit -r requirements.txt`, `.github/workflows/security.yml` |
| 16 | Check file upload types | ⏳ when uploads arrive | No uploads exist. Rule: allow-list (e.g. `.csv` and `.pdf` only), check magic bytes, 5 MB cap, random file names, store in a private bucket, never execute or render | Design below |
| 17 | Security review every step and after deploy | ✅ | Every PR: `pytest -q tests/` + `pip-audit` (CI) + a review of the diff against these rules in the PR description. Every deploy: `python scripts/post_deploy_check.py https://<site>` | CI workflow, post-deploy script |
| 18 | Security headers | ✅ | CSP (no inline scripts, `frame-ancestors 'none'`), HSTS, `nosniff`, `X-Frame-Options: DENY`, Referrer-Policy, Permissions-Policy, COOP | `test_security_headers`, `test_templates_have_no_inline_handlers` |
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

## Rule 1: Row-level security design (for the Postgres move)
Every table holding client data gets RLS, and the app sets the signed-in user's client on each connection:

```sql
ALTER TABLE runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE runs FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON runs
  USING (client_id = ANY (string_to_array(current_setting('app.client_ids', true), ',')::int[]));
-- repeat for: prompts, results, audits, facts, factcheck_runs, factcheck_results, ai_events, ai_revenue, reports …
```
- The web app connects as a role **without** `BYPASSRLS`. Only migrations and the worker use a privileged role.
- Per request: `SET LOCAL app.client_ids = '<ids from client_members>'` inside the request's transaction.
- Admins get all client IDs; client users only their own. Tests attempt to read another client's rows and must get nothing.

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

## Service engine (phase 3)
Details: doc 19.
- Every engine row (questions, facts, jobs, answers, the AI cost ledger) belongs to one organisation; jobs read only their own organisation's data (rule 8). Jobs run only for a live subscription.
- No new web routes. Staff work through management commands that need an active staff account (`--staff`) and write every change and manual run to `audit_log` (rule 12).
- The website audit and fact drafting fetch only public addresses (`auditor.audit(..., public=True)`, the SSRF guard).
- Question and fact lengths are capped; job kinds are a fixed list and `SERVICE_ENGINES` is checked against a whitelist at start-up (rules 3, 5). ORM only (rule 6).
- AI keys come from the environment; a missing key fails the job by naming the variable, never its value. Raw job errors are for staff only; customer pages must show a plain message.
- The worker container has no published ports; it sits on the internal database network plus outbound internet for the AI APIs.

## Known limits (accepted for now, with a plan)
- Rate limits and the sign-in lockout are kept in memory: they reset on restart and don't share across instances. **Phase 1:** move them to Postgres or Cloudflare rate-limiting rules.
- The legacy FastAPI admin still uses HTTP Basic (one admin). Django accounts with Argon2 + TOTP 2FA now exist (section above); the admin moves onto them at the cutover.
- Account emails are sent during the request (no background worker yet), with a 10-second SMTP timeout. They move to Celery in the jobs PR.
- `style-src` allows inline styles (`'unsafe-inline'`) because templates use style attributes. This is lower risk than inline scripts, which are blocked.
