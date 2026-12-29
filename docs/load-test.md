# Load test (staging only)

`scripts/load_test.py` checks how fast the public pages answer under steady traffic. It only reads pages (GET):
no forms, sign-ups, AI reports or payments, so it costs nothing and creates no data. It refuses any host without a
`staging`, `dev`, `test` or `qa` label (or localhost) and caps runs at 50 visitors for 10 minutes, so it can't be
pointed at production.

## Running it (Needs human, about 15 minutes)

1. Cloudflare protects staging and will rate-limit or challenge a burst from one address. For the run, add a
   temporary WAF **skip** rule on the staging hostname for your own IP address only (Security → WAF → Custom rules →
   Skip: all rate limiting and managed rules). Remove it afterwards.
2. From your computer:

   ```
   python scripts/load_test.py https://<staging-host> --users 10 --seconds 60
   python scripts/load_test.py https://<staging-host> --users 30 --seconds 180
   ```

3. Read the result: requests per second, the median, 95th and 99th percentile response times, and failures per page.
   It fails if more than 1% of requests fail or 95% aren't answered within 1 second (`--p95-limit` changes that).

## What good looks like at launch

The launch target is modest: about 30 visitors at once with 95% of pages under 1 second and no failures. Staging runs
on the same Oracle Always Free server size as production, so the numbers carry over. If it fails:

- **Many 429s:** our own rate limits (by design for forms; pages shouldn't hit them). Check which page.
- **Slow `/readyz`:** the database or Redis is struggling; check `docker stats` on the server during the run.
- **Slow everywhere:** raise the web container's worker count or CPU limit in `deploy/docker-compose.yml`.

The free check, paid audit and AI report are deliberately left out: they fetch other websites and call Claude, and
their limits are the rate limits and AI spending caps, tested in the Django suite.
