"""
Prices shown on the public site, and the one amount the server ever charges (the one-off audit).

All amounts are integers in the currency's smallest unit (cents / paise), exactly as confirmed by the
founder: no floats, no rounding. Savings percentages and "billed" totals are calculated from these
numbers, never typed in, and savings are rounded DOWN so they never overstate.

Every plan is a done-for-you service: our team tracks, fixes and reports for the client. What each plan
includes is set once in PLAN_CONTENTS; the pricing page is written from it, and the service engine will
enforce the same numbers as limits.
"""
from django.conf import settings

USD, INR = "USD", "INR"
CURRENCIES = (USD, INR)                      # whitelist (rule 3)
SYMBOLS = {USD: "$", INR: "₹"}
COUNTRY_CURRENCY = {"IN": INR}               # Cloudflare CF-IPCountry -> display currency

MONTHLY, HALF_YEARLY, YEARLY = "monthly", "half_yearly", "yearly"
PERIODS = (
    {"key": MONTHLY, "label": "Monthly", "months": 1},
    {"key": HALF_YEARLY, "label": "Half-yearly", "months": 6},
    {"key": YEARLY, "label": "Yearly", "months": 12},
)
PERIOD_MONTHS = {p["key"]: p["months"] for p in PERIODS}

# What we deliver on each plan (owner-approved amounts; to be revised from measured AI costs). The service
# engine enforces these numbers as limits. Listings are set up in the first month.
PLAN_CONTENTS = {
    "starter": {"keywords_per_week": 25, "questions_per_week": 10, "pages_per_month": 3,
                "articles_per_month": 1, "factchecks_per_month": 1, "listings": 10},
    "pro": {"keywords_per_week": 75, "questions_per_week": 30, "pages_per_month": 8,
            "articles_per_month": 2, "factchecks_per_month": 2, "listings": 20},
    "enterprise": {"keywords_per_week": 250, "questions_per_week": 100, "pages_per_month": 20,
                   "articles_per_month": 5, "factchecks_per_month": 4, "listings": 40},
}

# Per-month price for each billing period.
PLANS = (
    {
        "key": "starter", "name": "Starter", "featured": False, "contact_sales": False,
        "tagline": "For one business getting started.",
        "prices": {
            USD: {MONTHLY: 1499, HALF_YEARLY: 1399, YEARLY: 1299},
            INR: {MONTHLY: 149900, HALF_YEARLY: 139900, YEARLY: 129900},
        },
    },
    {
        "key": "pro", "name": "Pro", "featured": True, "contact_sales": False,
        "tagline": "For businesses with strong competition.",
        "prices": {
            USD: {MONTHLY: 2999, HALF_YEARLY: 2699, YEARLY: 2399},
            INR: {MONTHLY: 279900, HALF_YEARLY: 249900, YEARLY: 224900},
        },
    },
    {
        "key": "enterprise", "name": "Enterprise", "featured": False, "contact_sales": True,
        "tagline": "For chains, agencies and brands.",
        "prices": {
            USD: {MONTHLY: 7999, HALF_YEARLY: 7199, YEARLY: 6399},
            INR: {MONTHLY: 749900, HALF_YEARLY: 674900, YEARLY: 599900},
        },
    },
)

# The one-off website audit (self-serve, no account needed). Owner-confirmed price, 2026-12-28.
AUDIT_PRICE = {USD: 1099, INR: 109900}

# Add-ons to a plan, priced by plan size (owner-confirmed 2026-12-28). Shown on the site; agreed and invoiced with
# the client until they are sold at checkout.
ADDONS = {
    "aio": {
        "code": "AIO", "name": "Google AI Overviews",
        "tagline": "Get named in the AI answer Google shows above the search results, and in AI Mode.",
        "prices": {"starter": {USD: 999, INR: 89900}, "pro": {USD: 1999, INR: 189900},
                   "enterprise": {USD: 3999, INR: 399900}},
        "includes": [
            "We find which of your keywords show an AI Overview",
            "We check weekly whether the AI Overview names you or a competitor",
            "We rework your pages and Google Business Profile so Google's AI can cite them",
            "AI Overview appearances from your Google Search Console, in your monthly report",
        ],
    },
    "aso": {
        "code": "ASO", "name": "App Store and Google Play",
        "tagline": "For businesses with an app: rank higher when people search the app stores.",
        "prices": {"starter": {USD: 1499, INR: 149900}, "pro": {USD: 2999, INR: 299900},
                   "enterprise": {USD: 5999, INR: 599900}},
        "includes": [
            "App store keyword list researched for you (Enterprise: up to 3 apps)",
            "App name, subtitle and description rewritten for those keywords",
            "Replies to your app reviews, and rating and crash-rate monitoring",
            "Your app's ranking for each keyword, in your monthly report",
        ],
    },
}

# The AI Search Audit: a one-off done-for-you project, ending in a 45-minute growth-plan session.
# Prices confirmed by the owner (2026-12-19). Booked through the contact form until its checkout is built.
SEARCH_AUDIT = {
    "name": "AI Search Audit",
    "price": {USD: 7999, INR: 699900},
    "questions": 20,
    "session_minutes": 45,
}

# Plan values the contact form accepts (rule 3): each plan and period, plus the AI Search Audit. In display order.
PLAN_CHOICES = tuple(
    [SEARCH_AUDIT["name"]]
    + [f"{plan['name']} – {period['label']}" for plan in PLANS for period in PERIODS]
)
PLAN_NAMES = frozenset(PLAN_CHOICES)


def format_money(minor: int, currency: str) -> str:
    """1099, USD -> "$10.99"; 539400, INR -> "₹5,394" (paise shown only when not whole rupees)."""
    major, cents = divmod(minor, 100)
    if currency == INR and cents == 0:
        return f"{SYMBOLS[INR]}{major:,}"
    return f"{SYMBOLS[currency]}{major:,}.{cents:02d}"


def savings_percent(per_month: int, monthly: int) -> int:
    """True saving against paying monthly, rounded down so it is never overstated."""
    return (monthly - per_month) * 100 // monthly


def _plural(n: int, thing: str) -> str:
    return f"{n} {thing}{'s' if n != 1 else ''}"


def plan_includes(key: str) -> list[str]:
    """What the plan card lists, written from PLAN_CONTENTS so the page and the limits never differ.

    Every line says what we do for the client, not only what we check.
    """
    c = PLAN_CONTENTS[key]
    items = [
        "Keyword list researched for you",
        f"{c['keywords_per_week']} Google keywords tracked every week",
        f"{c['questions_per_week']} AI questions tracked every week in ChatGPT, Gemini, Claude and Perplexity",
        f"{_plural(c['pages_per_month'], 'page')} rewritten and optimised for you a month",
        f"{_plural(c['articles_per_month'], 'article')} written and published for you a month",
        f"{_plural(c['factchecks_per_month'], 'AI fact-check')} a month, wrong answers fixed at the source",
        "Technical SEO problems found and fixed every month",
        f"{c['listings']} business listings set up and corrected for you",
        "Google Business Profile set up and kept up to date",
        "Monthly report: what we did, where you rank, what's next",
    ]
    if key == "enterprise":
        items.append("Several locations, brands or products")
    return items


def search_audit_card(currency: str) -> dict:
    """The AI Search Audit card, priced in the visitor's currency."""
    return {
        **SEARCH_AUDIT,
        "price_display": format_money(SEARCH_AUDIT["price"][currency], currency),
        "includes": [
            f"Up to {SEARCH_AUDIT['questions']} customer questions tested in ChatGPT, Claude, Perplexity and Gemini",
            "How often AI recommends you compared with your competitors",
            "Fact-check of what AI says about your business",
            "Website AI-readiness check: all 17 checks",
            "A prioritised growth plan for the next 90 days",
            f"A {SEARCH_AUDIT['session_minutes']}-minute one-to-one session where we walk you through your growth plan",
        ],
    }


def plan_cards(currency: str) -> list[dict]:
    """Everything the pricing section shows for one currency, ready for the template."""
    cards = []
    for plan in PLANS:
        prices = plan["prices"][currency]
        options = []
        for period in PERIODS:
            per_month = prices[period["key"]]
            options.append({
                "period": period["key"],
                "label": period["label"],
                "per_month": format_money(per_month, currency),
                "billed": format_money(per_month * period["months"], currency),
                "months": period["months"],
                "savings": savings_percent(per_month, prices[MONTHLY]),
                "plan_value": f"{plan['name']} – {period['label']}",
            })
        cards.append({**plan, "options": options, "includes": plan_includes(plan["key"])})
    return cards


def gst_breakdown(amount: int, currency: str) -> tuple[int, int]:
    """(GST, total) for an amount. GST applies only to INR and only when GST_ENABLED is on.

    Integer maths, rounded half up to the nearest paisa.
    """
    if currency != INR or not settings.GST_ENABLED:
        return 0, amount
    gst = (amount * settings.GST_RATE_PERCENT + 50) // 100
    return gst, amount + gst


# Plans customers can buy online. Contact-sales plans (Enterprise) are agreed first, then invoiced.
CHECKOUT_PLANS = tuple(p["key"] for p in PLANS if not p["contact_sales"])
PLANS_BY_KEY = {p["key"]: p for p in PLANS}


def plan_cycle_price(plan_key: str, period: str, currency: str) -> dict:
    """Server-set amount charged each billing cycle: per-month price x months, plus GST where it applies."""
    base = PLANS_BY_KEY[plan_key]["prices"][currency][period] * PERIOD_MONTHS[period]
    gst, total = gst_breakdown(base, currency)
    return {"base": base, "gst": gst, "total": total, "currency": currency,
            "total_display": format_money(total, currency),
            "gst_display": format_money(gst, currency) if gst else ""}


def search_audit_price(currency: str) -> dict:
    """Server-set amount for the AI Search Audit, plus GST where it applies."""
    base = SEARCH_AUDIT["price"][currency]
    gst, total = gst_breakdown(base, currency)
    return {"base": base, "gst": gst, "total": total, "currency": currency,
            "total_display": format_money(total, currency),
            "gst_display": format_money(gst, currency) if gst else ""}


def audit_price(currency: str) -> dict:
    """Server-set price of the one-off audit in this currency (never read from the request)."""
    base = AUDIT_PRICE[currency]
    gst, total = gst_breakdown(base, currency)
    return {
        "currency": currency,
        "base": base, "gst": gst, "total": total,
        "base_display": format_money(base, currency),
        "gst_display": format_money(gst, currency),
        "total_display": format_money(total, currency),
        "gst_rate": settings.GST_RATE_PERCENT,
    }


def resolve_currency(request) -> tuple[str, bool]:
    """Display currency: ?cur= (whitelisted), then the saved cookie, then Cloudflare's country.

    Returns (currency, chosen_now): chosen_now means ?cur= was valid and should be saved.
    """
    chosen = request.GET.get("cur", "").upper()
    if chosen in CURRENCIES:
        return chosen, True
    saved = request.COOKIES.get("cur", "").upper()
    if saved in CURRENCIES:
        return saved, False
    country = request.META.get("HTTP_CF_IPCOUNTRY", "").upper()
    return COUNTRY_CURRENCY.get(country, USD), False


def remember_currency(response, currency: str) -> None:
    response.set_cookie("cur", currency, max_age=60 * 60 * 24 * 365, samesite="Lax",
                        secure=settings.IS_PRODUCTION, httponly=True)


def _both(amounts: dict) -> dict:
    """{"usd": "$14.99", "inr": "₹1,499"}: both currencies, so the page can switch without a reload."""
    return {c.lower(): format_money(amounts[c], c) for c in CURRENCIES}


def site_prices() -> dict:
    """Every price and plan detail the marketing pages show, in both currencies, from the constants above."""
    plans = {}
    for plan in PLANS:
        periods = []
        for period in PERIODS:
            per_month = {c: plan["prices"][c][period["key"]] for c in CURRENCIES}
            periods.append({
                **period,
                "price": _both(per_month),
                "billed": _both({c: per_month[c] * period["months"] for c in CURRENCIES}),
                "savings": {c.lower(): savings_percent(per_month[c], plan["prices"][c][MONTHLY]) for c in CURRENCIES},
                "plan_value": f"{plan['name']} – {period['label']}",
            })
        plans[plan["key"]] = {**plan, "periods": periods, "includes": plan_includes(plan["key"]),
                              "contents": PLAN_CONTENTS[plan["key"]]}
    addons = {key: {**a, "tiers": [{"plan": PLANS_BY_KEY[k]["name"], "price": _both(v)} for k, v in a["prices"].items()]}
              for key, a in ADDONS.items()}
    return {
        "plans": plans,
        "plan_order": [p["key"] for p in PLANS],
        "addons": addons,
        "search_audit": {**SEARCH_AUDIT, "price_both": _both(SEARCH_AUDIT["price"])},
        "audit": {"price_both": _both(AUDIT_PRICE)},
        "plan_choices": PLAN_CHOICES,
    }
