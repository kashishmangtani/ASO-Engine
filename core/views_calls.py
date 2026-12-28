"""The free 20-minute discovery call.

- `/call/` (public): what the call is for, then a link out to the Cal.com booking page (CAL_BOOKING_URL). Booking
  happens on Cal.com, so this page has no form and needs no CAPTCHA (rule 11).
- `/webhooks/cal` (public, rule 19): Cal.com tells us about bookings, reschedules and cancellations. The
  HMAC-SHA256 signature (X-Cal-Signature-256) is checked in constant time before anything else, the body is capped,
  and each delivery is recorded once (WebhookEvent), so retries change nothing.
- `/staff/calls/` (staff with 2FA, rule 14): upcoming and past calls, a scan of the caller's website with the 17
  checks before the call, the outcome after it, and a follow-up email that links to the matching checkout.
"""
import hashlib
import hmac
import json
import logging
import re
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.signals import record

from . import funnel, pricing
from .models import DiscoveryCall, WebhookEvent
from .ratelimits import limit
from .views_staff import staff_only

log = logging.getLogger(__name__)

MAX_WEBHOOK_BODY = 64 * 1024
UID_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
WEBSITE_RE = re.compile(r"^https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(:\d{2,5})?(/[^\s<>\"']*)?$")
# Cal.com booking question identifiers (docs/discovery-call.md): set these on the event type.
QUESTIONS = {"website": "website", "business_type": "business-type", "notes": "goals"}
HELD = {DiscoveryCall.Outcome.AUDIT, DiscoveryCall.Outcome.STARTER, DiscoveryCall.Outcome.PRO,
        DiscoveryCall.Outcome.NOT_FIT}
NEXT_STEP = {
    DiscoveryCall.Outcome.AUDIT: ("the AI Search Audit", "/app/checkout/?plan=audit"),
    DiscoveryCall.Outcome.STARTER: ("the Starter plan", f"/app/checkout/?plan=starter&period={pricing.MONTHLY}"),
    DiscoveryCall.Outcome.PRO: ("the Pro plan", f"/app/checkout/?plan=pro&period={pricing.MONTHLY}"),
}


# --------------------------------------------------------------------------- public page
@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_GET
def call_page(request):
    return render(request, "call.html", {"booking_url": settings.CAL_BOOKING_URL,
                                         "minutes": settings.DISCOVERY_CALL_MINUTES})


# --------------------------------------------------------------------------- Cal.com webhook
def verify_signature(body: bytes, signature: str) -> bool:
    secret = settings.CAL_WEBHOOK_SECRET
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


def _answer(payload: dict, key: str) -> str:
    """A booking-form answer. Cal.com sends {"value": ...} objects (newer) or plain strings (older)."""
    value = (payload.get("responses") or {}).get(key)
    if isinstance(value, dict):
        value = value.get("value")
    return value.strip() if isinstance(value, str) else ""


def _website(text: str) -> str:
    text = text.strip()[:300]
    if text and not text.lower().startswith(("http://", "https://")):
        text = "https://" + text
    return text if WEBSITE_RE.fullmatch(text) else ""


def _start(payload: dict) -> datetime:
    start = datetime.fromisoformat(str(payload["startTime"]).replace("Z", "+00:00"))
    if start.tzinfo is None:
        raise ValueError("startTime has no time zone")
    return start


def _caller(payload: dict) -> dict:
    attendee = (payload.get("attendees") or [{}])[0] or {}
    email = (_answer(payload, "email") or str(attendee.get("email") or "")).strip()[:254]
    validate_email(email)
    return {
        "email": email,
        "name": (_answer(payload, "name") or str(attendee.get("name") or ""))[:200],
        "website": _website(_answer(payload, QUESTIONS["website"])),
        "business_type": _answer(payload, QUESTIONS["business_type"])[:200],
        "notes": _answer(payload, QUESTIONS["notes"])[:2000],
    }


def _notify_staff(call: DiscoveryCall, rescheduled: bool = False) -> None:
    recipients = [email for _name, email in settings.ADMINS]
    if not recipients:
        return
    when = timezone.localtime(call.start_at).strftime("%a %d %b %Y, %H:%M %Z")
    body = (f"{'A discovery call moved to a new time' if rescheduled else 'New discovery call booked'}.\n\n"
            f"When: {when}\nName: {call.name or '-'}\nBusiness: {call.business_type or '-'}\n"
            f"Website: {call.website or '-'}\n\nPrepare: {settings.SITE_URL}/staff/calls/\n")
    try:
        send_mail("Discovery call " + ("moved" if rescheduled else "booked"), body, None, recipients)
    except Exception as e:  # noqa: BLE001 (the booking is saved; the email is a courtesy)
        log.error("Could not email the discovery-call notice: %s", type(e).__name__)


TRIGGERS = ("BOOKING_CREATED", "BOOKING_RESCHEDULED", "BOOKING_CANCELLED")
TRIGGER_LABELS = {"BOOKING_CREATED": "created", "BOOKING_RESCHEDULED": "rescheduled", "BOOKING_CANCELLED": "cancelled"}


def _apply(trigger: str, payload: dict) -> str:
    uid = str(payload.get("uid") or "")
    if not UID_RE.fullmatch(uid):
        raise ValueError("bad booking uid")
    if trigger == "BOOKING_CANCELLED":
        updated = DiscoveryCall.objects.filter(booking_uid=uid).update(status=DiscoveryCall.Status.CANCELLED)
        return "cancelled" if updated else "unknown booking"

    fields = {**_caller(payload), "start_at": _start(payload), "status": DiscoveryCall.Status.BOOKED}
    rescheduled = trigger == "BOOKING_RESCHEDULED"
    previous = None
    old_uid = str(payload.get("rescheduleUid") or "")
    if rescheduled and UID_RE.fullmatch(old_uid) and old_uid != uid:
        previous = DiscoveryCall.objects.filter(booking_uid=old_uid).first()
        if previous:
            previous.status = DiscoveryCall.Status.RESCHEDULED
            previous.save(update_fields=["status", "updated_at"])
            # Keep the prepared scan with the new booking.
            fields.update(scan_score=previous.scan_score, scan_data=previous.scan_data, scanned_at=previous.scanned_at)
    call, created = DiscoveryCall.objects.update_or_create(booking_uid=uid, defaults=fields)
    if created and not previous:
        funnel.record("call_booked")
    transaction.on_commit(lambda: _notify_staff(call, rescheduled=rescheduled))
    return "rescheduled" if rescheduled else "booked"


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@csrf_exempt            # authenticated by the HMAC signature instead of a CSRF token
@require_POST
def cal_webhook(request):
    if limited := limit(request, "cal-webhook", "300/m"):
        return limited
    if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_WEBHOOK_BODY:
        return HttpResponse(status=413)
    body = request.body
    if len(body) > MAX_WEBHOOK_BODY:
        return HttpResponse(status=413)
    if not verify_signature(body, request.headers.get("X-Cal-Signature-256", "")):
        log.warning("Rejected Cal.com webhook with a missing or bad signature")
        return HttpResponse(status=400)
    try:
        data = json.loads(body)
        trigger = str(data["triggerEvent"])[:40]
        payload = data.get("payload") or {}
        if not isinstance(payload, dict):
            raise TypeError("payload is not an object")
        uid = str(payload.get("uid") or "")[:58]
    except (ValueError, KeyError, TypeError):
        return HttpResponse(status=400)
    if trigger not in TRIGGERS:                          # whitelist (rule 3): other Cal.com events change nothing
        return HttpResponse("ignored", content_type="text/plain")
    trigger = TRIGGERS[TRIGGERS.index(trigger)]          # our own constant from here on, never the request's text

    try:
        with transaction.atomic():
            try:
                with transaction.atomic():
                    delivery = WebhookEvent.objects.create(provider="cal", event_id=f"{trigger}:{uid}", event=trigger)
            except IntegrityError:
                return HttpResponse("duplicate", content_type="text/plain")   # a retry: already handled
            delivery.outcome = _apply(trigger, payload)
            delivery.save(update_fields=["outcome"])
    except (ValueError, KeyError, TypeError, ValidationError):
        log.warning("Cal.com webhook had a booking we could not read (%s)", TRIGGER_LABELS[trigger])
        return HttpResponse(status=400)
    return HttpResponse("ok", content_type="text/plain")


# --------------------------------------------------------------------------- staff pages
@require_GET
@staff_only
def calls(request):
    record("staff_viewed_calls", request, request.user)
    now = timezone.now()
    live = DiscoveryCall.objects.exclude(status=DiscoveryCall.Status.RESCHEDULED)
    return render(request, "staff/calls.html", {
        "upcoming": list(live.filter(start_at__gte=now - timedelta(minutes=settings.DISCOVERY_CALL_MINUTES))
                         .order_by("start_at")[:100]),
        "past": list(live.filter(start_at__lt=now - timedelta(minutes=settings.DISCOVERY_CALL_MINUTES))[:100]),
        "outcomes": DiscoveryCall.Outcome.choices,
        "next_step": NEXT_STEP,
        "booking_url": settings.CAL_BOOKING_URL,
    })


def _call_or_404(request) -> DiscoveryCall:
    """The call named by the form's "call" field. Private URLs carry no IDs (accounts/tests/test_route_matrix.py)."""
    pk = request.POST.get("call", "")
    if not pk.isdigit():
        raise Http404
    return get_object_or_404(DiscoveryCall, pk=int(pk))


@require_POST
@staff_only
def call_outcome(request):
    call = _call_or_404(request)
    outcome = request.POST.get("outcome", "")
    if outcome not in DiscoveryCall.Outcome.values:
        raise Http404
    was_held = call.outcome in HELD
    call.outcome = outcome
    call.save(update_fields=["outcome", "updated_at"])
    if outcome in HELD and not was_held:
        funnel.record("call_held")
    record("staff_set_call_outcome", request, request.user, call=call.pk, outcome=outcome)
    return redirect("staff_calls")


@require_POST
@staff_only
def call_scan(request):
    if limited := limit(request, "staff-call-scan", "20/h"):
        return limited
    call = _call_or_404(request)
    if call.website:
        from . import tasks
        tasks.scan_call_website.delay(call.pk)
        record("staff_scanned_call_website", request, request.user, call=call.pk)
    return redirect("staff_calls")


@require_POST
@staff_only
def call_follow_up(request):
    if limited := limit(request, "staff-call-follow-up", "30/h"):
        return limited
    call = _call_or_404(request)
    if call.outcome not in NEXT_STEP or call.follow_up_sent_at:
        return redirect("staff_calls")          # nothing to recommend, or already sent: never email twice
    product, path = NEXT_STEP[call.outcome]
    first = call.name.split()[0] if call.name.split() else "there"
    body = (f"Hi {first},\n\nThanks for the call. As we discussed, the best next step for your business is "
            f"{product}. You can start here:\n{settings.SITE_URL}{path}\n\n"
            f"If you have any questions, just reply to this email.\n\n{settings.AGENCY_NAME}\n")
    try:
        send_mail("Your next step after our call", body, None, [call.email])
    except Exception as e:  # noqa: BLE001 (shown as not sent; staff can try again)
        log.error("Could not send the discovery-call follow-up: %s", type(e).__name__)
        return redirect("staff_calls")
    call.follow_up_sent_at = timezone.now()
    call.save(update_fields=["follow_up_sent_at", "updated_at"])
    record("staff_sent_call_follow_up", request, request.user, call=call.pk, outcome=call.outcome)
    return redirect("staff_calls")
