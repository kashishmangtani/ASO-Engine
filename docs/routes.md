# Route table (checklist item 3, rule 2)

Every URL the Django app serves. **Sign-in is required by default:** Django's `LoginRequiredMiddleware` protects every
view. A view is public only if it is marked `@login_not_required` (or allauth marks it) **and** listed in `PUBLIC` in
`accounts/tests/test_routes.py`. Tests that enforce this table:

| Test | What it proves |
|---|---|
| `accounts/tests/test_routes.py` `test_only_the_listed_views_opt_out_of_sign_in` | A view is public exactly when it is listed as public here. Covers routes with IDs too. |
| `accounts/tests/test_routes.py` `test_every_private_url_redirects_anonymous_visitors_to_sign_in` | GET and POST to every private route, signed out, redirects to sign-in. These are browser pages, so a redirect to sign-in plays the role of a 401. |
| `accounts/tests/test_route_matrix.py` | Signed in as **another customer**, GET and POST to every private route never show and never change the first customer's data. |
| `accounts/tests/test_routes.py` `test_route_table_lists_every_route` | This file lists every named route. |
| `accounts/tests/test_rls.py` | Even a query that forgets the organisation filter sees only the signed-in person's organisation (Postgres row-level security). |

**Rate limits** (rule 4) answer **429 with a `Retry-After` header** and a short "please wait" page (`core/ratelimits.py`; allauth's limits come through `handler429`). Two allauth limits are form messages instead, by allauth's design: the failed-sign-in lockout per email and the emailed sign-in code per email. Both still refuse the attempt and send nothing. Limits are counted in Redis in production, so every web process shares them. Tests: `accounts/tests/test_rate_limits.py`, `core/tests/test_public.py`, `core/tests/test_payments.py`, `billing/tests/test_billing.py`.

**Ownership.** No private URL carries another record's ID. Every private page works on the signed-in person's own
organisation (`accounts.tenancy.current_membership`), and Postgres row-level security enforces the same limit
underneath. Public links to paid reports use 40–64 character random tokens (rule 8).

## Public (anyone)

| Name | Path | Methods | Protection | Rate limit |
|---|---|---|---|---|
| `landing` | `/` | GET | — | — |
| `free_check` | `/check` | POST | Turnstile + honeypot, CSRF, SSRF-guarded fetch | 5/hour per IP |
| `check_result` | `/check/<token>` | GET | random token | — |
| `contact` | `/contact` | GET, POST | Turnstile + honeypot, CSRF | 10/hour per IP |
| `legal` | `/terms`, `/privacy`, `/refunds` | GET | — | — |
| `audit_order` | `/audit` | GET, POST | Turnstile + honeypot, CSRF | 5/hour per IP |
| `audit_pay` | `/audit/pay/<token>` | GET | random token | 60/minute per IP |
| `audit_callback` | `/audit/callback` | GET | Razorpay signature (HMAC, constant time) | 30/minute per IP |
| `audit_report` | `/audit/r/<token>` | GET | random token; shows the report, or queues the background job that writes it (never calls Claude itself) | 60/minute per IP; 6 "Try again" presses/hour per order |
| `razorpay_webhook` | `/webhooks/razorpay` | POST | Razorpay signature, idempotent event IDs, CSRF-exempt | 300/minute |
| `robots_txt` | `/robots.txt` | GET | — | — |
| `healthz` | `/healthz` | GET | answers only "ok" or "unavailable" | — |
| `readyz` | `/readyz` | GET | answers only "ok" or "unavailable"; never calls Claude | 60/minute per IP |
| `client_errors` | `/client-errors` | POST (JSON) | JavaScript errors from our own pages; fixed capped fields, 4 KB body, no CSRF token (changes no data), always an empty 204 | 20/minute per IP |

## Public sign-in steps (allauth; our CAPTCHA wrapper on the forms people type into)

| Name | Path | Protection | Rate limit |
|---|---|---|---|
| `account_login` | `/account/login/` | Turnstile + honeypot | 30/min per IP; failed sign-ins 10/min per IP and 5 per 5 min per email |
| `account_signup` | `/account/signup/` | Turnstile + honeypot | 10/hour per IP |
| `account_reset_password` | `/account/password/reset/` | Turnstile + honeypot; same answer whether or not the email exists | 10/hour per IP, 3/hour per email |
| `account_request_login_code` | `/account/login/code/` | Turnstile + honeypot | 10/hour per IP, 3 per 15 min per email |
| `account_confirm_login_code` | `/account/login/code/confirm/` | needs a pending sign-in in the session | allauth code attempts |
| `account_confirm_password_reset_code` | `/account/password/reset/confirm/` | needs a pending reset in the session | allauth code attempts |
| `account_complete_password_reset` | `/account/password/reset/complete/` | needs a confirmed reset code | — |
| `account_password_reset_completed` | `/account/password/reset/done/` | — | — |
| `account_email_verification_sent` | `/account/confirm-email/` | needs a pending sign-up; enter the emailed code | resend 1 per 10 s per email |
| `mfa_authenticate` | `/account/2fa/authenticate/` | needs a password-verified sign-in in the session | allauth |
| `account_logout` | `/account/logout/` | POST signs out | — |
| `account_inactive` | `/account/inactive/` | — | — |

## Private (signed in; staff also need 2FA)

| Name | Path | Methods | Ownership check | Extra protection |
|---|---|---|---|---|
| `dashboard` | `/app/` | GET | own organisation | |
| `checkout` | `/app/checkout/` | GET, POST | owner of own organisation | 10/hour per user |
| `service_setup` | `/app/setup/` | GET, POST | owner of own organisation | |
| `billing` | `/account/billing/` | GET | own organisation | |
| `staff_ai_spend` | `/staff/ai-spend/` | GET | staff only (others get 404); shows every organisation's AI spend | staff 2FA; noindex; robots.txt disallow; each view audit-logged |
| `staff_funnel` | `/staff/funnel/` | GET | staff only (others get 404); anonymous sales-funnel counts | staff 2FA; noindex; robots.txt disallow; each view audit-logged |
| `billing_cancel` | `/account/billing/cancel/` | POST | owner of own organisation | 5/hour per user |
| `account_overview` | `/account/` | GET | self | |
| `account_data` | `/account/data/` | GET | self | |
| `account_data_export` | `/account/data/export/` | POST | self | password re-entry; 5/hour per user; `format` = json or csv (zip), anything else gives JSON |
| `account_delete` | `/account/delete/` | POST | self | password re-entry, type DELETE; 5/hour per user |
| `account_email` | `/account/email/` | GET, POST | self | |
| `account_change_password` | `/account/password/change/` | GET, POST | self | |
| `account_set_password` | `/account/password/set/` | GET, POST | self | |
| `account_reauthenticate` | `/account/reauthenticate/` | GET, POST | self | |
| `account_request_reauthentication_code` | `/account/reauthenticate/code/` | GET, POST | self | |
| `account_confirm_reauthentication_code` | `/account/reauthenticate/code/confirm/` | GET, POST | self | |
| `mfa_index` | `/account/2fa/` | GET | self | |
| `mfa_reauthenticate` | `/account/2fa/reauthenticate/` | GET, POST | self | |
| `mfa_activate_totp` | `/account/2fa/totp/activate/` | GET, POST | self | |
| `mfa_deactivate_totp` | `/account/2fa/totp/deactivate/` | GET, POST | self | password re-entry |
| `mfa_view_recovery_codes` | `/account/2fa/recovery-codes/` | GET | self | password re-entry |
| `mfa_generate_recovery_codes` | `/account/2fa/recovery-codes/generate/` | GET, POST | self | password re-entry |
| `mfa_download_recovery_codes` | `/account/2fa/recovery-codes/download/` | GET | self | password re-entry |

## Legacy FastAPI app (`app/`)
Not deployed. Its routes are protected by one shared admin login (`Depends(auth)`, `tests/test_security.py`) and go
away at the Django cutover.
