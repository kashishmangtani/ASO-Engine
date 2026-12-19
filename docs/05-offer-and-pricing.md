# 05 · Offer & Pricing

**Status: service menu decided 2026-12-19 (owner).** Every plan is done for you: our team tracks, fixes and reports. Prices and plan contents live in `core/pricing.py` (`PLANS`, `PLAN_CONTENTS`, `SEARCH_AUDIT`); the pricing page is written from them. Costing: the "TopNotchListing costing by offer" sheet (AI, search and payment fees only; the owner's time is not counted).

## The menu
| Offer | Type | Price | What the client gets |
|---|---|---|---|
| Free AI visibility check | Free, automated | Free | Website check with a private result link |
| Website AI-readiness audit | One-off, self-serve | $6.50 / ₹599 | All 17 checks explained and a fix plan; pay at checkout |
| **AI Search Audit** | One-off, done for you | **$79.99** (USD only for now) | Up to 20 questions tested in 4 AI assistants, competitor comparison, fact-check, 17-check website audit, 90-day growth plan, and a **45-minute one-to-one session** walking the client through the plan |
| **Starter** | Monthly service | $10.99 / ₹999 a month (less half-yearly or yearly) | 10 questions tracked weekly, 1 fact-check and 1 article a month, website fixes, monthly action plan and report |
| **Pro** | Monthly service | $29.99 / ₹2,799 a month | 30 questions weekly, 2 fact-checks and 2 articles a month, plus everything in Starter |
| **Enterprise** | Monthly service (contact sales) | $79.99 / ₹7,499 a month | 100 questions weekly, 4 fact-checks and 5 articles a month, several locations, brands or products |

Growth and Authority were removed on 2026-12-19. Plan contents are starting amounts, to be revised from measured AI costs once the service engine records them (redevelopment phase 7).

Open: rupee price for the AI Search Audit; checkout for the plans and the AI Search Audit (phase 2; until then they are booked through the contact form).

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
