"""Subscriptions to the done-for-you plans, billed by Razorpay.

A Subscription belongs to an organisation (rule 8). Its status changes only through signed Razorpay
webhooks (rule 19), never through the redirect back from Razorpay or anything the browser sends.
"""
from django.conf import settings
from django.db import models


class RazorpayPlan(models.Model):
    """One Razorpay plan per (plan, billing period, currency, amount), created by `sync_razorpay_plans`.

    A price change creates a new row (and a new Razorpay plan); existing subscriptions keep theirs.
    """

    plan_key = models.CharField(max_length=20)
    period = models.CharField(max_length=20)
    currency = models.CharField(max_length=3)
    amount = models.PositiveIntegerField(help_text="Per billing cycle, smallest currency unit, GST included")
    razorpay_plan_id = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["plan_key", "period", "currency", "amount"],
                                               name="razorpay_plan_unique_price")]

    def __str__(self):
        return f"{self.plan_key} {self.period} {self.currency} {self.amount}"


class Subscription(models.Model):
    class Status(models.TextChoices):   # Razorpay's subscription states
        CREATED = "created"
        AUTHENTICATED = "authenticated"
        ACTIVE = "active"
        PENDING = "pending"             # a renewal failed; Razorpay is retrying (grace period)
        HALTED = "halted"               # retries exhausted: service paused
        PAUSED = "paused"
        CANCELLED = "cancelled"
        COMPLETED = "completed"
        EXPIRED = "expired"

    # The service runs in these states. PENDING is the grace period while Razorpay retries a payment.
    LIVE = (Status.AUTHENTICATED, Status.ACTIVE, Status.PENDING)

    organisation = models.ForeignKey("accounts.Organisation", on_delete=models.PROTECT, related_name="subscriptions")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   related_name="+")
    plan_key = models.CharField(max_length=20)
    period = models.CharField(max_length=20)
    currency = models.CharField(max_length=3)
    amount = models.PositiveIntegerField(help_text="Per billing cycle, smallest currency unit, GST included")
    razorpay_plan = models.ForeignKey(RazorpayPlan, on_delete=models.PROTECT, related_name="subscriptions")
    razorpay_subscription_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    short_url = models.URLField(max_length=300, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CREATED)
    current_end = models.DateTimeField(null=True, blank=True)
    checkout_expires_at = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organisation", "status"])]

    def __str__(self):
        return f"{self.organisation_id} {self.plan_key} {self.status}"

    @property
    def is_live(self) -> bool:
        return self.status in self.LIVE


class SubscriptionCharge(models.Model):
    """One captured payment on a subscription (from `subscription.charged`). Unique per payment id."""

    subscription = models.ForeignKey(Subscription, on_delete=models.PROTECT, related_name="charges")
    razorpay_payment_id = models.CharField(max_length=64, unique=True)
    amount = models.PositiveIntegerField()
    currency = models.CharField(max_length=3)
    paid_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_at"]

    def __str__(self) -> str:
        return f"{self.razorpay_payment_id} on subscription {self.subscription_id}"


def live_subscription(organisation):
    """The organisation's running subscription, or None."""
    if organisation is None:
        return None
    return organisation.subscriptions.filter(status__in=Subscription.LIVE).first()
