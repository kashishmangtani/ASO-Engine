# Access inventory: every route and who may use it

The site has no separate JSON API. Every endpoint is a Django view listed here. `accounts/tests/test_access_inventory.py`
fails if a route is added, removed or renamed without updating this table, and checks the role rules below.
Rate limits and input checks for each route are in `docs/routes.md`.

## Roles

| Role | Who | Can | Cannot |
|---|---|---|---|
| **Visitor** | Anyone, not signed in | Public pages, the free check, buying the AI Search Audit, booking a call, signing up and in | Anything behind sign-in: they are sent to the sign-in page |
| **Member** | Signed in, a member of a company (`Membership.Role.MEMBER`) | Their dashboard, their company's service details (view and edit), their own account, 2FA, data download and account closure | Buy, change or cancel the company's plan; see the company's orders, subscriptions or payments in their data download (they still get their own purchases) |
| **Owner** | Signed in, the company's owner (`Membership.Role.OWNER`, set at sign-up) | Everything a member can, plus buying, changing and cancelling plans, and the company's billing records in their data download | Close their account while other people use the company (we move ownership first, on request); see staff pages |
| **Staff** | Our team: `is_staff`, 2FA required before any page loads, sessions end sooner | `/staff/` pages; every view and action there is audit-logged | Nothing more on customer pages than any signed-in person: customer data is still limited by row-level security |
| **Superuser** | Created only with `manage.py createsuperuser` on the server | Nothing extra on the website: there is no Django admin site. Server commands only | Any web page a staff member can't use; without `is_staff` a superuser gets 404 on `/staff/` |

There is no team-invite feature yet: a company has one owner, and further members are added by us on request. When
inviting is built, only owners will invite or remove people.

## Every route

Legend: **yes** allowed · **sign in** sent to the sign-in page · **404** the page doesn't exist for this role ·
**owner only** members see a message and nothing changes · **token** needs the secret link · **signed** needs a valid
provider signature.

| Route | Path | Methods | Visitor | Member | Owner | Staff |
|---|---|---|---|---|---|---|
| `landing` | `/` | GET | yes | yes | yes | yes |
| `marketing_page` | `/how-it-works`, `/services`, `/pricing`, `/faq` | GET | yes | yes | yes | yes |
| `free_check` | `/check` | GET, POST | yes | yes | yes | yes |
| `check_result` | `/check/<token>` | GET | token | token | token | token |
| `contact` | `/contact` | GET, POST | yes | yes | yes | yes |
| `legal` | `/terms`, `/privacy`, `/refunds` | GET | yes | yes | yes | yes |
| `audit_order` | `/audit` | GET, POST | yes | yes | yes | yes |
| `audit_pay` | `/audit/pay/<token>` | GET | token | token | token | token |
| `audit_callback` | `/audit/callback` | GET, POST | signed | signed | signed | signed |
| `audit_report` | `/audit/r/<token>` | GET | token | token | token | token |
| `razorpay_webhook` | `/webhooks/razorpay` | POST | signed | signed | signed | signed |
| `call_page` | `/call/` | GET | yes | yes | yes | yes |
| `cal_webhook` | `/webhooks/cal` | POST | signed | signed | signed | signed |
| `robots_txt` | `/robots.txt` | GET | yes | yes | yes | yes |
| `healthz` | `/healthz` | GET | yes | yes | yes | yes |
| `readyz` | `/readyz` | GET | yes | yes | yes | yes |
| `client_errors` | `/client-errors` | POST | yes | yes | yes | yes |
| `account_login` | `/account/login/` | GET, POST | yes | yes | yes | yes |
| `account_signup` | `/account/signup/` | GET, POST | yes | yes | yes | yes |
| `account_logout` | `/account/logout/` | GET, POST | yes | yes | yes | yes |
| `account_inactive` | `/account/inactive/` | GET | yes | yes | yes | yes |
| `account_reset_password` | `/account/password/reset/` | GET, POST | yes | yes | yes | yes |
| `account_confirm_password_reset_code` | `/account/password/reset/confirm/` | GET, POST | yes | yes | yes | yes |
| `account_complete_password_reset` | `/account/password/reset/complete/` | GET, POST | yes | yes | yes | yes |
| `account_password_reset_completed` | `/account/password/reset/done/` | GET | yes | yes | yes | yes |
| `account_request_login_code` | `/account/login/code/` | GET, POST | yes | yes | yes | yes |
| `account_confirm_login_code` | `/account/login/code/confirm/` | GET, POST | yes | yes | yes | yes |
| `account_email_verification_sent` | `/account/confirm-email/` | GET, POST | yes | yes | yes | yes |
| `mfa_authenticate` | `/account/2fa/authenticate/` | GET, POST | yes | yes | yes | yes |
| `dashboard` | `/app/` | GET | sign in | yes | yes | yes |
| `checkout` | `/app/checkout/` | GET, POST | sign in | owner only | yes | owner only |
| `service_setup` | `/app/setup/` | GET, POST | sign in | yes | yes | yes |
| `billing` | `/account/billing/` | GET | sign in | yes (view only) | yes | yes (view only) |
| `billing_cancel` | `/account/billing/cancel/` | POST | sign in | owner only | yes | owner only |
| `account_overview` | `/account/` | GET | sign in | yes | yes | yes |
| `account_data` | `/account/data/` | GET | sign in | yes | yes | yes |
| `account_data_export` | `/account/data/export/` | POST | sign in | yes (no company billing) | yes | yes |
| `account_delete` | `/account/delete/` | POST | sign in | yes | yes, if no one else uses the company | yes |
| `account_reauthenticate` | `/account/reauthenticate/` | GET, POST | sign in | yes | yes | yes |
| `account_request_reauthentication_code` | `/account/reauthenticate/code/` | GET, POST | sign in | yes | yes | yes |
| `account_confirm_reauthentication_code` | `/account/reauthenticate/code/confirm/` | GET, POST | sign in | yes | yes | yes |
| `account_email` | `/account/email/` | GET, POST | sign in | yes | yes | yes |
| `account_change_password` | `/account/password/change/` | GET, POST | sign in | yes | yes | yes |
| `account_set_password` | `/account/password/set/` | GET, POST | sign in | yes | yes | yes |
| `mfa_index` | `/account/2fa/` | GET | sign in | yes | yes | yes |
| `mfa_reauthenticate` | `/account/2fa/reauthenticate/` | GET, POST | sign in | yes | yes | yes |
| `mfa_activate_totp` | `/account/2fa/totp/activate/` | GET, POST | sign in | yes | yes | yes |
| `mfa_deactivate_totp` | `/account/2fa/totp/deactivate/` | GET, POST | sign in | yes | yes | yes |
| `mfa_view_recovery_codes` | `/account/2fa/recovery-codes/` | GET | sign in | yes | yes | yes |
| `mfa_generate_recovery_codes` | `/account/2fa/recovery-codes/generate/` | GET, POST | sign in | yes | yes | yes |
| `mfa_download_recovery_codes` | `/account/2fa/recovery-codes/download/` | GET | sign in | yes | yes | yes |
| `staff_overview` | `/staff/` | GET | sign in | 404 | 404 | yes |
| `staff_customers` | `/staff/customers/` | GET | sign in | 404 | 404 | yes |
| `staff_orders` | `/staff/orders/` | GET | sign in | 404 | 404 | yes |
| `staff_leads` | `/staff/leads/` | GET | sign in | 404 | 404 | yes |
| `staff_security` | `/staff/security/` | GET | sign in | 404 | 404 | yes |
| `staff_settings` | `/staff/settings/` | GET | sign in | 404 | 404 | yes |
| `staff_ai_spend` | `/staff/ai-spend/` | GET | sign in | 404 | 404 | yes |
| `staff_funnel` | `/staff/funnel/` | GET | sign in | 404 | 404 | yes |
| `staff_calls` | `/staff/calls/` | GET | sign in | 404 | 404 | yes |
| `staff_call_outcome` | `/staff/calls/outcome` | POST | sign in | 404 | 404 | yes |
| `staff_call_scan` | `/staff/calls/scan` | POST | sign in | 404 | 404 | yes |
| `staff_call_follow_up` | `/staff/calls/follow-up` | POST | sign in | 404 | 404 | yes |

Notes:
- Staff can't turn 2FA off for themselves while they are staff: the middleware sends them back to set it up.
- "Staff" in the table means our team using their own account; staff pages never show customer pages' private data
  beyond what each staff page lists in `docs/routes.md`.
- Paths with `<token>` use 256-bit random tokens; a wrong token is a 404 for everyone.
