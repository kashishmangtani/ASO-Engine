# Email security: provider, SPF, DKIM and DMARC

The site sends sign-up codes, sign-in codes, password resets, receipts, discovery-call follow-ups and alerts. Email
is the way into every account, so the sending domain must be protected against spoofing.

What the code already does:
- Production and staging refuse to start without `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` and
  `DEFAULT_FROM_EMAIL` (`topnotch/settings.py`, tested in `core/tests/test_settings.py`).
- Email is always encrypted: port 587 uses STARTTLS, port 465 uses SSL; there is no unencrypted setting.
- Staging only delivers to addresses on `STAGING_EMAIL_ALLOWLIST`.
- `scripts/check_email_dns.py` checks the DNS records below and fails if any is missing or unsafe.

## Choosing the provider (checked 28 December 2026)

| Provider | Free plan | First paid plan | Notes |
|---|---|---|---|
| **Resend** (recommended) | 3,000 emails a month, at most 100 a day; no branding added | Pro, $20 a month for 50,000 | SMTP and API; simple DNS setup; DKIM and SPF on a `send.` subdomain |
| Postmark | 100 emails a month (stops at the cap) | about $15 a month for 10,000 | Excellent delivery, but the free plan is too small for real use |
| Amazon SES | No free tier for new SES accounts since July 2026 (new AWS accounts get credits) | about $0.10 per 1,000 | Cheapest at volume; more setup (sandbox exit, IAM) |
| Brevo | 300 emails a day | about $9 a month | Free plan adds a "Sent with Brevo" footer and SMTP must be activated by support |

**Recommendation: Resend's free plan.** At launch we send far fewer than 100 emails a day (each sign-up or sign-in is
one email), it adds no footer, and upgrading is a plan change with no DNS changes. Move to Pro ($20 a month) if daily
sending regularly passes about 80, so codes never stop arriving. Check the prices on each provider's page before
signing up; they change.

## Setting it up (Needs human, about 30 minutes)

1. Sign up at resend.com. **Domains → Add domain**: use your real sending domain (the one in `DEFAULT_FROM_EMAIL`).
2. Resend shows the DNS records to add. In **Cloudflare → DNS → Records**, add each exactly as shown, with the proxy
   **off** (grey cloud). Typically:
   - **DKIM:** a TXT record named `resend._domainkey` holding a long `p=...` key.
   - **SPF and bounces:** on the `send` subdomain, a TXT record `v=spf1 include:amazonses.com ~all` and an MX
     record pointing to Resend's feedback address.
3. Add **DMARC** yourself (Resend doesn't create it). A TXT record named `_dmarc`:

   ```
   v=DMARC1; p=none; rua=mailto:dmarc@<your-domain>; adkim=s; aspf=r; pct=100
   ```

   `rua` is where the daily reports go: use a mailbox you read, or a free DMARC report service.
4. Also protect the bare domain from being used by anyone: if nothing else sends email as `@<your-domain>`, add a TXT
   record on the root `v=spf1 -all` (only if there is no other SPF record there; a domain may have only one).
5. Back in Resend, press **Verify**. Then **API Keys → Create** with "Sending access" only, and put it on the server
   yourself in `deploy/.env`:

   ```
   EMAIL_HOST=smtp.resend.com
   EMAIL_PORT=587
   EMAIL_HOST_USER=resend
   EMAIL_HOST_PASSWORD=<the API key>
   DEFAULT_FROM_EMAIL=<Brand> <hello@<your-domain>>
   ```

   Redeploy, then sign up with a test address and check the code arrives (and lands in the inbox, not spam).
6. Run the checker from your computer:

   ```
   python scripts/check_email_dns.py <your-domain> --dkim-selector resend --spf-domain send.<your-domain> --spf-include amazonses.com
   ```

## Tightening DMARC

| When | Change `p=` to | What it does |
|---|---|---|
| Day 1 | `none` | Reports only; nothing is blocked |
| After two weeks of reports showing only Resend (and any other service you use) passing | `quarantine` | Forged email goes to spam |
| Two more clean weeks | `reject` | Forged email is refused |

Each step is a one-line DNS change. Run the checker after each change. If you later add another service that sends as
your domain (a newsletter tool, Google Workspace), add its DKIM and SPF records first, then check the reports again.

## If the key leaks

Revoke it in Resend (**API Keys**), create a new one, update `EMAIL_HOST_PASSWORD` on the server and redeploy
(`docs/runbooks/key-rotation.md`). A leaked sending key can send email as you, so treat it like a password.
