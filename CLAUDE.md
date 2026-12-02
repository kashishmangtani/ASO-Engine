# CLAUDE.md: rules for every session working on this repository

## Security rules (mandatory, set by the owner)
Every change must follow all 19 rules. Details, current status and how each is implemented: `docs/16-security.md`.

1. Turn on row-level security (Postgres RLS on every client-owned table; until then, scope every query by `client_id`).
2. Check every API route for auth. Every route outside `security.PUBLIC_ROUTES` must use `Depends(auth)`; `tests/test_security.py` enforces this.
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
17. **Perform a security review at every step and after every deploy**: run `pytest -q tests/` and `pip-audit` before each commit; review the diff against these 19 rules; after each deploy run `python scripts/post_deploy_check.py https://<live-site>`.
18. Security headers on every response (CSP without inline scripts, HSTS, nosniff, frame-ancestors none, referrer and permissions policies).
19. Verify webhook signatures (`security.verify_webhook_signature`, constant-time) before acting on any webhook, and make handlers idempotent.

## Working conventions
- No inline JavaScript (`onclick=` etc.) or inline `<script>` in templates: put behaviour in `app/static/app.js` via data attributes (the CSP blocks inline scripts).
- New public route? Add it to `security.PUBLIC_ROUTES` deliberately, with rate limiting and input validation, and add a test.
- New admin route? Put it under an admin prefix (`security.ADMIN_PREFIXES`) with `Depends(auth)`.
- Fetching a user-supplied URL? Always go through `auditor.audit(..., public=True)` or the same SSRF guard.
- Every pull request description includes a short "Security review" section covering the rules the change touches.
