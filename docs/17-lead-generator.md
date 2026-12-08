# 17 · Lead Generator (built, v1)

**Where:** admin dashboard → **Lead generator** (`/app/leadgen`). Admin-only, behind login, follows all 19 security rules.
**What it does:** you add prospects; the platform researches each one's AI visibility and website, scores them, and drafts personalised outreach. **You send every message yourself.** It never logs in to, scrapes or automates LinkedIn (LinkedIn's terms forbid that, and your account is too valuable to risk).

## Segments

**Core segments (owner's choice):**
| Segment | Who to contact | Example AI question the platform tests |
|---|---|---|
| **B2B SaaS** | Head of Marketing / Growth, CMO, founder | "What is the best accounting software for agencies?" |
| **Doctors & clinics** (dentists, dermatologists, any specialty) | Doctor-owner, practice manager | "Who is the best dermatologist in Delhi?" |
| **Investment banks & M&A advisors** | MD, partner, head of business development | "Which boutique investment banks are best for tech M&A?" |
| **Travel agencies & tour operators** | Founder, owner, marketing manager | "Who organises the best safari tours?" |
| **Accountants & CA firms** | Partner, founder, managing partner | "Who is the best accountant for startups in Mumbai?" |

**Suggested extra segments (already set up in the tool):**
| Segment | Why it needs AI search help |
|---|---|
| **Law firms** | Clients ask AI "best immigration lawyer in…"; high fee per client; strict advertising rules make accurate information vital |
| **Real estate agencies** | Buyers ask AI about areas, agents and prices; one sale pays for a year of service |
| **Study-abroad & education consultants** | Huge in India; students and parents research heavily with AI; trust and accurate fees matter |
| **Wealth managers & financial advisors** | "Fee-only advisor for NRIs" style questions; high lifetime value |

**More segments worth considering later** (add them in `app/leadgen.py` → `SEGMENTS`): fertility/IVF and cosmetic clinics (high ticket; part of doctors today), veterinary clinics, boutique hotels and homestays, architects and interior designers, B2B manufacturers and exporters (especially Indian exporters selling abroad), recruitment agencies, coaching institutes, wedding planners and venues, and premium home services.

**How to prioritise segments:** high value per client × buyers who research before buying × few competitors already doing AI search × easy to reach on LinkedIn. SaaS, doctors and accountants score highest on reachability; investment banks and wealth managers on value per client.

**Target locations:** India, United States, United Kingdom, the EU countries, Canada, Australia, UAE and Singapore. Prospects in these countries score higher on fit.

## Compliance by segment (shown on each prospect page)
- **Doctors:** talk about accurate, findable information, never patient outcomes or "more patients". **In India, medical-ethics rules restrict doctors from advertising or soliciting patients**; position the service as correcting and clarifying information.
- **Accountants (e.g. ICAI in India) and lawyers:** professional bodies restrict solicitation, so keep messages informational.
- **Investment banks and financial advisors:** no performance claims; their communications are regulated (SEBI, FINRA, FCA, SEC).
- **Everyone:** no guarantees, no invented facts. Messages only use findings from the research.

## How it works
1. **Add prospects:** one at a time, or import a CSV (max 1 MB / 500 rows; `name, company` required; optional `title, website, linkedin_url, email, city, country, specialty`). Duplicates are skipped. Use your own exports (e.g. a saved Sales Navigator list, a spreadsheet), never scraped data.
2. **Research:** click **Research this prospect**, or **Research next 10 new**. The platform:
   - audits their website for AI-readiness (score /100, top fixes, blocked AI crawlers), with the SSRF guard on every fetch;
   - asks every configured AI assistant 3 questions their customers would ask (built from the segment, their specialty and city), and records whether they're named and who's named instead.
3. **Score (0–100):** fit (segment, website, matching job title, target country; up to 40) + gap (weak AI-readiness, missing from AI answers, competitors named; up to 60). **Hot** 70+, **warm** 45–69, **cool** under 45.
4. **Draft messages:** a connection note (max 300 characters), a first message leading with one real finding, a practical-tip follow-up, and a polite last note. Claude Haiku 5.5 (`CLAUDE_FAST_MODEL`) personalises them when `ANTHROPIC_API_KEY` is set; otherwise clear templates are used. Doctors are greeted as "Dr. Surname".
5. **Send yourself:** copy, send on LinkedIn or email, click **Mark as sent**. The next follow-up date is set automatically (+3, +4, +7 days). Sent messages are never overwritten.
6. **Track:** paste replies, change status, add notes, and **Convert to client** when they sign. That creates the client in the platform.

**Today's queue** lists researched prospects ready for a first message and follow-ups that are due, highest score first.

## KPIs (Pipeline by segment table)
Prospects · contacted · replied · **reply rate** · calls booked · clients, per segment. Compare segments after 2–3 weeks and put more effort into the one with the best reply-to-call rate.

## Costs and limits
- Research uses AI API calls: 3 questions × each configured assistant, plus a free website audit. Use 1–2 assistants for prospect research to keep it cheap (costs are in the cost document).
- Rate limits: 100 research runs and 60 message drafts per hour. Batch research does 10 at a time.

## Security (rule 17 review)
Admin-only routes under `/app/leadgen` (auth, CSRF, audit log, noindex) · CSV upload checked by extension, MIME type, content (no binary or zip/PDF signatures), UTF-8, 1 MB and 500-row caps (rule 16) · LinkedIn URLs, websites, emails, dates, statuses and message steps validated or whitelisted · parameterised queries · SSRF guard on research fetches · rate limits on expensive actions. Covered by `tests/test_leadgen.py`.

## Next improvements
- A public, unguessable "AI snapshot" link to share with a prospect (needs a new public route with rate limits).
- Email sending through Postmark/Resend for prospects who share an email, with unsubscribe and opt-out handling.
- A HubSpot sync for the pipeline.
- A "why competitors win" analysis in the snapshot.
