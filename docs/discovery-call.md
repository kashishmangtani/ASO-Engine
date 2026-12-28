# Free discovery call

A free 20-minute call that answers "is this right for my business, and which option fits?". It is separate from the
45-minute growth session included in the paid AI Search Audit.

## How it works
1. Visitors reach `/call/` from the home page, the pricing section and the free-check result page.
2. "Pick a time" opens the Cal.com booking page (`CAL_BOOKING_URL`). Without it, `/call/` points to the contact form.
3. Cal.com sends each booking, reschedule and cancellation to `/webhooks/cal`, signed with `CAL_WEBHOOK_SECRET`
   (`X-Cal-Signature-256`, HMAC-SHA256). Unsigned or wrongly signed deliveries are refused; retries change nothing.
4. You get an email for each new or moved booking, linking to `/staff/calls/`.
5. Before the call: press **Scan website** to run the 17 checks on the caller's site (in the background, through the
   SSRF guard). After the call: set the **outcome**. For the AI Search Audit, Starter or Pro, press **Email link** to
   send one email with the matching checkout link (once per call).
6. The funnel page counts "Discovery call booked" and "Discovery call held" (an outcome other than "Didn't attend").

## Setting up Cal.com (free plan), once
1. Sign up at cal.com and connect your calendar.
2. **Event types → New**: title "Discovery call", duration **20 minutes**, location Google Meet or Zoom.
3. **Advanced → Booking questions**: keep Name and Email, and add three questions with exactly these identifiers:

   | Identifier | Label | Type | Required |
   |---|---|---|---|
   | `website` | Your website | Short text | No |
   | `business-type` | Type of business | Short text | Yes |
   | `goals` | What would you like help with? | Long text | No |

4. **Limits**: set your available hours and a limit, for example at most 5 bookings a week and 12 hours' notice.
5. Copy the event's public link (e.g. `https://cal.com/yourname/discovery-call`) into `CAL_BOOKING_URL` in
   `deploy/.env` on the server yourself.
6. **Settings → Developer → Webhooks → New**: subscriber URL `https://<your-site>/webhooks/cal`, events **Booking
   created**, **Booking rescheduled** and **Booking cancelled**, and a long random secret. Put the same secret in
   `CAL_WEBHOOK_SECRET` in `deploy/.env` yourself. Redeploy.
7. Book a test call yourself and check it appears on `/staff/calls/`, then cancel it.

## Personal data
Each call keeps the name, email, website, type of business, the answers, the time and the outcome. It is included in
the person's data download, deleted when they close their account, and purged after `RETENTION_DISCOVERY_CALLS_DAYS`
(365 by default). Cal.com is listed in the Privacy Policy.
