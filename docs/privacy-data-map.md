# Privacy data map: what we keep, for how long, and what deletion and export do

For India's DPDP Act 2023 (and GDPR-style requests from abroad). The customer-facing version is the Privacy Policy
(`templates/jinja2/legal/privacy.html`); this is the internal map behind it. `accounts/tests/test_privacy_data_map.py`
keeps the retention periods and export sections below in step with the code.

## What we keep

| Data | Where (table) | Personal data in it | Kept for | Deleted by |
|---|---|---|---|---|
| Account | `accounts_user`, allauth email addresses | Email, name, password hash, last sign-in | Until the person closes the account | Account closure |
| 2FA | allauth authenticators | Encrypted TOTP secret, recovery codes | Until 2FA is turned off or the account is closed | The person, or account closure |
| Company and membership | `accounts_organisation`, `accounts_membership` | Company name; who belongs to it and their role | Until the account is closed | Account closure (company renamed "Closed account N" if billing records remain) |
| Service details | `accounts_serviceprofile` | Brand, website, industry, competitors, locations | Until the owner closes the account | Account closure (owner) |
| Free checks and contact messages | `core_lead` | Name, email, website, message, check results | 365 days (`leads`) | Nightly purge; account closure (by verified email) |
| Discovery-call bookings | `core_discoverycall` | Name, email, website, business type, answers, call time, outcome | 365 days after the call (`discovery_calls`) | Nightly purge; account closure (by verified email) |
| Unpaid orders | `core_order` | Email, website | 90 days (`unpaid_orders`) | Nightly purge |
| Paid orders and reports | `core_order` | Email, website, audit results, report | As long as tax and accounting law requires (see exceptions) | Never automatically; email replaced on account closure |
| Subscriptions and payments | `billing_subscription`, `billing_subscriptioncharge` | Company, plan, amounts, Razorpay IDs (no card data) | As long as tax and accounting law requires | Never automatically |
| Security log | `core_auditlog` | Who did what, when, IP address, browser | 365 days, never less than 180 (`audit_log`) | Nightly purge; IP, browser and email removed on account closure |
| Webhook records | `core_webhookevent` | Provider event IDs and outcome only | 400 days (`webhook_events`) | Nightly purge |
| AI spending records | `core_aispend` | Company and order links, cost; no text | 800 days (`ai_spend`) | Nightly purge |
| Funnel counts | `core_funnelevent` | None: step name, product, currency and time only | Kept (anonymous) | Not needed |
| Sessions | `django_session` | Signed-in session | 30 days at most | Nightly purge of expired sessions; all of the person's sessions on closure |
| Server logs | Docker log files on the server | Request path (no query string), status, IP address; emails and tokens scrubbed | Rotated at 5 files of 10 MB per service (usually days to weeks) | Rotation |
| Backups | Cloudflare R2, encrypted | A full copy of the database | Daily copies 30 days (`BACKUP_RETENTION_DAYS`); hourly copies 48 hours | Automatic expiry |

## Who on our side can see it

Only our team (`is_staff` accounts with 2FA), through the read-only `/staff/` pages (`docs/routes.md`): companies and
customer accounts with last sign-in and 2FA status, orders and plans, leads, discovery calls, AI spending and the
security log. Every staff page view is itself recorded in the security log. The pages change nothing except a call's
outcome and follow-up, and never show secret values. Customers never see another company's data (row-level security).

## Who else holds data (processors)

| Service | What it gets | Kept by them |
|---|---|---|
| Razorpay | Payments: the buyer enters card or UPI details on Razorpay's page; we never see them | Their policy (financial regulation) |
| Anthropic (Claude) | The text of the customer's public website, for the paid report; no account details | Their API data policy |
| Email provider (Resend recommended) | Recipient address and email content | Their policy (delivery logs) |
| Cal.com | Discovery-call booking details | Their policy, until deleted in Cal.com |
| Cloudflare | Traffic through its network; cookieless Web Analytics; Turnstile CAPTCHA; backups in R2 | Their policy; R2 as above |
| Sentry | Error reports with personal data removed before sending (`topnotch/sentry.py`) | Their plan's retention |
| Oracle Cloud | Hosts the server and database | Until we delete the server |

## Exceptions to deletion

1. **Paid orders, subscriptions and payments stay** after account closure, because Indian tax and accounting law
   requires them (the Privacy Policy says [8 years]; confirm the period with your accountant). The person's email on
   those orders is replaced with a placeholder, so they no longer identify them.
2. **The security log keeps what happened and when**, without the IP address, browser or email, until its normal
   retention ends, so we can still investigate abuse.
3. **Backups keep a copy for up to 30 days.** We don't edit backups. If a backup is ever restored, account
   closures made after that backup must be run again. Each closure writes an `account closed: user_id=N` line to
   the server log, outside the database, so they can be found and re-run (`docs/runbooks/restore.md`).
4. **An owner can't close their account while other people use the company or a plan is active.** They must cancel
   the plan, or ask us to move ownership, first. Members can always close their own account.
5. **Our processors keep their own copies** under their policies (table above). Requests to delete those go to the
   processor; for Cal.com, delete the booking there as well.

## What the data download contains

Self-serve at `/account/data/` after re-entering the password, as JSON or a zip of CSV files (spreadsheet formulas
are defused). Sections:

| Section | Contents |
|---|---|
| `account` | Email, name, joined, last sign-in |
| `email_addresses` | Every address on the account and whether it is verified |
| `two_factor` | Which 2FA methods are on (never the secrets) |
| `organisations` | Companies the person belongs to and their role |
| `service_profiles` | Their companies' service details |
| `orders` | Their own purchases (by verified email); for companies they **own**, the company's orders too |
| `subscriptions` | For companies they own |
| `subscription_payments` | For companies they own |
| `free_checks_and_messages` | Free checks and contact messages sent from their verified addresses |
| `discovery_calls` | Calls booked with their verified addresses |
| `security_log` | Their last 1,000 security events |

Members don't get the company's billing records (`docs/access-inventory.md`). Every download is recorded in the
security log, and downloads are rate limited.

## Requests we handle by hand

- Deletion or download requests by email (for someone who can't sign in): verify they control the address by
  sending a code to it, then run the same code (`accounts.personal_data.export` / `close_account`) from a Django
  shell on the server, and record it in the security log.
- Correction: customers edit their own details; anything else, by email.
- Grievance officer and response time: in the Privacy Policy ([placeholder] until the legal review is done).
