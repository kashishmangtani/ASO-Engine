"""Razorpay Plans and Subscriptions API, called with the existing httpx2 client (no SDK).

- Checkout happens on Razorpay's hosted page, so no card data reaches this server.
- A subscription's status changes only after a signed webhook (core.views_audit.razorpay_webhook).
- Every id and URL Razorpay returns is checked against a strict pattern before it is stored or used.

Docs: https://razorpay.com/docs/api/payments/subscriptions/
"""
import logging
import re
import time

import httpx2 as httpx
from django.conf import settings

from core.razorpay import HOSTED_URL_RE

log = logging.getLogger("topnotch.payments")

API = "https://api.razorpay.com/v1"
PLAN_ID_RE = re.compile(r"plan_[A-Za-z0-9]{6,40}")
SUBSCRIPTION_ID_RE = re.compile(r"sub_[A-Za-z0-9]{6,40}")
CHECKOUT_LIFETIME_SECONDS = 24 * 60 * 60

# Our billing period -> Razorpay (period, interval), and how many cycles a subscription runs before
# it completes (about ten years; Razorpay requires a limit).
PERIODS = {"monthly": ("monthly", 1, 120), "half_yearly": ("monthly", 6, 20), "yearly": ("yearly", 1, 10)}


class RazorpayError(Exception):
    """Razorpay refused or returned something unusable. The message is for logs, never for users."""


def _call(method: str, path: str, payload: dict) -> dict:
    if not (settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET):
        raise RazorpayError("Razorpay keys are not configured")
    try:
        r = httpx.request(method, f"{API}{path}", json=payload, timeout=15.0,
                          auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
    except httpx.HTTPError as e:
        raise RazorpayError(f"Razorpay unreachable: {type(e).__name__}") from None
    if r.status_code != 200:
        raise RazorpayError(f"Razorpay returned HTTP {r.status_code}")
    try:
        data = r.json()
    except ValueError:
        raise RazorpayError("Razorpay returned invalid JSON") from None
    if not isinstance(data, dict):
        raise RazorpayError("Razorpay returned an unexpected body")
    return data


def create_plan(plan_name: str, period: str, currency: str, amount: int) -> str:
    """Create a Razorpay plan and return its id."""
    rp_period, interval, _ = PERIODS[period]
    data = _call("POST", "/plans", {
        "period": rp_period, "interval": interval,
        "item": {"name": plan_name[:100], "amount": amount, "currency": currency},
    })
    plan_id = str(data.get("id", ""))
    item = data.get("item") or {}
    if not PLAN_ID_RE.fullmatch(plan_id):
        raise RazorpayError("Razorpay returned an unexpected plan id")
    if item.get("amount") != amount or item.get("currency") != currency:
        raise RazorpayError("Razorpay plan amount or currency differs from ours")
    return plan_id


def create_subscription(razorpay_plan_id: str, period: str, notes: dict) -> tuple[str, str, int]:
    """Create a subscription on a plan. Returns (subscription id, hosted checkout URL, expires_at unix time)."""
    expires = int(time.time()) + CHECKOUT_LIFETIME_SECONDS
    data = _call("POST", "/subscriptions", {
        "plan_id": razorpay_plan_id, "total_count": PERIODS[period][2], "quantity": 1,
        "customer_notify": 1, "expire_by": expires, "notes": {k: str(v)[:250] for k, v in notes.items()},
    })
    sub_id, url = str(data.get("id", "")), str(data.get("short_url", ""))
    if not SUBSCRIPTION_ID_RE.fullmatch(sub_id):
        raise RazorpayError("Razorpay returned an unexpected subscription id")
    if not HOSTED_URL_RE.fullmatch(url):
        raise RazorpayError("Razorpay returned an unexpected checkout URL")
    if data.get("plan_id") != razorpay_plan_id:
        raise RazorpayError("Razorpay subscription is on a different plan")
    return sub_id, url, expires


def cancel_at_cycle_end(subscription_id: str) -> None:
    """Stop renewal: the subscription runs to the end of the paid period, then Razorpay cancels it."""
    if not SUBSCRIPTION_ID_RE.fullmatch(subscription_id):
        raise RazorpayError("Not a subscription id")
    data = _call("POST", f"/subscriptions/{subscription_id}/cancel", {"cancel_at_cycle_end": 1})
    if data.get("id") != subscription_id:
        raise RazorpayError("Razorpay cancelled a different subscription")
