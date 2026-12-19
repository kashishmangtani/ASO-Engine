"""
Prices shown on the public site, and the one amount the server ever charges (the one-off audit).

All amounts are integers in the currency's smallest unit (cents / paise), exactly as confirmed by the
founder: no floats, no rounding. Savings percentages and "billed" totals are calculated from these
numbers, never typed in, and savings are rounded DOWN so they never overstate.

The done-for-you packages (app/config.py PRICING) are kept alongside the self-serve plans.
"""
from django.conf import settings

from app.config import CURRENCY as PACKAGE_CURRENCY  # noqa: F401  (moves here at cutover)
from app.config import PRICING as PACKAGES  # noqa: F401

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

# Per-month price for each billing period. Limits for unbuilt features stay hidden until built.
PLANS = (
    {
        "key": "starter", "name": "Starter", "featured": False, "contact_sales": False,
        "tagline": "For one business that wants to be found by AI assistants.",
        "prices": {
            USD: {MONTHLY: 1099, HALF_YEARLY: 999, YEARLY: 899},
            INR: {MONTHLY: 99900, HALF_YEARLY: 89900, YEARLY: 79900},
        },
    },
    {
        "key": "pro", "name": "Pro", "featured": True, "contact_sales": False,
        "tagline": "For growing businesses that compete hard for AI recommendations.",
        "prices": {
            USD: {MONTHLY: 2999, HALF_YEARLY: 2699, YEARLY: 2399},
            INR: {MONTHLY: 279900, HALF_YEARLY: 249900, YEARLY: 224900},
        },
    },
    {
        "key": "enterprise", "name": "Enterprise", "featured": False, "contact_sales": True,
        "tagline": "For agencies, chains and multi-brand teams.",
        "prices": {
            USD: {MONTHLY: 7999, HALF_YEARLY: 7199, YEARLY: 6399},
            INR: {MONTHLY: 749900, HALF_YEARLY: 674900, YEARLY: 599900},
        },
    },
)

# The one-off website audit: the only thing sold at checkout in this release.
AUDIT_PRICE = {USD: 650, INR: 59900}

# Plan values the contact form accepts (rule 3): done-for-you packages, plus each plan and period.
PLAN_NAMES = frozenset(
    [p["name"] for p in PACKAGES]
    + [f"{plan['name']} – {period['label']}" for plan in PLANS for period in PERIODS]
)


def format_money(minor: int, currency: str) -> str:
    """1099, USD -> "$10.99"; 539400, INR -> "₹5,394" (paise shown only when not whole rupees)."""
    major, cents = divmod(minor, 100)
    if currency == INR and cents == 0:
        return f"{SYMBOLS[INR]}{major:,}"
    return f"{SYMBOLS[currency]}{major:,}.{cents:02d}"


def savings_percent(per_month: int, monthly: int) -> int:
    """True saving against paying monthly, rounded down so it is never overstated."""
    return (monthly - per_month) * 100 // monthly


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
        cards.append({**plan, "options": options})
    return cards


def gst_breakdown(amount: int, currency: str) -> tuple[int, int]:
    """(GST, total) for an amount. GST applies only to INR and only when GST_ENABLED is on.

    Integer maths, rounded half up to the nearest paisa.
    """
    if currency != INR or not settings.GST_ENABLED:
        return 0, amount
    gst = (amount * settings.GST_RATE_PERCENT + 50) // 100
    return gst, amount + gst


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
