# Runbook: a key has leaked (or is due for rotation)

Use this when a secret may have been seen by someone who shouldn't have it: pasted in a chat or ticket, committed,
shown on screen, left on a lost laptop, or flagged by gitleaks or GitHub secret scanning. Also use it for planned
rotation (once a year, or when someone with server access leaves).

**Golden rule: revoke first, investigate second.** A leaked key is being used within minutes. Each section below
issues the new key, switches the site over, then revokes the old one. **If the leak is confirmed, revoke the old key
first** and accept a few minutes of that feature being down.

All server commands run in `~/topnotch/deploy` on the production server (for staging: add
`-f docker-compose.staging.yml --env-file staging.env` and edit `staging.env` instead of `.env`).
Never paste a secret into chat, a ticket, a commit or a shell command that lands in your shell history: edit the
file with `nano .env`.

## 0. First five minutes (any leak)
1. Find out **which** secret leaked, and from where (file, commit, screenshot, message). Write down the time.
2. If it was committed to git: rotating the key is what matters. Rewriting git history doesn't un-leak it (forks and
   caches keep it), so don't spend the first hour on that.
3. Go to the section for that service below and do it now.
4. Afterwards, check that service's logs for use you don't recognise (each section names where).
5. Note what happened in `docs/10-decisions-log.md` (date, which key, how it leaked, what you changed).

## Applying a change to `deploy/.env`
`docker compose up -d` recreates every container whose settings changed (the web site restarts in a few seconds).
Then check:
```sh
docker compose ps                     # web shows "healthy"
docker compose exec -T web python scripts/post_deploy_check.py https://topnotchlisting.com
```

---

## Claude (Anthropic API key): `ANTHROPIC_API_KEY`
1. console.anthropic.com → **Settings → API keys → Create key**. Name it `topnotch-production-YYYY-MM`.
   Put it in the same workspace as the old one (so the monthly spend limit still applies).
2. On the server: set `ANTHROPIC_API_KEY=` to the new key in `.env`, then `docker compose up -d`.
3. Back in the console, on the old key: **⋯ → Disable**, and later **Delete**.
4. Check: buy a test audit on staging, or run
   `docker compose exec -T web python -c "import anthropic; print(anthropic.Anthropic().models.list().data[0].id)"`.
5. Look for misuse: console → **Usage**, filtered to the old key. Unexpected spend: contact Anthropic support.
6. If the leak is confirmed and you can't rotate right now: set `AI_KILL_SWITCH=true` in `.env` and
   `docker compose up -d web`. That stops every AI call from the site; the old key still needs disabling.

## Database passwords: `POSTGRES_PASSWORD`, `DB_OWNER_PASSWORD`, `DB_APP_PASSWORD`
The database only listens on the internal Docker network, so a leaked password alone can't be used from outside.
Rotate anyway.
1. Generate new values: `openssl rand -hex 32` (one each). Put them in `.env`.
2. Owner and app roles (the script resets both passwords from `.env`):
   ```sh
   docker compose up -d db                     # db picks up the new values (data is kept)
   docker compose exec db sh /docker-entrypoint-initdb.d/10-roles.sh
   docker compose up -d                        # migrate and web reconnect with the new passwords
   ```
3. Superuser (`POSTGRES_PASSWORD` only applies when the database is first created, so change it by hand):
   ```sh
   docker compose exec db psql -U topnotch -d topnotch -c "\password topnotch"   # type the new value twice
   ```
4. Check: `docker compose ps` shows web healthy, and a backup works:
   `docker compose --profile backup run --rm backup`.

## Redis password: `REDIS_PASSWORD`
1. New value (`openssl rand -hex 32`) in `.env`, then `docker compose up -d`. Redis and web restart together.
   Rate-limit counters and cached values reset, which is harmless.
2. Check: `docker compose ps` shows web healthy, and `/healthz` returns `ok`.

## Django secret key: `DJANGO_SECRET_KEY`
It signs sessions, CSRF tokens and sign-in codes, and encrypts two-factor secrets.
1. New value: `openssl rand -hex 32`.
2. In `.env`: move the current key into `DJANGO_SECRET_KEY_FALLBACKS` (comma-separated if one is already there), and
   set `DJANGO_SECRET_KEY` to the new one. `docker compose up -d`.
3. **Keep the old key in the fallbacks.** Two-factor secrets created before the change stay encrypted with it.
   **If the old key itself leaked:** sign everyone out by removing it from the fallbacks and clearing sessions
   (`docker compose exec web python manage.py shell -c "from django.contrib.sessions.models import Session; Session.objects.all().delete()"`).
   Then ask staff and customers with 2FA to set it up again: their old 2FA secrets can't be read any more.
4. Check: sign in to staging or production, including with 2FA.

## Razorpay API key: `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`
1. dashboard.razorpay.com (switch to **Live mode** for production, **Test mode** for staging) →
   **Account & Settings → API Keys → Regenerate Key**. The old key stops working immediately, and the secret is shown
   only once.
2. Put both values in `.env` straight away, then `docker compose up -d`.
3. Check: start a checkout (on staging with test keys, or a production order you cancel), and confirm the Razorpay page opens.
4. Look for misuse: dashboard → **Transactions → Payments / Refunds / Payouts** for activity you didn't start.

## Razorpay webhook secret: `RAZORPAY_WEBHOOK_SECRET`
1. New value: `openssl rand -hex 32`. Put it in `.env` and `docker compose up -d`.
2. Immediately: Razorpay dashboard → **Account & Settings → Webhooks → (the topnotchlisting.com webhook) → Edit** →
   paste the same secret → **Save**.
3. Deliveries in the minute between the two steps fail the signature check and are refused (rule 19). Razorpay retries
   them automatically for 24 hours, and the handler ignores repeats, so nothing is lost.
4. Check: the webhook's **Recent deliveries** in Razorpay show `200` again after the next payment event.

## Email (SMTP): `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`

With Resend the password is an API key: revoke it under **API Keys** and create a new one with sending access only (`docs/email-security.md`).
1. The provider's dashboard (Resend: **API Keys**; Postmark: **Server → API Tokens**) → create a new token with
   sending access only.
2. Put it in `.env`, `docker compose up -d`.
3. Check: `docker compose exec web python manage.py sendtestemail you@example.com` (use your own address) arrives.
4. Revoke the old token in the provider's dashboard.
5. Look for misuse: the provider's sending log, for messages you didn't send. A leaked sending key is used for spam
   that hurts the domain's reputation, so check DMARC reports too.

## Cloudflare Turnstile: `TURNSTILE_SECRET_KEY`
The site key is public by design; only the secret key matters.
1. dash.cloudflare.com → **Turnstile → (the widget) → Settings → Rotate secret key**. If it leaked, choose to make the
   old key stop working immediately.
2. Put the new secret in `.env`, `docker compose up -d`.
3. Check: submit the free check form on the live site; it should succeed.

## Backup storage (Cloudflare R2): `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`
1. dash.cloudflare.com → **R2 → Manage R2 API Tokens → Create API token**: permission **Object Read & Write**,
   scoped to the one backups bucket only.
2. Put both values in `.env`.
3. Check: `docker compose --profile backup run --rm --entrypoint rclone backup lsl r2:topnotch-backups/postgres/`
   lists the backups, and `docker compose --profile backup run --rm backup` uploads a new one.
4. Delete the old token on the same R2 page.
5. If it leaked: the backups are encrypted, so a leaked R2 token alone exposes no data. It could delete backups,
   though. Check that the bucket still holds the last 30 nights.

## Backup passphrase: `BACKUP_PASSPHRASE`
Backups already made can only be opened with the passphrase they were made with.
1. Make a new one (at least 24 characters) and save it in your password manager **next to** the old one, with dates.
2. Put it in `.env`. The next nightly backup uses it.
3. Keep the old passphrase until the last backup made with it has aged out (`BACKUP_RETENTION_DAYS`, 30 days).
4. If the old passphrase **and** the R2 token both leaked, someone could have downloaded and opened old backups.
   Treat that as a personal-data breach: rotate both, then get legal advice the same day. Under India's DPDP Act
   and the GDPR, affected people and the regulator may have to be told, with short deadlines.

## GitHub deploy key: `DEPLOY_SSH_KEY`
The key can only run `scripts/deploy.sh` for a commit already on `main`, but rotate it if it leaks.
1. On your computer: `ssh-keygen -t ed25519 -C github-deploy -f deploy_key -N ""`.
2. On the server, in `~deploy/.ssh/authorized_keys`, replace the old `github-deploy` line with the new public key
   (`deploy_key.pub`), keeping the `command="/home/deploy/topnotch/scripts/deploy.sh",no-port-forwarding,...`
   prefix exactly as it was.
3. GitHub → repository → **Settings → Environments → production → DEPLOY_SSH_KEY → Update** with the contents of
   `deploy_key` (the private key).
4. Delete both key files from your computer.
5. Check: re-run the last **Actions → deploy** run, or approve the next one.

## Cloudflare account, Oracle Cloud account, GitHub account
These aren't in `.env`, but a leak of their passwords or recovery codes is worse than any key above.
1. Change the password, and confirm two-factor sign-in is on (use a security key or an authenticator app, not SMS).
2. Revoke every API token and session you don't recognise:
   - Cloudflare: **My Profile → API Tokens**
   - Oracle Cloud: **Identity → Users → API keys**
   - GitHub: **Settings → Sessions, and Personal access tokens**
3. Check the account's audit log for changes you didn't make:
   - Cloudflare: **Manage Account → Audit Log**
   - Oracle Cloud: **Governance → Audit**
   - GitHub: **Settings → Security log**

## Not used yet
No OAuth / social sign-in is used (accounts are email and password with 2FA), so there are no OAuth client secrets to rotate.
The legacy FastAPI app was retired on 2026-12-26 and never ran in production, so its `ADMIN_PASSWORD`,
`CAL_WEBHOOK_SECRET` and engine keys (OpenAI, Perplexity, Gemini) are no longer read by anything. If you ever created
real values for them, revoke those at the provider and delete them from any `.env` file.
