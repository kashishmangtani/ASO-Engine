# 05 · Offer & Pricing

**Status: service menu decided 2026-12-19 (owner).** Every plan is done for you: our team tracks, fixes and reports. Prices and plan contents live in `core/pricing.py` (`PLANS`, `PLAN_CONTENTS`, `SEARCH_AUDIT`); the pricing page is written from them. Costing: the "TopNotchListing costing by offer" sheet (AI, search and payment fees only; the owner's time is not counted).

## The menu
| Offer | Type | Price | What the client gets |
|---|---|---|---|
| Free AI visibility check | Free, automated | Free | Website check with a private result link |
| Website AI-readiness audit | One-off, self-serve | $6.50 / ₹599 | All 17 checks explained and a fix plan; pay at checkout |
| **AI Search Audit** | One-off, done for you | **$79.99 / ₹6,999** | Up to 20 questions tested in 4 AI assistants, competitor comparison, fact-check, 17-check website audit, 90-day growth plan, and a **45-minute one-to-one session** walking the client through the plan |
| **Starter** | Monthly service | $14.99 / ₹1,499 a month; $13.99 / ₹1,399 half-yearly; $12.99 / ₹1,299 yearly (a month) | 10 questions tracked weekly, 1 fact-check and 1 article a month, website fixes, monthly action plan and report |
| **Pro** | Monthly service | $29.99 / ₹2,799 a month | 30 questions weekly, 2 fact-checks and 2 articles a month, plus everything in Starter |
| **Enterprise** | Monthly service (contact sales) | $79.99 / ₹7,499 a month | 100 questions weekly, 4 fact-checks and 5 articles a month, several locations, brands or products |

Growth and Authority were removed on 2026-12-19. Plan contents are starting amounts, to be revised from measured AI costs once the service engine records them (redevelopment phase 7).

## Checkout (phase 2, 2026-12-19)
- **Starter and Pro:** "Get started" → sign up or sign in (creates the organisation) → confirm plan, period and currency → Razorpay's hosted subscription page. The amount per billing cycle is the monthly price × months (1, 6 or 12), plus GST on INR when `GST_ENABLED` is on, all set on the server.
- **Enterprise:** still "Contact sales"; agreed and invoiced by hand.
- **AI Search Audit:** sign in → one-off Razorpay payment ($79.99 / ₹6,999 + GST) → setup form → we email to book the 45-minute session (Cal.com later).
- After paying, the customer fills in a setup form: business name and other names, website, industry, competitors, locations. The team gets an email when it's done.
- **Renewal and failed payments:** Razorpay renews automatically. If a renewal fails the subscription is *pending* and the service keeps running while Razorpay retries (the grace period); once retries run out it is *halted* and the service pauses until paid.
- **Cancellation:** any time from Billing, with no minimum term; the plan runs to the end of the paid period, then stops. No mid-period plan changes yet.
- Razorpay plans are created with `python manage.py sync_razorpay_plans` (12 plans: Starter and Pro × 3 periods × USD/INR). After a price change, or switching GST on, run it again: new customers get the new plan, existing ones keep theirs.

## Pricing decision framework
Work through these before setting numbers.

1. **Cost floor:** your hours × your hourly target + API costs + tools.
   - Hours per month per client: tracking review `[ ]` h + implementation `[ ]` h + content `[ ]` h + report and call `[ ]` h
   - API cost per client per month: (prompts × engines × runs per month) × cost per answer. Measure this from real usage.
2. **Value ceiling:** what one new customer is worth to the client. If a retainer only needs `[1–2]` extra customers a month to pay for itself, the price is easy to justify.
3. **Market check:** look at what local SEO and content agencies charge in your target market and position relative to that (similar or premium, since this is a newer specialism).
4. **Margin target:** aim for a healthy margin on recurring plans (decide your target `[ ]%`).
5. **Currency and market:** decide which currency to show (`CURRENCY` in `.env`), and whether to show prices publicly or "from" prices.

## Pricing worksheet
| Item | Audit | Growth | Authority |
|---|---|---|---|
| Hours per delivery / month | | | |
| Your hourly rate target | | | |
| Labour cost | | | |
| API + tools cost | | | |
| **Cost floor** | | | |
| Market reference price | | | |
| **Chosen price** | TBD | TBD | TBD |
| Margin % | | | |

## Policies to decide
- [ ] Show prices publicly, or "from [price]", or "book a call"?
- [ ] Minimum contract term for retainers
- [ ] Payment terms (upfront monthly; card or invoice)
- [ ] Audit fee credited towards a retainer: yes or no?
- [ ] Discount for annual prepay or for multiple locations
- [ ] Refund / cancellation policy
- [ ] Founding-client discount for the first `[3]` clients in exchange for a case study and testimonial
