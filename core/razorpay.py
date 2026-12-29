"""
Razorpay Payment Links, called with the existing httpx2 client (no SDK dependency).

- Checkout happens on Razorpay's hosted page, so no card data reaches this server.
- A payment counts only after a signed webhook (verify_webhook_signature) matches the order.
- The redirect back (callback) is also signature-checked, but it never marks an order as paid.

Docs: https://razorpay.com/docs/api/payments/payment-links/create-standard/
      https://razorpay.com/docs/webhooks/validate-test/
"""
import hashlib
import hmac
import logging
import re
import time

import httpx2 as httpx
from django.conf import settings

log = logging.getLogger("topnotch.payments")

API = "https://api.razorpay.com/v1/payment_links"
LINK_ID_RE = re.compile(r"plink_[A-Za-z0-9]{6,40}")
PAYMENT_ID_RE = re.compile(r"pay_[A-Za-z0-9]{6,40}")
# Hosted pages we will send a buyer to. Anything else returned by the API is refused.
HOSTED_URL_RE = re.compile(r"https://(rzp\.io|razorpay\.com|[a-z0-9-]+\.razorpay\.com)/[A-Za-z0-9/_\-.?=&]{1,250}")
LINK_LIFETIME_SECONDS = 24 * 60 * 60


class PaymentLinkError(Exception):
    """Razorpay did not create a usable payment link. The message is for logs, never for users."""


def _hmac_ok(secret: str, message: bytes, signature: str) -> bool:
    """HMAC-SHA256 hex digest compared in constant time (rule 19)."""
    if not secret or not signature or len(signature) > 256:
        return False
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def verify_webhook_signature(body: bytes, signature: str) -> bool:
    """X-Razorpay-Signature: HMAC-SHA256 of the raw request body with the webhook secret."""
    return _hmac_ok(settings.RAZORPAY_WEBHOOK_SECRET, body, signature)


def verify_callback_signature(link_id: str, reference_id: str, status: str, payment_id: str, signature: str) -> bool:
    """Redirect back from a Payment Link: HMAC-SHA256 of "link_id|reference_id|status|payment_id" with the key secret."""
    message = f"{link_id}|{reference_id}|{status}|{payment_id}".encode()
    return _hmac_ok(settings.RAZORPAY_KEY_SECRET, message, signature)


def create_payment_link(order, callback_url: str, description: str) -> tuple[str, str]:
    """Create a hosted Payment Link for an order. Returns (link id, hosted URL).

    Amount and currency come from the saved order, which the server priced. Raises PaymentLinkError.
    """
    if not (settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET):
        raise PaymentLinkError("Razorpay keys are not configured")
    payload = {
        "amount": order.amount,
        "currency": order.currency,
        "accept_partial": False,
        "reference_id": order.reference,
        "description": description[:2048],
        "customer": {"email": order.email},
        "notify": {"sms": False, "email": False},
        "reminder_enable": False,
        "expire_by": int(time.time()) + LINK_LIFETIME_SECONDS,
        "callback_url": callback_url,
        "callback_method": "get",
    }
    try:
        r = httpx.post(API, json=payload, timeout=15.0,
                       auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
    except httpx.HTTPError as e:
        raise PaymentLinkError(f"Razorpay unreachable: {type(e).__name__}") from None
    if r.status_code != 200:
        raise PaymentLinkError(f"Razorpay returned HTTP {r.status_code}")
    try:
        data = r.json()
    except ValueError:
        raise PaymentLinkError("Razorpay returned invalid JSON") from None
    link_id, url = str(data.get("id", "")), str(data.get("short_url", ""))
    if not LINK_ID_RE.fullmatch(link_id):
        raise PaymentLinkError("Razorpay returned an unexpected link id")
    if not HOSTED_URL_RE.fullmatch(url):
        raise PaymentLinkError("Razorpay returned an unexpected payment URL")
    if data.get("amount") != order.amount or data.get("currency") != order.currency:
        raise PaymentLinkError("Razorpay link amount or currency differs from the order")
    return link_id, url
