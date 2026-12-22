# 21. Cloudflare: firewall, rate limits and private staging (owner set-up)

Cloudflare sits in front of the server (docs/18-deployment.md). These settings stop most attacks before they reach
it. All of them are on the **free plan**. Plan limits change, so if the dashboard offers fewer rules than listed
here, keep them in the order given (most important first). About 30 minutes, once.

The site already protects itself (CAPTCHA, rate limits in Redis, sign-in lockout, row-level security). Cloudflare is
the outer layer: it absorbs floods and blocks obvious junk so the server never spends effort on it.

## 1. SSL/TLS (dashboard → SSL/TLS)
- **Encryption mode: Full (strict).** Never "Flexible".
- **Edge Certificates:** Always Use HTTPS **on**, Minimum TLS Version **1.2**, TLS 1.3 **on**,
  Automatic HTTPS Rewrites **on**. Leave Cloudflare's own HSTS **off**: the site already sends HSTS.
- **DNS → Settings:** enable **DNSSEC** and add the DS record at your registrar.

## 2. Only Cloudflare may reach the server (Oracle Cloud)
The server should accept web traffic **only from Cloudflare**, so nobody can bypass the firewall by using its IP.
In Oracle Cloud → Networking → your VCN → Security List, replace the `0.0.0.0/0` rules for ports 80 and 443 with one
rule per Cloudflare range from https://www.cloudflare.com/ips/ (IPv4 and IPv6). Keep port 22 open only to your own IP.
Re-check the list once a year (the same list is in `deploy/Caddyfile`).

## 3. Managed rules (Security → WAF → Managed rules)
Turn on the **Cloudflare Free Managed Ruleset** (it blocks well-known exploits such as Log4Shell). Nothing to tune.

## 4. Custom rules (Security → WAF → Custom rules)
Create them in this order. Use the expression editor ("Edit expression") and paste each expression.

1. **Skip for payment webhooks.** Razorpay must always reach `/webhooks/razorpay` (its signature is checked by the
   site). Action: *Skip* → all remaining custom rules, and Super Bot Fight Mode if offered.
   ```
   (http.request.uri.path eq "/webhooks/razorpay" and http.request.method eq "POST")
   ```
2. **Block admin and junk paths.** Nobody legitimate asks for these. Action: *Block*.
   ```
   (http.request.uri.path contains "/wp-" or http.request.uri.path contains ".php" or http.request.uri.path contains "/.env" or http.request.uri.path contains "/.git" or starts_with(http.request.uri.path, "/cgi-bin"))
   ```
3. **Block unusual methods.** The site uses only GET, HEAD and POST. Action: *Block*.
   ```
   (not http.request.method in {"GET" "HEAD" "POST"})
   ```
4. **Challenge risky traffic to sign-in and payment forms.** Action: *Managed Challenge*.
   ```
   (cf.threat_score gt 10 and (starts_with(http.request.uri.path, "/account/") or starts_with(http.request.uri.path, "/audit/") or http.request.uri.path eq "/check"))
   ```
   If `cf.threat_score` isn't available on your plan, skip this rule: the site's own CAPTCHA covers these forms.

## 5. Rate limiting (Security → WAF → Rate limiting rules)
One rule, for the expensive and sign-in POSTs. It is a flood brake in front of the site's own per-user limits.
- **If incoming requests match:**
  ```
  (http.request.method eq "POST" and (starts_with(http.request.uri.path, "/account/") or http.request.uri.path eq "/check" or starts_with(http.request.uri.path, "/audit/") or http.request.uri.path eq "/contact"))
  ```
- **Counting by:** IP. **Rate:** 20 requests per 10 seconds. **Action:** Block for 10 seconds (the longest the
  free plan allows).

## 6. Bots (Security → Bots)
Leave **Bot Fight Mode off**: on the free plan it can't be skipped for webhooks and would block Razorpay's payment
notifications. The managed ruleset, the custom rules above and the site's CAPTCHA cover bots instead.

## 7. Private staging (Zero Trust → Access, free for up to 50 people)
1. Zero Trust → Settings → choose a team name; Authentication → add **One-time PIN** (codes by email).
2. Access → Applications → Add → *Self-hosted*: domain `staging.topnotchlisting.com`, session 24 hours.
3. Policy: *Allow*, include **Emails** → your own address (and your designer's, if needed).

Staging then asks for an email code (Cloudflare) **and** the Caddy password, and sends `noindex`.

## 8. Check it worked
- `https://topnotchlisting.com/wp-login.php` → Cloudflare block page.
- `curl -X PUT https://topnotchlisting.com/` → blocked.
- `curl -s https://topnotchlisting.com/healthz` → `ok`.
- A real test payment still completes and the order turns paid (the webhook got through).
- `https://staging.topnotchlisting.com` asks for the Cloudflare email code first.
- From a machine outside Cloudflare, `curl -k https://<server IP>/` times out (step 2).

Review Security → Events once a week for the first month: if a real visitor was blocked, loosen the rule that did it.
