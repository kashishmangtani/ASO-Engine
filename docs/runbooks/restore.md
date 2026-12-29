# Runbook: restoring the database from a backup

Use this when data is lost or damaged (a bad migration, a deleted table, a broken server). For a bad *code*
release, roll back instead (`docs/runbooks/rollback.md`): that never touches the data.

**What you have:** an encrypted backup every hour (kept 48 hours) and every day at 02:30 UTC (kept 30 days) in the
private R2 bucket, `postgres/hourly/` and `postgres/daily/`, plus the same in the second copy if you set one up
(`OFFSITE_*`). At most about an hour of data can be lost. **You need `BACKUP_PASSPHRASE`** (your password
manager): without it no backup can be opened.

## Before you start
1. Note the time the damage happened, as precisely as you can. You'll restore the last backup **before** it.
2. Stop customers writing more data while you restore:
   `cd ~/topnotch/deploy && docker compose stop web worker scheduler`
   (Cloudflare shows its error page meanwhile; nothing else is lost.)
3. Take a safety copy of the damaged database first, so nothing is lost for good:
   `docker compose --profile backup run --rm backup daily`
   (It goes to `postgres/daily/` with the current time in its name.)

## Restore
1. List the backups, newest last:
   ```
   docker compose --profile backup run --rm --entrypoint rclone backup lsf r2:$R2_BUCKET/postgres/hourly/
   docker compose --profile backup run --rm --entrypoint rclone backup lsf r2:$R2_BUCKET/postgres/daily/
   ```
   Names are UTC times: `topnotch-20261224T143000Z.dump.enc` is 24 Dec 2026, 14:30 UTC (20:00 in India).
2. Optional, but wise when there's time: prove that backup opens, without touching live data. The drill restores
   the newest backup into a throwaway database and checks it:
   `docker compose --profile backup run --rm --entrypoint drill.sh backup`
3. Restore (this **replaces** the live data with the backup's):
   ```
   docker compose --profile backup run --rm --entrypoint restore.sh backup hourly/topnotch-YYYYMMDDTHHMMSSZ.dump.enc
   ```
   If R2 itself is the problem, add `offsite` at the end to restore from the second copy.
4. Start the site again: `docker compose up -d web worker scheduler`, then
   `docker compose exec -T web python scripts/post_deploy_check.py https://<site>`.
5. Sign in and look at a recent order and a customer's dashboard.

## Afterwards
- Payments made between the backup and the restore are in Razorpay but not in the database. Razorpay → Payments
  and Subscriptions, filter by that time window, and compare with the orders and billing pages. If Razorpay offers
  to re-send a webhook, that is safe: the handler ignores events it already has. Otherwise fix the few records by
  hand.
- Sign-ups, reports and leads from that window are gone; email affected customers if any.
- **Account closures from that window come back** (the person's data is in the backup again). Find them in the
  server logs and run them again, or you'd be breaking a deletion promise:
  ```
  docker compose logs web --since <backup time, e.g. 2026-12-24T14:30:00Z> | grep -o "account closed: user_id=[0-9]*"
  docker compose exec web python manage.py shell -c "from accounts.models import User; from accounts.personal_data import close_account; [close_account(User.objects.get(pk=pk)) for pk in [<ids>]]"
  ```
  If the logs have rotated past that time, the email provider's log of "account closed" goodbye emails lists them.
- Write down what happened, when, the backup used and how long it took (the same line format the drill uses).

## The monthly drill
The scheduler runs `drill.sh` on the 1st of each month at 04:00 UTC: it restores the newest backup into a
throwaway database, checks that every live table is there and that the backup is under 26 hours old, times it,
drops the throwaway database, stores a one-line result in R2 (`drills/`) and emails it to `ALERT_EMAILS`.
A line looks like:

    drill 20270101T040000Z result=PASS backup=hourly/topnotch-20270101T033000Z.dump.enc seconds=4 age_hours=0 tables=23/23 users=… orders=…

If the email says FAIL, or no email arrives on the 1st (set `DRILL_HEARTBEAT_URL` to be told automatically), run
the drill by hand (step 2 above) and read its output. Every pull request also runs the whole backup, drill and
restore in CI (`scripts/backup_roundtrip.sh`).

## Drill log
Record each drill you look at (the monthly email, or one run by hand).

| Date | Backup | Result | Time to restore | Checked by |
|---|---|---|---|---|
| 2026-12-24 | CI-style round trip on a local copy (fake data) | PASS: 23/23 tables, row counts match | 3 s | Claude (code), during Phase 5 |
