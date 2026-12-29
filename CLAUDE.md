# CLAUDE.md: rules for every session working on this repository

## Security rules (mandatory, set by the owner)
Every change must follow all 19 rules. Details, current status and how each is implemented: `docs/16-security.md`.

1. Turn on row-level security (Postgres RLS on every client-owned table) and still scope every query by organisation. A new table with organisation data gets `accounts.rls.enable_sql()` in its migration; cross-organisation code needs a reviewed `system_access("reason")` (`accounts/tests/test_rls.py` enforces both).
2. Check every API route for auth. Every view requires sign-in unless it is marked `@login_not_required` and listed in `PUBLIC` in `accounts/tests/test_routes.py`, which enforces this.
3. Never trust the frontend: validate on the server, never reflect user-supplied text, whitelist enums.
4. Add rate limiting to every public or expensive endpoint and to sign-in (`security.rate_limited`, `login_blocked`).
5. Sanitise user input: `max_length` on every `Form` field, regex-validate URLs and emails, keep Jinja autoescape on, markdown `html=False`.
6. Use parameterised queries only (`?` placeholders). Never build SQL with f-strings, `%` or `+`.
7. Lock down CORS: no `*`. Echo an origin only after verifying it belongs to the client.
8. Stop IDOR bugs: public URLs use random tokens (`secrets.token_urlsafe`); portal queries must filter by the signed-in user's client IDs.
9. HTTPS everywhere: production redirects HTTP→HTTPS and sends HSTS; outbound calls use `https://`.
10. Debug mode off in production: no `/docs`, `/redoc` or `/openapi.json`; no stack traces to users; `APP_ENV=production` is the default.
11. CAPTCHA (Cloudflare Turnstile) plus a honeypot on every public form.
12. Log admin actions to `audit_log` (the middleware does this for admin paths; log new sensitive actions explicitly).
13. Storage buckets are private; serve files only via short-lived signed URLs after an auth check.
14. Hide admin pages properly: auth on every admin route, `noindex`, disallowed in `robots.txt`, never linked from public pages.
15. Update vulnerable packages: pinned `requirements.txt`; `pip-audit -r requirements.txt` must be clean (CI runs it weekly).
16. Check file upload types: allow-list extensions and MIME types, verify magic bytes, cap size, store outside the web root with random names.
17. **Perform a security review at every step and after every deploy**: run the Django tests and `pip-audit` before each commit; review the diff against these 19 rules; after each deploy run `python scripts/post_deploy_check.py https://<live-site>`.
18. Security headers on every response (CSP without inline scripts, HSTS, nosniff, frame-ancestors none, referrer and permissions policies).
19. Verify webhook signatures (`security.verify_webhook_signature`, constant-time) before acting on any webhook, and make handlers idempotent.

## Working conventions
- No inline JavaScript (`onclick=` etc.) or inline `<script>` in templates: put behaviour in `static/app.js` via data attributes (the CSP blocks inline scripts).
- Every new route goes in `docs/access-inventory.md` (who may use it, per role); a test enforces this.
- New public route? Mark it `@login_not_required` deliberately, add it to `PUBLIC` in `accounts/tests/test_routes.py` and to `docs/routes.md`, with rate limiting and input validation, and add a test.
- New staff route? Put it in `core/urls_staff.py` under `/staff/` (staff flag and 2FA required, audit-logged) and add it to `accounts/tests/test_route_matrix.py`.
- Fetching a user-supplied URL? Always go through `core.auditor.audit(..., public=True)` or the same SSRF guard.
- Every pull request description includes a short "Security review" section covering the rules the change touches.
- Two environments (docs/18-deployment.md): open feature PRs against `dev`. `main` is production and only takes PRs from `dev`; each production deploy waits for the owner's approval in GitHub.

## Django conventions (migration approved 2026-12-19; FastAPI retired 2026-12-26)
The platform is Django only (`topnotch/` project, apps such as `core/`, `accounts/`, `billing/`). The 19 rules apply unchanged; their Django form:
- Rule 2: sign-in is required by default (`LoginRequiredMiddleware`); staff also need 2FA. A public view is marked `@login_not_required`, listed in `PUBLIC` in `accounts/tests/test_routes.py` and in `docs/routes.md`, and covered by a test.
- Rules 3, 5: validate with Django forms; every `CharField` has `max_length`; templates are Jinja2 (`templates/jinja2/`) with autoescape on; never `|safe` user input.
- Rule 4: rate limit public, expensive and sign-in views with `django_ratelimit` (Redis cache in production).
- Rule 6: use the ORM or parameterised `cursor.execute(sql, params)`. Never format SQL strings.
- Rules 9, 10, 18: settings are secure by default (`APP_ENV=production`); `topnotch/settings.py` refuses to start without secrets; CSP via django-csp, no inline scripts; `manage.py check --deploy` must pass in CI.
- Rule 8: public links use random tokens; every customer query filters by the signed-in user's organisation.
- Rule 11: Turnstile + honeypot (`core/security.is_human`) on every public form, plus Django CSRF (`{{ csrf_input }}` in each form).
- Tests: `DJANGO_SETTINGS_MODULE=topnotch.settings_test python manage.py test` (production settings, Postgres). Run it and `pip-audit -r requirements.txt` before each commit.
