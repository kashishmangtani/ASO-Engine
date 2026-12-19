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
