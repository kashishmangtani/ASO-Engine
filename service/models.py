"""The done-for-you service engine's data. Everything belongs to one organisation (rule 8)."""
from django.conf import settings
from django.db import models


class TrackedQuestion(models.Model):
    """A question a customer would ask an AI assistant. The plan caps how many are active."""

    organisation = models.ForeignKey("accounts.Organisation", on_delete=models.CASCADE, related_name="tracked_questions")
    text = models.CharField(max_length=300)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        indexes = [models.Index(fields=["organisation", "active"])]

    def __str__(self):
        return self.text


class Fact(models.Model):
    """One line of the customer's fact sheet. Fact-checks use only facts the customer has approved."""

    organisation = models.ForeignKey("accounts.Organisation", on_delete=models.CASCADE, related_name="facts")
    question = models.CharField(max_length=500)
    answer = models.CharField(max_length=2000)
    approved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.question


class ServiceJob(models.Model):
    """One piece of scheduled work. Unique per (organisation, kind, period), so it can never run twice."""

    class Kind(models.TextChoices):
        TRACK = "track", "AI visibility tracking"
        FACTCHECK = "factcheck", "Fact-check"
        AUDIT_PLAN = "audit_plan", "Website audit and action plan"
        REPORT = "report", "Monthly report"

    class Status(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"
        SKIPPED = "skipped"   # the subscription stopped being live before the job ran

    organisation = models.ForeignKey("accounts.Organisation", on_delete=models.CASCADE, related_name="service_jobs")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    period_key = models.CharField(max_length=40, help_text="e.g. 2026-W51, 2026-12, 2026-12-f2, manual-…")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", help_text="Staff member who ran it by hand; empty if scheduled")
    result = models.JSONField(default=dict, blank=True)
    output_text = models.TextField(blank=True, help_text="Markdown, e.g. the action plan")
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["organisation", "kind", "period_key"],
                                               name="service_job_once_per_period")]
        indexes = [models.Index(fields=["status", "created_at"]),
                   models.Index(fields=["organisation", "kind", "status"])]

    def __str__(self):
        return f"{self.organisation_id} {self.kind} {self.period_key} {self.status}"


class TrackingAnswer(models.Model):
    job = models.ForeignKey(ServiceJob, on_delete=models.CASCADE, related_name="tracking_answers")
    question = models.ForeignKey(TrackedQuestion, null=True, on_delete=models.SET_NULL, related_name="+")
    question_text = models.CharField(max_length=300)
    engine = models.CharField(max_length=20)
    answer = models.TextField(blank=True)
    citations = models.JSONField(default=list, blank=True)
    mentioned = models.BooleanField(default=False)
    cited = models.BooleanField(default=False)
    position = models.PositiveSmallIntegerField(null=True, blank=True)
    sentiment = models.CharField(max_length=10, blank=True)
    competitors_mentioned = models.JSONField(default=list, blank=True)
    error = models.TextField(blank=True)


class FactCheckAnswer(models.Model):
    job = models.ForeignKey(ServiceJob, on_delete=models.CASCADE, related_name="factcheck_answers")
    fact = models.ForeignKey(Fact, null=True, on_delete=models.SET_NULL, related_name="+")
    question = models.CharField(max_length=500)
    expected = models.CharField(max_length=2000)
    engine = models.CharField(max_length=20)
    answer = models.TextField(blank=True)
    citations = models.JSONField(default=list, blank=True)
    verdict = models.CharField(max_length=20, blank=True)
    explanation = models.TextField(blank=True)
    wrong_claims = models.JSONField(default=list, blank=True)
    error = models.TextField(blank=True)


class AICall(models.Model):
    """The cost ledger: one row per AI API call, so prices can be set from real costs (Phase 7)."""

    organisation = models.ForeignKey("accounts.Organisation", on_delete=models.CASCADE, related_name="ai_calls")
    job = models.ForeignKey(ServiceJob, null=True, on_delete=models.SET_NULL, related_name="ai_calls")
    kind = models.CharField(max_length=20)
    provider = models.CharField(max_length=20)
    model = models.CharField(max_length=80)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    searches = models.PositiveIntegerField(default=0)
    usage_missing = models.BooleanField(default=False, help_text="The provider sent no token counts")
    cost_micro_usd = models.BigIntegerField(null=True, blank=True,
                                            help_text="Estimated, in millionths of a dollar; empty if unpriced")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["organisation", "created_at"])]
