import secrets

from django.db import models


def new_token() -> str:
    # Public report links use unguessable random tokens, never IDs (rule 8).
    return secrets.token_urlsafe(12)


class Lead(models.Model):
    """A free-check result or a contact-form message (ported from the FastAPI `leads` table)."""

    class Status(models.TextChoices):
        NEW = "new", "New"
        CONTACTED = "contacted", "Contacted"
        QUALIFIED = "qualified", "Qualified"
        WON = "won", "Won"
        LOST = "lost", "Lost"

    token = models.CharField(max_length=64, unique=True, default=new_token)
    name = models.CharField(max_length=200, blank=True)
    email = models.EmailField(max_length=254)
    website = models.CharField(max_length=300, blank=True)
    message = models.TextField(max_length=5000, blank=True)
    source = models.CharField(max_length=100, default="contact")
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    audit_data = models.JSONField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"])]

    def __str__(self) -> str:
        return f"{self.email} ({self.source})"


def new_report_token() -> str:
    # Private paid-report links: 32 random bytes (256 bits), never guessable (rule 8).
    return secrets.token_urlsafe(32)


def new_reference() -> str:
    # Our id for the order at Razorpay (reference_id, max 40 characters).
    return "tnl_" + secrets.token_hex(12)


class Order(models.Model):
    """A one-off purchase: the self-serve website audit or the done-for-you AI Search Audit.

    The amount and currency are set by the server, never the browser.
    """

    class Product(models.TextChoices):
        WEBSITE_AUDIT = "website_audit", "Website AI-readiness audit"
        SEARCH_AUDIT = "search_audit", "AI Search Audit"

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for payment"
        PAID = "paid", "Paid"
        REJECTED = "rejected", "Payment did not match the order"

    class Currency(models.TextChoices):
        USD = "USD", "US dollar"
        INR = "INR", "Indian rupee"

    token = models.CharField(max_length=64, unique=True, default=new_report_token)
    reference = models.CharField(max_length=40, unique=True, default=new_reference)
    product = models.CharField(max_length=20, choices=Product.choices, default=Product.WEBSITE_AUDIT)
    organisation = models.ForeignKey("accounts.Organisation", on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="orders", help_text="Set for AI Search Audit orders")
    email = models.EmailField(max_length=254)
    website = models.CharField(max_length=300, blank=True)
    currency = models.CharField(max_length=3, choices=Currency.choices)
    amount = models.PositiveIntegerField(help_text="Total charged, smallest currency unit, GST included")
    gst_amount = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)

    razorpay_link_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    razorpay_link_url = models.URLField(max_length=300, blank=True)
    razorpay_payment_id = models.CharField(max_length=64, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    audit_data = models.JSONField(null=True, blank=True)
    report = models.JSONField(null=True, blank=True)
    report_model = models.CharField(max_length=60, blank=True)
    report_generated_at = models.DateTimeField(null=True, blank=True)
    report_error = models.CharField(max_length=40, blank=True)

    class ReportStatus(models.TextChoices):
        NONE = "", "Not started"
        QUEUED = "queued", "Waiting for the worker"
        RUNNING = "running", "Being written"
        RETRYING = "retrying", "Delayed: will retry automatically"
        DONE = "done", "Ready"
        FAILED = "failed", "Failed"

    # The background job that writes the report (core/tasks.py).
    report_status = models.CharField(max_length=10, choices=ReportStatus.choices, default="", blank=True)
    report_attempts = models.PositiveSmallIntegerField(default=0)
    report_status_at = models.DateTimeField(null=True, blank=True, help_text="When report_status last changed")
    report_emailed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"]), models.Index(fields=["email"])]

    def __str__(self) -> str:
        return f"{self.reference} {self.status} {self.amount} {self.currency}"


class WebhookEvent(models.Model):
    """Every verified webhook delivery, once. The unique event id makes handlers idempotent (rule 19)."""

    provider = models.CharField(max_length=20, default="razorpay")
    event_id = models.CharField(max_length=100)
    event = models.CharField(max_length=60)
    outcome = models.CharField(max_length=40, blank=True)
    order = models.ForeignKey(Order, null=True, blank=True, on_delete=models.SET_NULL, related_name="webhook_events")
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]
        constraints = [models.UniqueConstraint(fields=["provider", "event_id"], name="unique_webhook_event")]

    def __str__(self) -> str:
        return f"{self.provider} {self.event} {self.event_id} ({self.outcome})"


class AuditLog(models.Model):
    """Security-relevant actions: sign-ins, failed sign-ins, password and 2FA changes (rule 12)."""

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="audit_entries")
    action = models.CharField(max_length=64)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["actor", "created_at"]), models.Index(fields=["action", "created_at"])]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action}"


class AiSpend(models.Model):
    """One paid AI call: reserved before the call at its highest possible cost, settled afterwards.

    `core.ai_budget` refuses a call when today's total (settled plus reserved) would pass the
    daily caps, so a bug or abuse can't run up an unlimited bill.
    """

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    purpose = models.CharField(max_length=40)
    organisation = models.ForeignKey("accounts.Organisation", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="ai_spend")
    order = models.ForeignKey("Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="ai_spend",
                              help_text="The paid order this call was for, so each job's cost is known")
    model = models.CharField(max_length=60)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cost_microusd = models.BigIntegerField(help_text="US dollars x 1,000,000; the reservation until settled")
    settled = models.BooleanField(default=False)
    latency_ms = models.PositiveIntegerField(null=True, blank=True,
                                             help_text="How long the call took; empty for calls before this was kept")
    succeeded = models.BooleanField(null=True, blank=True,
                                    help_text="Whether a reply arrived; the health watch alerts on a high failure rate")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organisation", "created_at"])]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.purpose} {self.model} {self.cost_microusd / 1e6:.4f} USD"


class FunnelEvent(models.Model):
    """One step of the sales funnel (production readiness item 36; docs/analytics.md).

    Deliberately anonymous: no user, organisation, email, IP address, website or cookie, only which step
    happened, for which product and currency, and when. Counting these needs no consent banner.
    """

    class Name(models.TextChoices):
        CHECK_STARTED = "check_started", "Free check started"
        CHECK_COMPLETED = "check_completed", "Free check completed"
        CALL_BOOKED = "call_booked", "Discovery call booked"
        CALL_HELD = "call_held", "Discovery call held"
        SIGNUP = "signup", "Account created"
        CHECKOUT_STARTED = "checkout_started", "Checkout started"
        PAID = "paid", "Paid"
        REPORT_DELIVERED = "report_delivered", "Report delivered"

    name = models.CharField(max_length=20, choices=Name.choices)
    product = models.CharField(max_length=30, blank=True,
                               help_text="website_audit, search_audit or a plan key; empty for steps without one")
    currency = models.CharField(max_length=3, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["name", "created_at"])]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.name} {self.product}"


class DiscoveryCall(models.Model):
    """A free 20-minute discovery call booked on Cal.com (core/views_calls.py).

    Holds personal data (name, email, website, notes): included in the person's data download, deleted when they
    close their account (accounts/personal_data.py) and purged after RETENTION_DAYS["discovery_calls"]. No
    organisation column: the caller isn't a customer yet, and only staff can see these.
    """

    class Status(models.TextChoices):
        BOOKED = "booked", "Booked"
        RESCHEDULED = "rescheduled", "Moved to a new time"
        CANCELLED = "cancelled", "Cancelled"

    class Outcome(models.TextChoices):
        NONE = "", "Not set"
        AUDIT = "audit", "AI Search Audit"
        STARTER = "starter", "Starter plan"
        PRO = "pro", "Pro plan"
        NOT_FIT = "not_fit", "Not a fit"
        NO_SHOW = "no_show", "Didn't attend"

    booking_uid = models.CharField(max_length=100, unique=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.BOOKED)
    start_at = models.DateTimeField()
    name = models.CharField(max_length=200, blank=True)
    email = models.EmailField(max_length=254)
    website = models.CharField(max_length=300, blank=True)
    business_type = models.CharField(max_length=200, blank=True)
    notes = models.TextField(max_length=2000, blank=True)
    outcome = models.CharField(max_length=10, choices=Outcome.choices, blank=True, default="")
    scan_score = models.PositiveSmallIntegerField(null=True, blank=True)
    scan_data = models.JSONField(default=dict, blank=True)
    scanned_at = models.DateTimeField(null=True, blank=True)
    follow_up_sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start_at"]

    def __str__(self) -> str:
        return f"{self.start_at:%Y-%m-%d %H:%M} {self.status} {self.outcome or '-'}"
