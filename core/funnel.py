"""Sales-funnel events (production readiness item 36; every event is listed in docs/analytics.md).

`record("paid", product="search_audit", currency="INR")` adds one anonymous FunnelEvent. Recording never
breaks the request or job it is called from: a failure is logged and the work carries on.
"""
import logging
import re

from django.db import transaction

from .models import FunnelEvent

log = logging.getLogger("topnotch.funnel")
PRODUCT_RE = re.compile(r"^[a-z0-9_]{0,30}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$|^$")


def record(name: str, product: str = "", currency: str = "") -> None:
    try:
        if name not in FunnelEvent.Name.values or not PRODUCT_RE.match(product) or not CURRENCY_RE.match(currency):
            raise ValueError(f"not a valid funnel event: {name!r} {product!r} {currency!r}")
        with transaction.atomic():          # a savepoint: a failure here leaves the caller's transaction intact
            FunnelEvent.objects.create(name=name, product=product, currency=currency)
    except Exception:  # noqa: BLE001 (analytics must never break a sale)
        log.warning("Funnel event %s was not recorded", name, exc_info=True)
