# 10 · Decisions Log & Open Questions

## Decisions made
| Date | Decision | Reason | Doc |
|---|---|---|---|
| 2026-11-22 | Business model = free check → one-time audit → monthly retainer | Audit is an easy first purchase; AI answers change, so ongoing tracking is needed | 01, 05 |
| 2026-11-22 | Tech stack = Python/FastAPI, Jinja2 server-rendered, SQLite, Docker | Single deployable, low cost, fast to iterate | 03 |
| 2026-11-22 | Track ChatGPT, Claude, Gemini, Perplexity | The main AI assistants buyers use | 03 |
| 2026-11-22 | LinkedIn engine is human-in-the-loop (no scraping or automation bots) | LinkedIn's terms; protect the account | 07 |
| 2026-11-22 | Knowledge base lives in `/docs` in the GitHub repo | One place, version-controlled | README |
| 2026-11-27 | Architecture scope: document today + target, with a phased roadmap | Owner's choice | 12, 13 |
| 2026-11-27 | Auth: admin (password + 2FA) + read-only client portal (magic links) | Owner's choice | 12 §6 |
| 2026-11-27 | Integrations planned: payments, email, Google data, HubSpot/LinkedIn, Slack/WhatsApp | Owner's choice | 12 §7 |
| 2026-11-27 | Design style: premium & minimal; brand name stays a placeholder until decided | Owner's choice | 14 |
| 2026-11-27 | Team: solo (with Claude); keep the stack simple | Owner's choice | 13 |

## Open questions (owner to decide)
| # | Question | Options / notes | Status |
|---|---|---|---|
| 1 | Platform / brand name | Shortlist in doc 02; recommended: **Citeable** (backup: AnswerRank) | Open |
| 2 | Prices for Audit, Growth, Authority | **Decided 2026-12-19:** done-for-you Starter, Pro, Enterprise; AI Search Audit $79.99 with a 45-minute session; Growth and Authority removed (doc 05) | Decided |
| 3 | Currency and whether prices are public | `CURRENCY` in `.env`; public, "from", or call-only | Open |
| 4 | First 1–2 ICPs | Recommended: A (local services) + B (SaaS) | Open |
| 5 | Target geography | Affects prompts ("in [city]"), pricing and compliance | Open |
| 6 | GitHub repository | Owner will provide | Open |
| 7 | Hosting provider and domain | doc 03 options | Open |
| 8 | Booking tool | **Cal.com** (owner's choice, 2026-12-09): `CAL_BOOKING_URL` + signed webhook `CAL_WEBHOOK_SECRET` | Decided |
| 9 | Minimum contract term | 3 or 6 months | Open |
| 10 | Confirm USP | Recommended: "Cited, Correct & Converting": AI Fact-Check + real-customer journeys + AI Revenue Report (doc 11) | Open |
| 11 | Brand palette | 4 options in doc 14; recommended **Ink & Gold** (provisional default) | Open |
| 12 | Hosting | Recommended: Render, Frankfurt (EU) region; web + worker + cron + managed Postgres (doc 12 §9) | Open |
| 13 | Payment provider | Recommended: Razorpay with international payments; Stripe if your account is approved (doc 12 §7) | Open |
| 14 | Migrate existing app pages to the design system | Landing → free-check result → report → admin (doc 14 §9) | Open |
| 15 | Platform name | **Decided: TopNotchListing** (kept secret until the Day 15 LinkedIn reveal; check domain and trademark first) | Decided |
| 16 | Lead-generator target audience | **Decided:** SaaS, doctors (all specialties), investment banks, travel agencies, accountants; locations include India, US, UK, EU (doc 17) | Decided |
| 17 | Client portal design | Mockups in `design/mockups/client-portal/` | Review |

## Change log
| Date | Change |
|---|---|
| 2026-12-28 | Load test: `scripts/load_test.py` (staging only, GET-only, capped; existing HTTP library) and `docs/load-test.md`. Launch target: 30 visitors at once, 95% of pages under 1 s |
| 2026-12-28 | Pen-test pack: `seed_pentest` (staging only; two companies with owner and member, staff with 2FA; passwords only to a redirected file) and `docs/pentest-pack.md` (preparation, scope, Razorpay test mode, clean-up) |
| 2026-12-28 | Privacy data map (`docs/privacy-data-map.md`, test-checked): retention, deletion exceptions, processors and the data download. Account closures now leave a log line so they can be re-run after a backup restore |
| 2026-12-28 | Email provider recommendation: Resend free plan (no footer; upgrade to Pro at about 80 emails a day). SPF, DKIM and DMARC steps and `scripts/check_email_dns.py` (DNS-over-HTTPS, no new package) in `docs/email-security.md` |
| 2026-12-28 | Access inventory (`docs/access-inventory.md`, test-enforced) and written role privileges: company billing records in the data download are for owners only; superusers get nothing extra on the website (no Django admin) |
| 2026-12-28 | Free 20-minute discovery call before the paid service: `/call/`, booked on Cal.com (free plan), signed webhook, staff calls page with website scan, outcome and follow-up (`docs/discovery-call.md`) |
| 2026-12-26 | Retired the legacy FastAPI app (`app/`): it never ran in production. Scanner and Claude helpers moved to `core/`, static files to `static/`; the Cal.com webhook, the OpenAI / Perplexity / Gemini engines and the shared admin login went with it. The platform is Django only |
| 2026-12-21 | Starter price raised to $14.99 / ₹1,499 a month ($13.99 / ₹1,399 half-yearly, $12.99 / ₹1,299 yearly) after revising the costing sheet (doc 05) |
| 2026-12-20 | Starter price raised to $12.50 / ₹1,149 a month ($10.99 / ₹999 half-yearly, $9.99 / ₹899 yearly) after costing the SEO / GEO / AEO work (doc 05) |
| 2026-12-19 | Redevelopment phase 2: online checkout for Starter, Pro (Razorpay subscriptions) and the AI Search Audit; setup form; billing page (doc 05) |
| 2026-12-19 | Redevelopment phase 1: pricing page rebuilt as a done-for-you service menu (doc 05) |
| 2026-12-08 | Built the lead generator (doc 17); name and audience decided |
| 2026-11-22 | Created platform MVP, public landing page with free check, leads inbox, and this knowledge base |
