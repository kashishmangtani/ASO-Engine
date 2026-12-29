"""Background jobs (Celery). The paid report is written here, never inside a web request.

Flow: the payment webhook (or the report page, if the job is missing) calls `queue_report`. The worker runs
`generate_report`: the 17 checks, then Claude. No database transaction or row lock is held while it waits on the
network. Temporary failures (Claude busy or unavailable, a plan that came out wrong) are retried automatically with
growing, randomised delays; the report page meanwhile says the analysis is delayed and we'll email the link.
When the report is ready, the buyer gets an email with their private link.
"""
import logging
import random
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.rls import system_access

from . import funnel, report
from .models import Order

log = logging.getLogger(__name__)

S = Order.ReportStatus
MAX_ATTEMPTS = 6
# Worth trying again later. "site_unreachable" isn't: the buyer fixes their site, then presses "Try again".
TRANSIENT = {"ai_busy", "ai_unavailable", "plan_invalid", "plan_incomplete"}
# A job that hasn't moved for this long is treated as lost (worker restarted, queue flushed) and queued again.
STALE_AFTER = timedelta(minutes=30)


def retry_delay(attempt: int) -> int:
    """Seconds before attempt number `attempt` + 1: 60, 120, 240, 480, 960 (capped), each +/- 25% so retries
    from many orders don't arrive at Claude at the same moment."""
    base = min(60 * 2 ** (attempt - 1), 960)
    return int(base * random.uniform(0.75, 1.25))  # noqa: S311 (retry jitter, not security)


def _stale(now):
    return Q(report_status__in=[S.QUEUED, S.RUNNING, S.RETRYING], report_status_at__lt=now - STALE_AFTER)


def queue_report(order_pk: int, retry: bool = False) -> bool:
    """Queue the report job for a paid order unless it is already queued, running or done. Returns True if queued.

    The status change is one UPDATE, so two page loads (or a page load and the webhook) can't queue it twice.
    `retry=True` is the buyer pressing "Try again" after a failure: it also resets the attempt count.
    """
    now = timezone.now()
    startable = Q(report_status__in=[S.NONE]) | _stale(now)
    if retry:
        startable |= Q(report_status=S.FAILED)
    changes = {"report_status": S.QUEUED, "report_status_at": now, "report_error": ""}
    if retry:
        changes["report_attempts"] = 0
    queued = (Order.objects.filter(pk=order_pk, status=Order.Status.PAID, product=Order.Product.WEBSITE_AUDIT,
                                   report__isnull=True)
              .filter(startable).update(**changes))
    if queued:
        transaction.on_commit(lambda: generate_report.delay(order_pk))
    return bool(queued)


@shared_task(ignore_result=True)
def generate_report(order_pk: int) -> None:
    with system_access("background report job: finds the paid order by the id our own code queued"):
        now = timezone.now()
        claimed = (Order.objects.filter(pk=order_pk, report__isnull=True)
                   .filter(Q(report_status__in=[S.QUEUED, S.RETRYING]) | _stale(now))
                   .update(report_status=S.RUNNING, report_status_at=now))
        if not claimed:
            return                                       # done already, or another worker has it
        order = Order.objects.get(pk=order_pk)
        try:
            report.generate(order)                       # network calls; no transaction is open here
        except report.ReportError as e:
            _failed(order, e.code)
            return
        except Exception:
            # A bug or an unexpected library error: never leave the buyer watching "writing your report" forever.
            # log.exception is ERROR level, so the owner is alerted (topnotch/alerts.py); the buyer gets "Try again".
            log.exception("Report job for order %s crashed", order.reference)
            Order.objects.filter(pk=order_pk).update(report_status=S.FAILED, report_status_at=timezone.now(),
                                                     report_error="internal",
                                                     report_attempts=order.report_attempts + 1)
            return
        Order.objects.filter(pk=order_pk).update(report_status=S.DONE, report_status_at=timezone.now())
        _email_report_ready(order)
        funnel.record("report_delivered", product=order.product, currency=order.currency)


def _failed(order: Order, code: str) -> None:
    attempts = order.report_attempts + 1
    now = timezone.now()
    if code in TRANSIENT and attempts < MAX_ATTEMPTS:
        Order.objects.filter(pk=order.pk).update(report_status=S.RETRYING, report_status_at=now,
                                                 report_error=code, report_attempts=attempts)
        delay = retry_delay(attempts)
        log.warning("Report for order %s delayed (%s); retry %d in %ds", order.reference, code, attempts, delay)
        generate_report.apply_async((order.pk,), countdown=delay)
        return
    Order.objects.filter(pk=order.pk).update(report_status=S.FAILED, report_status_at=now,
                                             report_error=code, report_attempts=attempts)
    if code in TRANSIENT:      # we gave up on our side: alert the owner (topnotch/alerts.py emails ERROR logs)
        log.error("Report for order %s failed after %d attempts (%s)", order.reference, attempts, code)
    else:
        log.info("Report for order %s could not be written: %s", order.reference, code)


def _email_report_ready(order: Order) -> None:
    link = f"{settings.SITE_URL}/audit/r/{order.token}"
    body = (
        "Your website audit report is ready.\n\n"
        f"Open it here (this is your private link, so keep it safe):\n{link}\n\n"
        f"Order {order.reference}\n\n"
        f"Questions? Reply to this email.\n\n{settings.AGENCY_NAME}\n"
    )
    try:
        send_mail("Your audit report is ready", body, None, [order.email])
    except Exception as e:  # noqa: BLE001 (the report is saved; the email is a courtesy)
        log.error("Could not email the report link for order %s: %s", order.reference, type(e).__name__)
        return
    Order.objects.filter(pk=order.pk).update(report_emailed_at=timezone.now())


@shared_task(ignore_result=True)
def scan_call_website(call_pk: int) -> None:
    """Staff pressed "Scan website" before a discovery call: run the 17 checks (SSRF-guarded) and keep the score."""
    from .auditor import audit as run_audit
    from .models import DiscoveryCall

    call = DiscoveryCall.objects.filter(pk=call_pk).first()
    if call is None or not call.website:
        return
    result = run_audit(call.website, public=True)
    if result.get("error"):
        data = {"error": str(result["error"])[:200]}
        score = None
    else:
        data = {"checks": [{"category": c["category"], "name": c["name"], "passed": bool(c["passed"])}
                           for c in result.get("checks", [])]}
        score = result.get("score")
    DiscoveryCall.objects.filter(pk=call_pk).update(scan_score=score, scan_data=data, scanned_at=timezone.now())


@shared_task(ignore_result=True)
def purge_old_data() -> None:
    """Nightly retention clean-up (CELERY_BEAT_SCHEDULE): the purge_old_data command, run by the worker's beat."""
    from django.core.management import call_command
    call_command("purge_old_data")


@shared_task(ignore_result=True)
def worker_heartbeat() -> None:
    """Every minute (CELERY_BEAT_SCHEDULE): proves the worker and its beat are running, for /readyz."""
    from . import health
    health.record_worker_heartbeat()


@shared_task(ignore_result=True)
def health_watch() -> None:
    """Every 5 minutes (CELERY_BEAT_SCHEDULE): stuck reports, AI failure rate, AI spend (core/watch.py)."""
    from . import watch
    watch.run()
