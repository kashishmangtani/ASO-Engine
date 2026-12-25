"""Apply signed Razorpay subscription webhooks (rule 19).

Called from core.views_audit.razorpay_webhook after the signature and event id are checked and the
event is recorded once (replays are dropped there). Here every field is matched against our own
records before anything changes: the subscription must be ours, on the plan we created it with,
and a charge must be captured for exactly the subscription's amount and currency.
"""
import logging
from datetime import UTC, datetime

from core import funnel
from core.razorpay import PAYMENT_ID_RE

from .models import Subscription, SubscriptionCharge
from .razorpay_subs import SUBSCRIPTION_ID_RE

log = logging.getLogger("topnotch.payments")

EVENTS = frozenset({
    "subscription.authenticated", "subscription.activated", "subscription.charged", "subscription.pending",
    "subscription.halted", "subscription.cancelled", "subscription.completed", "subscription.paused",
    "subscription.resumed", "subscription.updated",
})


def _when(value):
    return datetime.fromtimestamp(value, tz=UTC) if isinstance(value, int) and value > 0 else None


def apply(event: str, payload: dict) -> str:
    """Update the matching subscription. Returns a short outcome for the webhook record."""
    if event not in EVENTS:
        return "ignored"
    try:
        entity = payload["subscription"]["entity"]
        sub_id = str(entity["id"])
    except (KeyError, TypeError):
        return "malformed"
    if not SUBSCRIPTION_ID_RE.fullmatch(sub_id):
        return "malformed"
    sub = (Subscription.objects.select_for_update().select_related("razorpay_plan")
           .filter(razorpay_subscription_id=sub_id).first())
    if sub is None:
        return "unknown_subscription"
    if entity.get("plan_id") != sub.razorpay_plan.razorpay_plan_id:
        log.error("Webhook for subscription %s names a different plan: ignored", sub.pk)
        return "plan_mismatch"
    status = entity.get("status")
    if status not in Subscription.Status.values:
        return "bad_status"

    if event == "subscription.charged":
        payment = (payload.get("payment") or {}).get("entity") or {}
        payment_id = str(payment.get("id", ""))
        if not (payment.get("status") == "captured" and payment.get("amount") == sub.amount
                and payment.get("currency") == sub.currency and PAYMENT_ID_RE.fullmatch(payment_id)):
            log.error("Charge on subscription %s does not match it: not recorded", sub.pk)
            return "charge_mismatch"
        SubscriptionCharge.objects.get_or_create(
            razorpay_payment_id=payment_id,
            defaults={"subscription": sub, "amount": payment["amount"], "currency": payment["currency"]})

    sub.status = status
    sub.current_end = _when(entity.get("current_end")) or sub.current_end
    sub.save(update_fields=["status", "current_end", "updated_at"])
    log.info("Subscription %s is now %s (%s)", sub.pk, status, event)
    if event == "subscription.activated":         # webhook events are applied once (WebhookEvent)
        funnel.record("paid", product=sub.plan_key, currency=sub.currency)
    return f"subscription_{status}"
