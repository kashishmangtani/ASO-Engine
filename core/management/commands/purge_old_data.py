"""Delete personal data we no longer need (data retention, India's DPDP Act 2023). Run nightly.

    python manage.py purge_old_data            # delete
    python manage.py purge_old_data --dry-run  # only count

Periods come from settings.RETENTION_DAYS (environment variables RETENTION_*_DAYS). Paid orders and
subscription payments are never deleted here: tax law requires them to be kept.
"""
from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.rls import system_access
from core.models import AiSpend, AuditLog, DiscoveryCall, Lead, Order, WebhookEvent


class Command(BaseCommand):
    help = "Delete free-check leads, discovery-call bookings, unpaid orders, old logs and expired sessions past their retention period."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Count what would be deleted, delete nothing.")

    def handle(self, *args, dry_run=False, **options):
        now = timezone.now()
        days = settings.RETENTION_DAYS

        def before(key):
            return now - timedelta(days=days[key])

        with system_access("nightly retention: delete expired unpaid orders"), transaction.atomic():
            targets = {
                "free-check and contact leads": Lead.objects.filter(created_at__lt=before("leads")),
                "unpaid orders": Order.objects.exclude(status=Order.Status.PAID)
                                              .filter(created_at__lt=before("unpaid_orders")),
                "webhook records": WebhookEvent.objects.filter(received_at__lt=before("webhook_events")),
                "security log entries": AuditLog.objects.filter(created_at__lt=before("audit_log")),
                "AI spending records": AiSpend.objects.filter(created_at__lt=before("ai_spend")),
                "discovery-call bookings": DiscoveryCall.objects.filter(start_at__lt=before("discovery_calls")),
                "expired sessions": Session.objects.filter(expire_date__lt=now),
            }
            for label, queryset in targets.items():
                # Deleting an order sets its webhook records' order to empty (on_delete=SET_NULL).
                count = queryset.count() if dry_run else queryset.filter().delete()[1].get(queryset.model._meta.label, 0)
                self.stdout.write(f"{'Would delete' if dry_run else 'Deleted'} {count} {label}")
