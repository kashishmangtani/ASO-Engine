# Client portal: UI mockups

Static, clickable mockups of the read-only portal your clients log into. Built only from `design/tokens.css` + `design/components.css` (doc 14), following `.claude/skills/brand-design/references/dashboard-and-portal.md`.

**Open:** `login.html` or `index.html` in a browser. Every page links to the others through the sidebar. Sample data for a fictional client ("Ledgerly", a SaaS accounting tool); no real figures.

| Page | Shows |
|---|---|
| `login.html` | Magic-link sign-in (no password) |
| `index.html` | Overview: one-sentence summary, 4 KPIs, 6-month visibility trend, what changed this month, the work plan |
| `visibility.html` | Visibility by assistant, sources AI cites most, question × assistant rank matrix |
| `competitors.html` | Share of voice, head-to-head wins, **why AI recommends each competitor** and our response |
| `fact-check.html` | AI Accuracy Score, where wrong facts come from, each wrong claim next to the truth |
| `revenue.html` | Visits, leads and revenue from AI; leads by month; by assistant; top landing pages |
| `reports.html` | Monthly report archive (view / download PDF), alert preferences |

**Change it:** edit `_build.py` (content) or `portal.css` (styles), then run `python3 _build.py .` in this folder. To preview another palette, change `data-palette` on `<html>` in `_build.py` (e.g. `forest-cream`).
