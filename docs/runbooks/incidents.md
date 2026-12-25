# Incident runbook: what each alert means and what to do

Every alert email names a section of this page. Alerts come from three places:
- **The health watch** (`core/watch.py`): the worker checks every 5 minutes and emails at most once an hour per problem.
- **Error logs**: any ERROR line is emailed by `topnotch/alerts.py`, at most 3 an hour for the same error.
- **Outside monitors**: the uptime monitor on `/readyz`, the backup and drill heartbeats, and Sentry (if it's on).

To find everything that happened during one request or job, copy the `request_id` from the alert, Sentry or the
`X-Request-ID` response header, and search the logs for it:

```sh
docker compose -f deploy/docker-compose.yml logs --since 2h web worker | grep '<request_id>'
```

Logs are JSON lines, so `| jq 'select(.level=="ERROR")'` filters them.

## stuck-reports
**Alert:** "N paid report(s) stuck in the queue."
**Means:** a paid report has been waiting or being written for over 30 minutes, or retrying for over 3 hours.
The buyer is waiting.
1. Is the worker running? `docker compose -f deploy/docker-compose.yml ps worker`. If `/readyz` also fails with
   `worker`, restart it: `docker compose -f deploy/docker-compose.yml restart worker`.
2. Look at the worker's last lines: `docker compose -f deploy/docker-compose.yml logs --since 1h worker`.
   Look for `Job core.tasks.generate_report finished: FAILURE` and its traceback.
3. If Claude is down (see ai-failures), the report retries by itself. If it has already failed, the buyer can press
   "Try again" on their report page once Claude is back, or you can re-queue it from the Django shell
   (a stuck or failed report is queued again; a running or finished one is left alone):

   ```sh
   docker compose -f deploy/docker-compose.yml exec web python manage.py shell -c "
   from accounts.rls import system_access
   from core.models import Order
   from core.tasks import queue_report
   with system_access('runbook: re-queue a stuck report'):
       print(queue_report(Order.objects.get(reference='<ref>').pk, retry=True))"
   ```
4. Email the buyer if the report is more than an hour late.

## ai-failures
**Alert:** "N of M AI calls in the last hour got no reply."
**Means:** Claude is timing out or returning errors. The circuit breaker switches to the fallback model after
5 failures, and paid reports retry by themselves.
1. Check https://status.anthropic.com.
2. Open the staff AI page (`/staff/ai-spend/`): look at the breakers and at the "Time" column for failed calls.
3. Look for the reason: `logs --since 1h worker | grep -i anthropic`. If it says the key is invalid or out of
   credit, fix that in the Anthropic console. The key itself is changed only by the owner (docs/runbooks/key-rotation.md).
4. If it lasts more than an hour, consider `AI_KILL_SWITCH=true` in `deploy/.env` (then
   `docker compose -f deploy/docker-compose.yml up -d web worker`), so nothing is half-done, and turn it off afterwards.

## ai-spend
**Alerts:** "AI spend today is $X, N% of the daily cap." or "... over twice the 7-day average."
**Means:** spending is unusually high. At 100% of `AI_DAILY_BUDGET_USD`, new AI calls are refused until midnight UTC.
1. Open the staff AI page: which purpose, model and company is spending?
2. If one company is driving it, look at its activity. The per-company daily cap still applies.
3. If it looks like abuse or a bug (a loop calling Claude), turn on `AI_KILL_SWITCH=true` as above.
4. If it's real growth, raise `AI_DAILY_BUDGET_USD` in `deploy/.env`, and check the monthly limit in the Anthropic console.

## errors
**Alert:** an email starting with "ERROR:" from `topnotch/alerts.py`.
1. The email holds the logger, the message and the traceback. Open the same error in Sentry (if it's on) to see how
   often it happens and since which release.
2. If it started with the latest release, roll back (docs/runbooks/rollback.md).

## site-down
**Alert:** the uptime monitor says `/readyz` is failing.
1. The page answers only "unavailable"; the log says which part failed:
   `logs --since 15m web | grep "Readiness check failed"`. The parts are `database`, `migrations`, `cache`, `worker`
   and `ai_models`.
2. `database` or `cache`: `docker compose -f deploy/docker-compose.yml ps`; restart the failed service.
3. `migrations`: a deploy didn't finish. Re-run the deploy, or roll back (docs/runbooks/rollback.md).
4. `worker`: see stuck-reports, step 1. `ai_models`: see ai-failures.

## backups
**Alert:** the backup or restore-drill heartbeat missed its check-in, or the drill email says FAIL.
See docs/runbooks/restore.md.
