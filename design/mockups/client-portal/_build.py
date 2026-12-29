# Regenerates the client-portal mockup pages: python3 _build.py .
import sys
from pathlib import Path

OUT = Path(sys.argv[1])
NAV = [("index.html","Overview"),("visibility.html","AI visibility"),("competitors.html","Competitors"),
       ("fact-check.html","Fact-Check"),("revenue.html","AI revenue"),("reports.html","Reports")]
HEAD = """<!doctype html>
<html lang="en" data-palette="ink-gold">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Ledgerly · {{{{BRAND_NAME}}}}</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,400;6..72,500;6..72,600&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="../../tokens.css">
<link rel="stylesheet" href="../../components.css">
<link rel="stylesheet" href="portal.css">
</head>
<body>
"""
BANNER = '<div class="sample-banner">Mockup · sample data for a fictional client (Ledgerly). No real figures.</div>\n'

def shell(active, title, eyebrow, actions, body):
    nav = "\n      ".join(
        f'<a href="{href}"{" aria-current=\"page\"" if href == active else ""}>{label}</a>' for href, label in NAV)
    return HEAD.format(title=title) + BANNER + f"""<div class="app">
  <aside class="sidebar">
    <a class="brand" href="index.html"><span class="brand-mark"></span>{{{{BRAND_NAME}}}}</a>
    <div class="client"><span class="kpi-label">Client</span><b>Ledgerly</b></div>
    <nav aria-label="Portal">
      {nav}
    </nav>
    <div class="foot">
      <div class="consultant"><b>Your consultant</b>{{{{CONSULTANT_NAME}}}} · replies within 1 business day</div>
      <a href="#">Account</a><a href="login.html">Sign out</a>
    </div>
  </aside>
  <main class="main">
    <div class="page-head">
      <div><p class="eyebrow">{eyebrow}</p><h1 style="margin:0">{title}</h1></div>
      <div class="row">{actions}</div>
    </div>
{body}
  </main>
</div>
</body>
</html>
"""

def kpi(label, value, delta, up=True, note=None):
    d = f'<div class="kpi-delta {"up" if up else "down"}">{"▲" if up else "▼"} {delta}</div>' if delta else f'<div class="kpi-delta muted">{note}</div>'
    return f'<div class="kpi"><div class="kpi-label">{label}</div><div class="kpi-value num">{value}</div>{d}</div>'

def line_chart(points, labels, suffix="%", w=640, h=220):
    # points: values 0-100 (or scaled), draws area + line + dots + value labels
    left, right, top, bottom = 36, 16, 20, 30
    mx = max(points) * 1.25
    xs = [left + i * (w - left - right) / (len(points) - 1) for i in range(len(points))]
    ys = [top + (h - top - bottom) * (1 - p / mx) for p in points]
    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f} {y:.1f}" for i, (x, y) in enumerate(zip(xs, ys)))
    area = path + f" L{xs[-1]:.1f} {h-bottom} L{xs[0]:.1f} {h-bottom} Z"
    grid = "".join(f'<line x1="{left}" x2="{w-right}" y1="{top + (h-top-bottom)*k/4:.1f}" y2="{top + (h-top-bottom)*k/4:.1f}"/>' for k in range(5))
    dots = "".join(f'<circle class="dot" cx="{x:.1f}" cy="{y:.1f}" r="4"/><text class="value" x="{x:.1f}" y="{y-10:.1f}" text-anchor="middle">{p}{suffix}</text>' for x, y, p in zip(xs, ys, points))
    labs = "".join(f'<text x="{x:.1f}" y="{h-8}" text-anchor="middle">{l}</text>' for x, l in zip(xs, labels))
    return f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="Trend: {", ".join(f"{l} {p}{suffix}" for l, p in zip(labels, points))}"><g class="grid">{grid}</g><path class="area" d="{area}"/><path class="line" d="{path}"/>{dots}<g class="axis">{labs}</g></svg>'

def bar_chart(values, labels, w=640, h=220, fmt=str):
    left, right, top, bottom = 16, 16, 24, 30
    mx = max(values) * 1.15; n = len(values); slot = (w - left - right) / n; bw = slot * 0.5
    out = []
    for i, (v, l) in enumerate(zip(values, labels)):
        x = left + i * slot + (slot - bw) / 2; bh = (h - top - bottom) * v / mx; y = h - bottom - bh
        cls = "col now" if i == n - 1 else "col"
        out.append(f'<rect class="{cls}" x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3"/><text class="value" x="{x+bw/2:.1f}" y="{y-6:.1f}" text-anchor="middle">{fmt(v)}</text><text class="label" x="{x+bw/2:.1f}" y="{h-8}" text-anchor="middle">{l}</text>')
    return f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="{", ".join(f"{l}: {fmt(v)}" for l, v in zip(labels, values))}">{"".join(out)}</svg>'

MONTHS = ["Jun", "Jul", "Aug", "Sep", "Oct", "Nov"]
PDF = '<a class="btn btn--ghost btn--sm" href="reports.html">Download PDF</a>'
ASK = '<a class="btn btn--sm" href="#">Ask your consultant</a>'
pages = {}

# ---------------- Overview
pages["index.html"] = shell("index.html", "Overview", "November 2026 · updated 28 Nov", PDF + ASK, f"""
    <p class="lead">AI assistants recommended Ledgerly in <b>46%</b> of buyer questions this month, up 9 points. Two wrong facts were fixed, and AI sent you 21 enquiries.</p>
    <div class="kpis">
      {kpi("AI visibility", "46%", "9 pts")}
      {kpi("Share of voice", "22%", "4 pts")}
      {kpi("AI accuracy", "91%", "13 pts")}
      {kpi("Leads from AI", "21", "6 vs October")}
    </div>
    <div class="two">
      <section class="card">
        <h3>AI visibility, last 6 months</h3>
        <p class="takeaway">Steady growth since the FAQ and comparison pages went live in August.</p>
        {line_chart([18, 21, 27, 31, 37, 46], MONTHS)}
      </section>
      <section class="card">
        <h3>What changed this month</h3>
        <p class="takeaway">From weekly checks across 4 AI assistants.</p>
        <ul class="feed">
          <li><span class="badge badge--good">New</span><div>Perplexity now ranks you <b>#1</b> for "best accounting software for a small agency".<span class="when">24 Nov</span></div></li>
          <li><span class="badge badge--good">Fixed</span><div>ChatGPT now states your current price ($19/month), not the old $29.<span class="when">18 Nov</span></div></li>
          <li><span class="badge badge--warn">Watch</span><div>Gemini started recommending Tallyhq for multi-currency invoicing.<span class="when">12 Nov</span></div></li>
          <li><span class="badge badge--bad">Open</span><div>Claude still says you don't integrate with Shopify.<span class="when">since 3 Nov</span></div></li>
        </ul>
      </section>
    </div>
    <section class="card">
      <h3>What we're working on</h3>
      <p class="takeaway">Your plan for November and December.</p>
      <ul class="work">
        <li><span>Published "Ledgerly vs Booksmith" comparison page</span><span class="badge badge--good">Done</span></li>
        <li><span>Corrected pricing on 3 review sites that AI cites</span><span class="badge badge--good">Done</span></li>
        <li><span>Shopify integration page + help article, so AI learns the integration exists</span><span class="badge badge--warn">In progress</span></li>
        <li><span>Multi-currency invoicing guide to win back Gemini</span><span class="badge">Next</span></li>
      </ul>
    </section>""")

# ---------------- Visibility
Q = [("Best accounting software for a small agency", ["#2c", "#4", "#1c", "–"]),
     ("Alternatives to Booksmith", ["#3", "–", "#2c", "#4"]),
     ("Easiest bookkeeping tool for freelancers", ["#1c", "#3", "#2", "#2"]),
     ("Accounting software with multi-currency invoicing", ["–", "–", "#3", "–"]),
     ("Which accounting app integrates with Stripe and Shopify?", ["#4", "#2", "–", "–"]),
     ("Is Ledgerly good?", ["#1", "#1", "#1c", "#1"]),
     ("Cheapest accounting software for startups", ["–", "–", "–", "–"]),
     ("Ledgerly vs Clearledger", ["#1c", "#2", "#1", "#1"])]
def cell(v):
    if v == "–": return '<span class="rank none">–</span>'
    cited = v.endswith("c"); r = v.rstrip("c")
    return f'<span class="rank{" top" if r == "#1" else ""}">{r}</span>' + ('<span class="cite" title="Your website was cited as a source">↗</span>' if cited else "")
rows = "\n".join(f'<tr><td>{q}</td>' + "".join(f'<td class="cell">{cell(v)}</td>' for v in vals) + '</tr>' for q, vals in Q)
def engine_bar(name, v): return f'<div class="sov"><span>{name}</span><div class="bar"><span style="width:{v}%"></span></div><span class="num">{v}%</span></div>'
pages["visibility.html"] = shell("visibility.html", "AI visibility", "November 2026 · 40 buyer questions × 4 assistants", PDF, f"""
    <p class="lead">You appear in <b>46%</b> of answers. You're strongest on ChatGPT and Perplexity, and weakest on "cheapest" and multi-currency questions.</p>
    <div class="two">
      <section class="card">
        <h3>By AI assistant</h3>
        <p class="takeaway">Share of answers that mention Ledgerly.</p>
        {engine_bar("ChatGPT", 58)}{engine_bar("Perplexity", 52)}{engine_bar("Gemini", 38)}{engine_bar("Claude", 35)}
      </section>
      <section class="card">
        <h3>Sources AI cites most</h3>
        <p class="takeaway">Where assistants get their information about your category.</p>
        <table class="table"><thead><tr><th>Source</th><th class="num">Citations</th><th>You listed?</th></tr></thead><tbody>
          <tr><td>G2 · accounting category</td><td class="num">31</td><td><span class="badge badge--good">Yes</span></td></tr>
          <tr><td>ledgerly.com</td><td class="num">24</td><td><span class="badge badge--good">Yes</span></td></tr>
          <tr><td>Reddit · r/smallbusiness threads</td><td class="num">18</td><td><span class="badge badge--warn">Partly</span></td></tr>
          <tr><td>"Best accounting apps 2026" (review roundup)</td><td class="num">12</td><td><span class="badge badge--bad">No</span></td></tr>
        </tbody></table>
      </section>
    </div>
    <section class="card">
      <h3>Question by question</h3>
      <p class="takeaway">Your position in each AI answer. Sample of 8 of your 40 tracked questions.</p>
      <div class="filters" role="group" aria-label="Filter"><span class="chip" aria-pressed="true">All</span><span class="chip" aria-pressed="false">You're mentioned</span><span class="chip" aria-pressed="false">You're missing</span></div>
      <div class="table-wrap"><table class="table matrix"><thead><tr><th>Buyer question</th><th class="num">ChatGPT</th><th class="num">Gemini</th><th class="num">Perplexity</th><th class="num">Claude</th></tr></thead><tbody>
{rows}
      </tbody></table></div>
      <p class="legend">#1 = first business named · – = not mentioned · ↗ = your website cited as a source</p>
    </section>""")

# ---------------- Competitors
def sov(name, v, you=False):
    return f'<div class="sov{" you" if you else ""}"><span>{name}</span><div class="bar"><span class="{"" if you else "quiet"}" style="width:{v*2}%"></span></div><span class="num">{v}%</span></div>'
pages["competitors.html"] = shell("competitors.html", "Competitors", "November 2026 · share of voice and why AI picks them", PDF, f"""
    <p class="lead">Booksmith is still named most often, but you closed the gap from 15 to <b>9 points</b> this month.</p>
    <div class="two">
      <section class="card">
        <h3>Share of voice</h3>
        <p class="takeaway">Of all mentions of you and your competitors in AI answers.</p>
        {sov("Booksmith", 31)}{sov("Clearledger", 27)}{sov("Ledgerly", 22, True)}{sov("Tallyhq", 20)}
      </section>
      <section class="card">
        <h3>Head to head</h3>
        <p class="takeaway">Questions where both of you could be named.</p>
        <table class="table"><thead><tr><th>Competitor</th><th class="num">You win</th><th class="num">They win</th></tr></thead><tbody>
          <tr><td>Booksmith</td><td class="num">14</td><td class="num">19</td></tr>
          <tr><td>Clearledger</td><td class="num">17</td><td class="num">15</td></tr>
          <tr><td>Tallyhq</td><td class="num">21</td><td class="num">9</td></tr>
        </tbody></table>
      </section>
    </div>
    <section class="card">
      <h3>Why AI recommends them</h3>
      <p class="takeaway">The reasons AI assistants give, and what we're doing to win each one.</p>
      <div class="grid">
        <div class="reason"><span class="badge">Booksmith · ChatGPT, Gemini</span><q>Best for agencies that bill by project, with built-in time tracking.</q><p class="response"><b>Our response:</b> publish a project-billing guide and add time-tracking to your comparison page.</p></div>
        <div class="reason"><span class="badge">Clearledger · Perplexity</span><q>Highly rated on G2 for customer support.</q><p class="response"><b>Our response:</b> run a review campaign with your 20 happiest customers.</p></div>
        <div class="reason"><span class="badge">Tallyhq · Gemini</span><q>Handles invoices in over 30 currencies.</q><p class="response"><b>Our response:</b> you support 40. A multi-currency page with the full list goes live in December.</p></div>
      </div>
    </section>""")

# ---------------- Fact-Check
def claim_row(q, engine, said, truth, status, cls):
    return f'<div class="claim-row"><div><p class="q">{q} <span class="badge">{engine}</span></p><div class="claim"><div class="said">✗ {said}</div><div class="truth">✓ {truth}</div></div></div><span class="badge {cls}">{status}</span></div>'
pages["fact-check.html"] = shell("fact-check.html", "Fact-Check", "November 2026 · 12 brand questions × 4 assistants", PDF, f"""
    <div class="two">
      <section class="card">
        <span class="kpi-label">AI Accuracy Score</span>
        <div class="score-big num">91<small>%</small></div>
        <p class="kpi-delta up">▲ 13 pts vs October</p>
        <p class="takeaway" style="margin:var(--space-4) 0 0">Of the answers that stated facts about Ledgerly, 91% were correct. AI didn't know the answer in 4 of 48 cases.</p>
      </section>
      <section class="card">
        <h3>Where wrong facts come from</h3>
        <p class="takeaway">Sources AI cited alongside wrong answers.</p>
        <table class="table"><thead><tr><th>Source</th><th>Problem</th><th>Status</th></tr></thead><tbody>
          <tr><td>Capterra listing</td><td>Old price ($29)</td><td><span class="badge badge--good">Fixed</span></td></tr>
          <tr><td>2023 blog review</td><td>"No Shopify integration"</td><td><span class="badge badge--warn">Contacted author</span></td></tr>
          <tr><td>Crunchbase profile</td><td>Old head office address</td><td><span class="badge badge--warn">Update submitted</span></td></tr>
        </tbody></table>
      </section>
    </div>
    <section class="card">
      <h3>What AI gets wrong</h3>
      <p class="takeaway">Each wrong claim next to your approved fact.</p>
      {claim_row("Does Ledgerly integrate with Shopify?", "Claude", '"Ledgerly does not integrate with Shopify."', "Yes, a native Shopify integration since March 2026.", "In progress", "badge--warn")}
      {claim_row("Where is Ledgerly based?", "Gemini", '"Based in Austin, Texas."', "Head office in Denver, Colorado.", "In progress", "badge--warn")}
      {claim_row("How much does Ledgerly cost?", "ChatGPT", '"Plans start at $29/month."', "Plans start at $19/month.", "Fixed", "badge--good")}
      {claim_row("Does Ledgerly offer a free trial?", "Perplexity", '"No free trial is available."', "Yes, a 30-day free trial, no card needed.", "Fixed", "badge--good")}
    </section>""")

# ---------------- Revenue
pages["revenue.html"] = shell("revenue.html", "AI revenue", "November 2026 · from your website tracking + your entries", PDF, f"""
    <p class="lead">AI assistants sent <b>1,240 visits</b> and 21 enquiries this month, 18% of all your enquiries. Three became customers.</p>
    <div class="kpis">
      {kpi("Visits from AI", "1,240", "25%")}
      {kpi("Leads from AI", "21", "6")}
      {kpi("Share of all leads", "18%", "4 pts")}
      {kpi("Revenue from AI", "$14,600", None, note="annual contract value, entered by you")}
    </div>
    <div class="two">
      <section class="card">
        <h3>Leads from AI, by month</h3>
        <p class="takeaway">Enquiries from visitors who arrived from an AI assistant.</p>
        {bar_chart([4, 6, 9, 11, 15, 21], MONTHS)}
      </section>
      <section class="card">
        <h3>By AI assistant</h3>
        <p class="takeaway">ChatGPT sends the most visits; Perplexity visitors convert best.</p>
        <table class="table"><thead><tr><th>Assistant</th><th class="num">Visits</th><th class="num">Leads</th><th class="num">Rate</th></tr></thead><tbody>
          <tr><td>ChatGPT</td><td class="num">610</td><td class="num">9</td><td class="num">1.5%</td></tr>
          <tr><td>Perplexity</td><td class="num">280</td><td class="num">7</td><td class="num">2.5%</td></tr>
          <tr><td>Gemini</td><td class="num">190</td><td class="num">3</td><td class="num">1.6%</td></tr>
          <tr><td>Copilot</td><td class="num">96</td><td class="num">1</td><td class="num">1.0%</td></tr>
          <tr><td>Claude</td><td class="num">64</td><td class="num">1</td><td class="num">1.6%</td></tr>
        </tbody></table>
      </section>
    </div>
    <section class="card">
      <h3>Pages AI sends people to</h3>
      <p class="takeaway">Your comparison and pricing pages do the most work.</p>
      <table class="table"><thead><tr><th>Page</th><th class="num">AI visits</th><th class="num">Leads</th></tr></thead><tbody>
        <tr><td>/compare/ledgerly-vs-booksmith</td><td class="num">320</td><td class="num">7</td></tr>
        <tr><td>/pricing</td><td class="num">290</td><td class="num">6</td></tr>
        <tr><td>/</td><td class="num">270</td><td class="num">4</td></tr>
        <tr><td>/features/multi-currency</td><td class="num">140</td><td class="num">2</td></tr>
      </tbody></table>
    </section>""")

# ---------------- Reports
def rep(m, line, latest=False):
    return f'<div class="report-row"><div><h4>{m}{" <span class=\"badge badge--accent\">Latest</span>" if latest else ""}</h4><p>{line}</p></div><div class="row"><a class="btn btn--ghost btn--sm" href="#">View</a><a class="btn btn--sm" href="#">Download PDF</a></div></div>'
pages["reports.html"] = shell("reports.html", "Reports", "Monthly reports, emailed on the 1st", ASK, f"""
    <div class="two">
      <section class="card">
        <h3>Monthly reports</h3>
        <p class="takeaway">Each report covers visibility, accuracy, competitors, AI revenue and next steps.</p>
        {rep("November 2026", "Visibility 46% (▲9) · accuracy 91% · 21 AI leads", True)}
        {rep("October 2026", "Visibility 37% (▲6) · accuracy 78% · 15 AI leads")}
        {rep("September 2026", "Visibility 31% (▲4) · accuracy 74% · 11 AI leads")}
        {rep("August 2026 · baseline audit", "Starting point and 90-day plan")}
      </section>
      <section class="card">
        <h3>Alerts</h3>
        <p class="takeaway">Choose how we tell you about important changes.</p>
        <ul class="work">
          <li><span>A new wrong fact about you</span><span class="badge badge--accent">Email + Slack</span></li>
          <li><span>You drop out of an AI answer</span><span class="badge badge--accent">Email</span></li>
          <li><span>A new competitor appears</span><span class="badge badge--accent">Email</span></li>
          <li><span>Monthly report ready</span><span class="badge badge--accent">Email</span></li>
        </ul>
        <div class="callout" style="margin-top:var(--space-5)">Questions about a report? <a href="#">Book 20 minutes</a> with your consultant.</div>
      </section>
    </div>""")

# ---------------- Login
pages["login.html"] = HEAD.format(title="Sign in") + BANNER + """<main class="login">
  <div class="card">
    <a class="brand" href="#"><span class="brand-mark"></span>{{BRAND_NAME}}</a>
    <h1>Sign in to your portal</h1>
    <p class="muted">See what AI assistants say about your business, updated every week.</p>
    <form action="index.html" style="margin-top:var(--space-6)">
      <label class="field"><span class="label">Work email</span><input class="input" type="email" placeholder="you@company.com" autocomplete="email" required></label>
      <button class="btn btn--accent" style="width:100%">Email me a sign-in link</button>
      <p class="help" style="margin-top:var(--space-3)">No password needed. The link works once and expires in 15 minutes.</p>
    </form>
  </div>
</main>
</body>
</html>
"""
for name, html in pages.items():
    (OUT / name).write_text(html)
print("wrote", len(pages), "pages")
