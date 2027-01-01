# 18. Deployment: Oracle Cloud (free) + Cloudflare

Approved 2026-12-19. The Django site runs on **one Oracle Cloud Always Free server** (Mumbai), with
**Cloudflare** (free plan) in front for DNS, caching, DDoS protection and the visitor-facing HTTPS certificate.
Everything lives in `deploy/`.

```
Visitor ──HTTPS──▶ Cloudflare ──HTTPS (origin cert, Full strict)──▶ Caddy :443 ──▶ web (Django + uvicorn)
                                                                     │  /static/ from disk     │
                                                                     │                         ├─▶ db (Postgres 16)    internal network,
                                                                     │                         └─▶ redis (rate limits)  no internet access
                                                      scheduler ─▶ hourly+daily backup ─encrypted─▶ Cloudflare R2 (private bucket)
```

| Piece | What it does | Security rules |
|---|---|---|
| `deploy/docker-compose.yml` | Runs web, worker, db, redis, caddy and the backup scheduler; `backup` on demand | Only Caddy publishes ports; db and redis are on an internal network (1, 13) |
| `deploy/Dockerfile` | Django image, unprivileged user | Starts only if `check --deploy` passes (10, 17) |
| `deploy/Caddyfile` | HTTPS, www → bare domain, static files, security headers, refuses unknown hosts | 9, 18; visitor IP trusted only from Cloudflare (4, 11) |
| `deploy/backup/` | `pg_dump` → AES-256 encryption → R2 (and an optional second copy): hourly kept 48 h, daily kept 30 days; `schedule.sh`, `drill.sh` (monthly restore drill), `restore.sh` | 13 |
| `deploy/.env.example` | Every setting the server needs | Real `deploy/.env` is never committed |

**Free-plan caveats.** Oracle reduced the Always Free limits for free-tier accounts in August 2026 (reported:
2 Arm cores, 12 GB memory, which is plenty for this stack) and can reclaim idle free servers. Upgrading the
account to Pay As You Go reportedly keeps the Always Free resources at no charge and avoids reclamation; it needs
a card on file. Check the current terms on Oracle's [Always Free resources](https://docs.oracle.com/iaas/Content/FreeTier/resourceref.htm) page.

---

## One-time setup

Only the owner can do steps 1 to 3: they need your identity, card or KYC.

### 1. Cloudflare: domain, Turnstile, R2
1. Create a Cloudflare account, **Add a site** → `topnotchlisting.com` → Free plan.
2. At the registrar where you bought the domain, replace the nameservers with the two Cloudflare gives you.
   Wait until Cloudflare shows the site as **Active**.
3. **SSL/TLS → Overview**: set mode to **Full (strict)**. **Edge Certificates**: turn on *Always Use HTTPS*.
   Leave HSTS off in Cloudflare (the site already sends it).
4. **SSL/TLS → Origin Server → Create Certificate**: RSA, hostnames `topnotchlisting.com, *.topnotchlisting.com`,
   15 years. Keep the two text blocks (certificate and private key) for step 3.4. Never commit or email them.
5. **Turnstile → Add widget**: hostname `topnotchlisting.com`, mode Managed. Keep the site key and secret key.
6. **R2 → Create bucket** `topnotch-backups` (it is private by default; do not connect a public domain).
   **Manage R2 API tokens → Create**: permission *Object Read & Write*, restricted to that one bucket. Keep the
   access key ID, secret access key and your account ID.

### 1b. Razorpay and Anthropic: payments and the paid report
**Going live before Razorpay approves you:** set `PAYMENTS_ENABLED=false` in `deploy/.env`. The site then starts
without the Razorpay values or `ANTHROPIC_API_KEY` (it only writes the paid report); plan and audit buttons open the contact form with the plan chosen, checkout pages send
visitors there, and the self-serve paid audit is hidden. When the live keys arrive, add them and `ANTHROPIC_API_KEY`, set
`PAYMENTS_ENABLED=true` and run `docker compose up -d`, then `sync_razorpay_plans` (step 4b).

1. Complete Razorpay KYC. It asks for the Terms, Privacy, Refund/Cancellation and Contact pages: they are at
   `/terms`, `/privacy`, `/refunds` and `/contact`, still marked "Draft – owner to review". Fill in the
   [square-bracket] details and remove the draft banner first.
2. To charge US dollars, ask Razorpay to enable **International payments** (separate approval after KYC).
3. **API Keys → Generate** (live mode): keep the key ID and key secret.
4. **Webhooks → Add new webhook**: URL `https://topnotchlisting.com/webhooks/razorpay`, active events
   **payment_link.paid** and the subscription events **subscription.authenticated, .activated, .charged,
   .pending, .halted, .cancelled, .completed, .paused, .resumed, .updated**; secret from `openssl rand -hex 32`.
   Keep the secret.
4a. Ask Razorpay to enable **Subscriptions**, and **international recurring payments** for USD plans (separate approvals).
4b. After the first deploy with the keys set, run once on the server:
   `docker compose exec web python manage.py sync_razorpay_plans` (use `--dry-run` first to see the 12 plans and prices).
   Run it again after any price change.
5. At [console.anthropic.com](https://console.anthropic.com), create an API key for the server.

### 1c. Email: sign-up codes, sign-in codes and password resets
Accounts send email (confirmation codes, sign-in codes, password reset codes, and notices when a password,
email or 2FA setting changes). Use a transactional provider that offers SMTP, such as Resend or Postmark (doc 12).
1. Create the account and add your domain. Add the SPF, DKIM and DMARC records it gives you in Cloudflare **DNS**
   and wait until the provider shows the domain as verified (otherwise codes land in spam).
2. Create SMTP credentials and put them in `.env`: `EMAIL_HOST`, `EMAIL_PORT` (587, or 465 for SSL),
   `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, and `DEFAULT_FROM_EMAIL` (e.g. `TopNotchListing <hello@topnotchlisting.com>`).
   The site refuses to start in production without them. Locally, emails print to the console instead.

### 2. Oracle Cloud: the server
1. Sign up at [cloud.oracle.com](https://cloud.oracle.com/free) with home region **India West (Mumbai)**.
2. **Compute → Instances → Create**: image **Ubuntu 24.04**, shape **VM.Standard.A1.Flex** (Ampere, Always Free),
   2 OCPU / 12 GB. Add your SSH public key. No password login.
3. **Reserve a public IP** (Networking → Reserved public IPs) and attach it, so the address never changes.
4. **Networking → the instance's VCN → Security list → Ingress rules**:
   - TCP 22 from **your own IP only** (`<your-ip>/32`).
   - TCP 443 (and 80) from each Cloudflare range listed at [cloudflare.com/ips](https://www.cloudflare.com/ips/)
     (the same list is in `deploy/Caddyfile`). Remove any `0.0.0.0/0` rule for 80/443.
5. In Cloudflare **DNS**, add `A @ <reserved IP>` and `A www <reserved IP>`, both **Proxied** (orange cloud).

### 3. On the server
```bash
ssh ubuntu@<reserved IP>
```
```bash
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 git unattended-upgrades
```
```bash
sudo usermod -aG docker ubuntu && exit
```
Oracle's Ubuntu image also blocks ports in its own firewall. Open 80 and 443 (log back in first):
```bash
sudo iptables -I INPUT 6 -p tcp -m multiport --dports 80,443 -j ACCEPT && sudo netfilter-persistent save
```
1. Get the code: `git clone https://github.com/kashishmangtani/ASO-Engine.git topnotch && cd topnotch/deploy`
   (a private repository needs a read-only deploy key).
2. `cp .env.example .env && chmod 600 .env`, then fill in every value. Generate each password and the secret key
   with `openssl rand -hex 32`. There are three database passwords, one per role (`POSTGRES_PASSWORD`,
   `DB_OWNER_PASSWORD`, `DB_APP_PASSWORD`; see "Database roles" below), and `ALERT_EMAILS` is required. Store `BACKUP_PASSPHRASE` in your password manager: without it no backup can be restored.
3. `mkdir -m 700 certs`, then paste the Cloudflare origin certificate into `certs/origin.pem` and the private key
   into `certs/origin.key`; `chmod 600 certs/*`.
4. Start: `docker compose up -d --build`. The one-shot `migrate` service updates the database first; the web
   container starts only if it succeeded, and refuses to start if any production setting is missing, `check --deploy`
   warns, or its database role could skip row-level security. Read why with `docker compose logs migrate web`.
5. Backups need no cron entry: the `scheduler` service starts with the rest and runs an encrypted backup every hour
   at :30 (kept 48 hours) and a daily one at 02:30 UTC (kept `BACKUP_RETENTION_DAYS`), plus a restore drill on the
   1st of each month (`docs/runbooks/restore.md`). Check it once now:
   `docker compose --profile backup run --rm backup daily`, then look for the file in the R2 bucket
   (`postgres/daily/`). `docker compose logs scheduler` shows each run.
6. The nightly data clean-up (old free-check leads, unpaid orders, old logs; India's DPDP Act) runs at 03:15 UTC
   inside the worker (Celery beat); no cron entry either. **If you added the old cron entries, remove them**
   (`crontab -e`), or the backup and clean-up run twice.
7. Monitoring (free): see "Monitoring and alerts" below. Set it up before announcing the site.
8. Cloudflare firewall and rate limits: follow `docs/21-cloudflare-waf.md`.

### 4. After every deploy (rule 17)
From any machine:
```bash
python scripts/post_deploy_check.py https://topnotchlisting.com
```
Every check must pass. Also run `docker compose ps` (all services healthy) and look at `docker compose logs --tail 50 web`.

---

## Environments: dev and prod (in GitHub)

| | `dev` branch → **development** environment | `main` branch → **production** environment |
|---|---|---|
| What it is | Where every change lands first and is tested | What the live site runs |
| How changes arrive | PR from a feature branch; CI must pass | PR from `dev` only (the `branch-flow` check enforces it); CI must pass |
| On every push | Tests (including browser tests), the production image is built for Arm, then that commit is deployed to **staging** (once connected, below) | Tests, Arm build, then **waits for the owner's approval**, then deploys that exact commit |
| Secrets (Settings → Environments) | Razorpay **test** keys, a separate Anthropic key, Turnstile test keys, plus `STAGING_DEPLOY_HOST`, `STAGING_DEPLOY_SSH_KEY`, `STAGING_DEPLOY_KNOWN_HOSTS` | Live keys, plus `DEPLOY_HOST`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS` |
| Protection | No force-push or deletion; CI must pass | No force-push or deletion; changes only by PR; CI and `branch-flow` must pass |

**Releasing:** merge feature PRs into `dev`, test, then open a PR `dev` → `main`. After it merges, open
**Actions → deploy**, review the run and click **Approve and deploy** on the production step. To roll back, revert
on `dev` and promote again.

Testing before release happens on your computer (`APP_ENV=development python manage.py runserver`), in CI, and on
staging, which gets every merge into `dev` automatically once it is connected (below).

### Connecting the production deploy (once the server exists)
Until these secrets are set, the production step stops with "Production server not configured yet" and deploys nothing.
1. On the server, create a `deploy` user that owns `~/topnotch` and is in the `docker` group.
2. On your computer, make a key only for GitHub: `ssh-keygen -t ed25519 -f github-deploy -N "" -C github-deploy`.
3. Add `github-deploy.pub` to `/home/deploy/.ssh/authorized_keys` with a forced command, so the key can only deploy:
   `command="/home/deploy/topnotch/scripts/deploy.sh",no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-pty ssh-ed25519 AAAA… github-deploy`
4. In GitHub **Settings → Environments → production**, add the secrets `DEPLOY_HOST` (the server's address),
   `DEPLOY_SSH_KEY` (contents of `github-deploy`) and `DEPLOY_KNOWN_HOSTS` (output of `ssh-keyscan <host>`).
   Then delete the private key from your computer.
5. GitHub's runners connect from changing addresses, so port 22 can't stay limited to your own IP. Either open 22
   to all (password login is off and this key can only run `deploy.sh`), or keep 22 closed and reach the server
   through a Cloudflare Tunnel. Decide before launch.

`scripts/deploy.sh` accepts only a commit that is on `origin/main`, waits for the web container to be healthy,
then runs the post-deploy check (rule 17). A failure rolls back to the previous version and fails the workflow
(see "Rollback").

### Connecting the staging deploy
Until these secrets are set, the staging step prints "Staging not configured yet" and deploys nothing (the run still
passes). Do the "Staging" setup below first.
1. Staging needs **its own checkout**, so deploying `dev` never changes the code production runs:
   `git clone https://github.com/<owner>/<repo>.git /home/deploy/topnotch-staging` as the `deploy` user. Its
   `deploy/staging.env` lives in that checkout.
2. Make a second key, only for staging: `ssh-keygen -t ed25519 -f github-staging -N "" -C github-staging`.
3. Add `github-staging.pub` to `/home/deploy/.ssh/authorized_keys` with its own forced command:
   `command="DEPLOY_TARGET=staging /home/deploy/topnotch-staging/scripts/deploy.sh",no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-pty ssh-ed25519 AAAA… github-staging`
   This key can only deploy a commit that is on `origin/dev`, to staging.
4. In GitHub **Settings → Environments → development**, add `STAGING_DEPLOY_HOST`, `STAGING_DEPLOY_SSH_KEY`
   (contents of `github-staging`) and `STAGING_DEPLOY_KNOWN_HOSTS`. Then delete the private key from your computer.

## Database roles (row-level security, rule 1)
`deploy/db/init-roles.sh` runs automatically the first time the database volume is created:
- `topnotch`: the superuser. Used only for set-up and backups (a backup must contain every organisation's rows).
- `topnotch_owner`: owns the tables; the one-shot `migrate` service connects as it to apply migrations.
- `topnotch_app`: what the website connects as. It can read and write rows but can't change tables, and Postgres
  limits every query to the signed-in customer's organisations. The site refuses to start as a superuser.

On a database created before this change, run the script once by hand, then redeploy:
`docker compose exec db sh /docker-entrypoint-initdb.d/10-roles.sh`.

## Monitoring and alerts
What each alert means and what to do: docs/runbooks/incidents.md.
- **Logs:** JSON lines with a `request_id` on each (also sent as the `X-Request-ID` header). Find one request or
  job: `docker compose logs --since 2h web worker | grep '<request_id>'`. Emails, keys and tokens are blanked.
- **Sentry (optional, free):** set `SENTRY_DSN` for grouped errors tagged with the release and environment, browser
  errors and a 10% timing sample. No personal data is sent (topnotch/sentry.py).
- **Health watch:** every 5 minutes the worker alerts on stuck paid reports, a high AI failure rate and unusual AI
  spend (core/watch.py), each at most once an hour.
- **Analytics:** `/staff/funnel/` (anonymous funnel counts) and, if `CLOUDFLARE_WEB_ANALYTICS_TOKEN` is set,
  Cloudflare Web Analytics for page views and Core Web Vitals (docs/analytics.md).
- **Error emails:** every server error, failed or mismatched payment, refused AI call and bad webhook signature is
  emailed to `ALERT_EMAILS` (at most `ALERTS_PER_HOUR` per problem; never form data or cookies).
- **Uptime:** create a free monitor (UptimeRobot or Better Stack) for `https://topnotchlisting.com/readyz`, every
  1–5 minutes, expecting `200` and the text `ok`, alerting your email and phone. `/readyz` checks the database,
  Redis, that every migration is applied, that the background worker checked in within 5 minutes, and that at
  least one AI model is available (it reads the circuit breakers; it never calls Claude). Which part failed is in
  the logs and the error email. (`/healthz` is the lighter check Docker and deploys use.)
- **Backups:** free Healthchecks.io checks, each URL in `deploy/.env`: `BACKUP_HEARTBEAT_URL` (1-day period, 2-hour
  grace), `BACKUP_HOURLY_HEARTBEAT_URL` (1-hour period, 30-minute grace) and `DRILL_HEARTBEAT_URL` (1-month period,
  1-day grace). A missed or failed backup or drill then emails you.
- **AI spending:** `AI_DAILY_BUDGET_USD` (all customers) and `AI_DAILY_BUDGET_PER_ORG_USD` cap each day's AI cost;
  `AI_KILL_SWITCH=true` then `docker compose up -d` stops every AI call at once. Also set a monthly spend limit in
  the Anthropic console.

## Staging (same server, test keys)
A full second copy of the site at `staging.topnotchlisting.com`, with its own database and Redis and **test** keys
(Razorpay `rzp_test_`, a separate low-limit Anthropic key), for trying changes before customers see them.
1. DNS: add `staging` (proxied) in Cloudflare; the origin certificate already covers `*.topnotchlisting.com` if you
   issued it for the wildcard (otherwise issue one that does).
2. In staging's own checkout (`~/topnotch-staging/deploy`, see "Connecting the staging deploy"):
   `cp staging.env.example staging.env && chmod 600 staging.env`, fill it in (new passwords, test keys).
3. Still there: `docker compose -f docker-compose.staging.yml --env-file staging.env up -d --build`. Staging's
   image is `topnotch-web-staging`, so it never replaces production's `topnotch-web`.
4. In production's `.env` (`~/topnotch/deploy`) set `STAGING_DOMAIN`, `STAGING_USER` and `STAGING_PASSWORD_HASH`
   (`docker compose exec caddy caddy hash-password`), then `cp sites/staging.caddy.example sites/staging.caddy` and
   `docker compose up -d caddy`.
5. Put the host behind Cloudflare Access too (`docs/21-cloudflare-waf.md`), so only you can reach it. Staging pages
   also send `noindex`.
6. Staging is marked by `SITE_ENVIRONMENT=staging` in `staging.env`: every page shows a red STAGING banner, every
   response says noindex, and robots.txt disallows everything. **Email:** only addresses or `@domains` listed in
   `STAGING_EMAIL_ALLOWLIST` receive anything (subject starts with `[STAGING]`); other recipients are dropped and
   counted in the log. Leave it empty and staging sends no email at all.
7. Fake data: `docker compose -f docker-compose.staging.yml --env-file staging.env exec staging-web python manage.py
   seed_staging` adds three fake companies (owners on `@seed.example.com`, no passwords), each with a paid sample
   report, a pending order and a lead. `--reset` replaces them. It refuses to run on production.

Staging uses about 0.75 CPU and 1 GB of memory, well within the free server.

## Routine operations

| Task | Command (in `~/topnotch/deploy`) |
|---|---|
| Deploy a new version | Approve the production step in **Actions → deploy** (or by hand: `scripts/deploy.sh <commit on main>`) |
| Logs | `docker compose logs -f web` (or `caddy`, `db`) |
| Django management command | `docker compose exec web python manage.py <command>` |
| List backups | `docker compose --profile backup run --rm --entrypoint rclone backup lsl r2:topnotch-backups/postgres/` (hourly/ and daily/) |
| Restore a backup (replaces current data) | Follow `docs/runbooks/restore.md` (`restore.sh hourly/topnotch-YYYYMMDDTHHMMSSZ.dump.enc`) |
| Restore drill (safe: a throwaway database) | `docker compose --profile backup run --rm --entrypoint drill.sh backup` |
| Rotate a secret | Follow [the key-rotation runbook](runbooks/key-rotation.md) (one section per service) |
| Stop all AI calls now | Set `AI_KILL_SWITCH=true` in `.env`, then `docker compose up -d web` |
| See today's AI spend | `docker compose exec web python manage.py shell -c "from core.ai_budget import spent_today_microusd as s; print(s()/1e6, 'USD')"` |
| Preview the nightly clean-up | `docker compose exec web python manage.py purge_old_data --dry-run` |
| Create a staff account | `docker compose exec web python manage.py createsuperuser` (asks for email and password). At first sign-in they confirm their email with a code and must set up 2FA before any page works |
| Rotate `DJANGO_SECRET_KEY` | Set the new key and put the old one in `DJANGO_SECRET_KEY_FALLBACKS`, so sessions and 2FA keep working. Keep the old key there: 2FA secrets set up before the change stay encrypted with it |

Practise a restore once before launch, and after any change to the database setup.

## Rollback
Step-by-step guide: `docs/runbooks/rollback.md`. Each commit runs as its own CI-built image
(`ghcr.io/kashishmangtani/aso-engine:sha-<commit>`), so rolling back re-uses the previous image instead of rebuilding.


`scripts/deploy.sh` remembers the version that was live. After building the new one it waits for the health check,
then runs `scripts/post_deploy_check.py` (security headers, hidden admin and staff pages, CSRF, health, free-check
form and CAPTCHA, sign-in page, legal pages). If either fails, it checks out the previous version, rebuilds it, checks
it the same way, and emails you (exit code 5: rolled back, previous version live). If the previous version fails too,
the email says the site needs attention (exit code 6). The GitHub deploy job shows as failed in both cases.

**Rolling back by hand:** `scripts/deploy.sh <earlier commit on main>`.

**Only the code is rolled back, never the database.** Migrations that already ran stay applied, because undoing them
automatically could lose data. So every migration must keep working with the previous release's code:
- Adding a table, or a column that is nullable or has a default: safe.
- Renaming or removing a column or table: split it over two releases. First release: stop using it in the code.
  Second release: remove it.
- Making a column required: first release adds it as nullable and fills it; a later one adds the constraint.

Each pull request with a migration says in its description that it follows this rule.

## What was verified before merging
The full stack was built and run locally with a self-signed stand-in certificate:
- HTTP → HTTPS (308), www → bare domain (301), unknown host or direct-IP request → 421.
- Security headers on pages, redirects and static files; no `Server` or `Via` banner.
- A spoofed `CF-Connecting-IP` / `X-Forwarded-For` from a non-Cloudflare address is ignored; from a trusted proxy the
  visitor IP reaches Django.
- Backup → encrypted file → restore round trip; a wrong passphrase fails without touching the data.
- `scripts/post_deploy_check.py`: 21/21 checks passed.

Not yet verified (needs the real accounts): the Cloudflare origin certificate, R2 uploads, and an Arm (Ampere) build.

## Background jobs (the `worker` service)
Paid reports are written by a Celery worker (`core/tasks.py`), so no web request waits on Claude. It uses the same
image, database role and row-level security as the website, publishes no port, and takes jobs from the existing Redis.
- Check it: `docker compose ps worker` shows `healthy`; `docker compose logs --tail 50 worker`.
- If it is down, paid reports wait (the page says "writing your report"); once it is back, queued jobs run and a job
  stuck for 30 minutes is queued again the next time the buyer opens the page.
- Temporary Claude failures retry by themselves (about 1, 2, 4, 8, 16 minutes apart); after 6 attempts the owner gets an
  ERROR alert and the buyer sees "Try again".

## Vercel (free bridge, approved 2026-12-30)
Until the server above exists, the site can run on **Vercel's free (Hobby) plan** with **Neon** (free Postgres) and
**Upstash** (free Redis). Vercel's Hobby plan is for non-commercial use only; this is a short bridge, then move to Vercel
Pro or the server. Payments stay off (`PAYMENTS_ENABLED=false`).

```
Visitor ──HTTPS──▶ Vercel ──▶ api/index.py (Django, one Python function) ──▶ Neon Postgres (row-level security)
                     │ /static/ from the build                              └─▶ Upstash Redis (rate limits)
```

**Files:** `vercel.json` (routes, security headers on static files, only `main` deploys), `api/index.py` (entry; the
client IP comes from Vercel's `x-real-ip`), `vercel_build.sh` (runs on every production deploy: deploy checks
including the row-level-security role check, migrations as `topnotch_owner`, table grants for `topnotch_app`, static
files; it must stay at the top of the repository, because Vercel runs it from its own folder and publishes its output
under that folder's path), `.python-version` (the Python version for the build and the function), `.vercelignore`. CI
runs the whole build against a real Postgres (`scripts/vercel_build_check.sh`). A failed check stops the deploy and the previous version stays live.

**How deploys work here:** merging into `main` deploys (the dev → main release PR is the owner's approval). The GitHub
`deploy` workflow still runs and stops at "Production server not configured yet"; that is expected until the server exists.

### One-time setup (owner; Claude never handles keys)
1. **Neon** (neon.tech, free): create a project (region: Singapore or Mumbai if offered). In its SQL Editor, as the
   default `neondb_owner`, create the two roles row-level security needs. Use two different long random passwords,
   letters and digits only (32+ characters, from a password manager):
   ```sql
   CREATE ROLE topnotch_owner LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD 'owner-password-here';
   CREATE ROLE topnotch_app   LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD 'app-password-here';
   GRANT CONNECT, TEMPORARY ON DATABASE neondb TO topnotch_owner, topnotch_app;
   GRANT USAGE, CREATE ON SCHEMA public TO topnotch_owner;
   GRANT USAGE ON SCHEMA public TO topnotch_app;
   ```
   Then build two **direct** connection strings (not the `-pooler` host; the build refuses those), each ending
   `?sslmode=require`: one for `topnotch_owner`, one for `topnotch_app`.
2. **Upstash** (upstash.com, free): create a Redis database and copy its `rediss://` URL.
3. **Vercel** (vercel.com, Hobby): sign in with GitHub, **Add New → Project**, import `kashishmangtani/ASO-Engine`.
   Leave the framework as "Other". Before the first deploy, add these under **Settings → Environment Variables**,
   ticking **Production only**:

   | Name | Value |
   |---|---|
   | `ALLOWED_HOSTS` | `topnotchlisting.com,www.topnotchlisting.com,<project>.vercel.app` |
   | `DJANGO_SECRET_KEY` | 50+ random characters |
   | `DATABASE_URL` | the `topnotch_app` direct connection string |
   | `MIGRATION_DATABASE_URL` | the `topnotch_owner` direct connection string (used only during the build) |
   | `REDIS_URL` | the Upstash `rediss://` URL |
   | `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` | from Cloudflare Turnstile (add both domains to the widget) |
   | `PAYMENTS_ENABLED` | `false` |
   | `ANTHROPIC_API_KEY` | leave out while `PAYMENTS_ENABLED=false`; required once payments are on |
   | `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | your email provider's SMTP details |
   | `ALERT_EMAILS` | where error and security alerts go |
   | `AGENCY_NAME`, `AGENCY_EMAIL` | `TopNotchListing` and your business email |

   Optional: `SENTRY_DSN`, `CAL_BOOKING_URL`, `CAL_WEBHOOK_SECRET`, `CLOUDFLARE_WEB_ANALYTICS_TOKEN`.
   Set the production branch to `main` (**Settings → Environments → Production**) and the function region to
   **Singapore (sin1)**, next to the database (**Settings → Functions**), then **Deployments → Redeploy**.
4. **Domain:** in Vercel **Settings → Domains**, add `topnotchlisting.com` and `www.topnotchlisting.com`. Vercel shows
   the DNS records to add at GoDaddy (**My Products → DNS**): usually an `A` record for `@` and a `CNAME` for `www`.
   Remove GoDaddy's parking/forwarding records. Vercel issues the HTTPS certificate itself.
5. **Check:** `python scripts/post_deploy_check.py https://topnotchlisting.com` (rule 17), then create your staff
   account at `/account/signup/`, make it staff once in the Neon SQL editor
   (`UPDATE accounts_user SET is_staff = true WHERE email = 'you@example.com';`), and turn on two-factor before `/staff/`.

### What doesn't run on the free bridge
- **No always-on worker:** background jobs run inside the request (`ON_VERCEL`, `topnotch/settings.py`). Paid reports
  need payments, which are off. `/readyz` doesn't check for a worker here.
- **Scheduled jobs don't run:** the nightly data clean-up (retention periods are 90+ days, so a short bridge loses
  nothing) and the 5-minute health watch alerts. Errors still email `ALERT_EMAILS` and go to Sentry if set.
- **Backups:** Neon's own restore history only (free plan: a short window). The encrypted off-site backups and the
  restore drill come back with the server.

## Not included yet
- Payments (Razorpay): its own PR, after prices are confirmed.
- A pre-launch penetration test, load test and a timed restore drill (go-live step C).
