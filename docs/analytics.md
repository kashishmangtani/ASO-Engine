# Analytics: what we measure, and what we never collect

Two sources, neither using cookies, so no consent banner is needed (DPDP Act / GDPR):

1. **Funnel events** in our own database (`core.FunnelEvent`, recorded by `core/funnel.py`). The staff page
   `/staff/funnel/` shows the counts for the last 7, 30 and 90 days and each step's share of the step above.
2. **Cloudflare Web Analytics** for page views, referrers, countries, devices and Core Web Vitals (LCP, INP, CLS).
   It's on only when `CLOUDFLARE_WEB_ANALYTICS_TOKEN` is set (see `deploy/.env.example`), and never on staging.

## Funnel events

Each event stores only: the step's name, the product (if any), the currency (if any), and the time.

| Event | Recorded when | Product | Where |
|---|---|---|---|
| `check_started` | a free check passes the form, rate limit and CAPTCHA | — | `core/views.py` `free_check` |
| `check_completed` | the free check's result is saved | — | `core/views.py` `free_check` |
| `call_booked` | a new discovery call is booked on Cal.com (not when one is moved) | — | `core/views_calls.py` `cal_webhook` |
| `call_held` | staff set a call's outcome to anything but "Didn't attend" (counted once per call) | — | `core/views_calls.py` `call_outcome` |
| `signup` | an account and its organisation are created | — | `accounts/forms.py` `SignupForm.save` |
| `checkout_started` | an order or subscription is created and sent to Razorpay | `website_audit`, `search_audit` or the plan key | `core/views_audit.py`, `billing/views.py` |
| `paid` | a payment is verified (order) or a subscription is activated (webhook) | as above | `core/views_audit.py`, `billing/webhooks.py` |
| `report_delivered` | a paid report is finished and emailed | `website_audit` | `core/tasks.py` |

**Never stored in a funnel event:** user, organisation, email, name, IP address, website, user agent,
cookie, session, order reference or amount. Nothing links an event to a person. Recording an event can never
break the request or job it is in: failures are logged as warnings.

To add an event: add it to `FunnelEvent.Name` (a migration), call `funnel.record(...)` where it happens, add it to
the table above, and add a test.

## Cloudflare Web Analytics

- Loaded from `https://static.cloudflareinsights.com/beacon.min.js`. When the token is set, the Content Security
  Policy allows exactly that script host and `https://cloudflareinsights.com` for its reports.
- **Left off** every page whose address carries a secret token or belongs to someone: free-check results (`/check/…`),
  report and payment links (`/audit/r/…`, `/audit/pay/…`), and signed-in, account and staff pages
  (`topnotch/analytics.py`). Our pages don't put personal data in query strings.
- No cookies, no fingerprinting, no cross-site tracking (Cloudflare's own description of the product).

## Errors and performance (not analytics)

Errors go to Sentry and the logs (`topnotch/sentry.py`, `topnotch/observability.py`); AI call times are in the
staff AI page. See docs/16-security.md for what each one keeps.
