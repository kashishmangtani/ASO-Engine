"""
Packages shown on the public pricing section.

Still the placeholder packages from the FastAPI app (app/config.py PRICING). The confirmed
TopNotchListing plans replace these once the founder approves the pricing (decision D3).
"""
from app.config import CURRENCY, PRICING  # noqa: F401  (moves here at cutover)

PLAN_NAMES = frozenset(p["name"] for p in PRICING)
