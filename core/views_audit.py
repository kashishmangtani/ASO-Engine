"""
Paid one-off website audit: order form -> Razorpay hosted payment -> signed webhook -> private report.

Security notes (rules 3, 4, 8, 10, 11, 19):
- The price is set on the server from a whitelisted currency; the browser never sends an amount.
- An order becomes PAID only in the webhook, after the signature, event id, link id, reference,
  amount and currency all match. The redirect back from Razorpay is checked but never marks payment.
- Reports live at a 256-bit random token URL, sent noindex + no-store, disallowed in robots.txt.
"""
import json
import logging
import re

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django_ratelimit.core import is_ratelimited

from accounts.rls import system_access_view
from core.auditor import summarise as summarise_checks

from . import funnel, pricing, razorpay, tasks
from .forms import AuditOrderForm
from .models import Order, WebhookEvent
from .ratelimits import limit
from .security import is_human
from .views import PUBLIC_ERRORS, render_with_currency

log = logging.getLogger("topnotch.payments")

ORDER_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{40,64}")
EVENT_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,100}")
REFERENCE_RE = re.compile(r"tnl_[0-9a-f]{24}")
CALLBACK_STATUSES = {"paid", "partially_paid", "created", "expired", "cancelled"}
MAX_WEBHOOK_BODY = 64 * 1024

AUDIT_ERRORS = {
    **PUBLIC_ERRORS,
    "terms": "Please accept the Terms and Refund policy to continue.",
    "payment": "We couldn't start the payment just now. Nothing was charged. Please try again in a few minutes.",
}
REPORT_ERRORS = {
    "site_unreachable": "We couldn't load your website to run the checks. Make sure it is online, then try again.",
    "ai_busy": "Our report writer is busy right now. Please try again in a minute.",
    "ai_unavailable": "Our report writer is unavailable right now. Please try again in a few minutes.",
    "plan_invalid": "The fix plan didn't come out right. Please try again.",
    "plan_incomplete": "The fix plan didn't cover every check. Please try again.",
    "rate": "You've tried several times in a short while. Please wait a few minutes and try again.",
    "internal": "Something went wrong on our side while writing your report. We've been alerted; please try again.",
}


def _limited(request, group: str, rate: str, method="POST", key="ip") -> bool:
    return is_ratelimited(request, group=group, key=key, rate=rate, method=method, increment=True)


def _order_or_404(token: str) -> Order:
    if not ORDER_TOKEN_RE.fullmatch(token):
        raise Http404
    order = Order.objects.filter(token=token).first()
    if order is None:
        raise Http404
    return order


# --------------------------------------------------------------------------- order form
@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_http_methods(["GET", "POST"])
@system_access_view("self-serve audit order: belongs to no organisation, reached by its token")
def audit_order(request):
    if not settings.PAYMENTS_ENABLED:      # online payment off: no orders are created
        return redirect("/?where=contact#contact")
    if request.method == "GET":
        return render_with_currency(request, "audit/order.html", {
            "error": AUDIT_ERRORS.get(request.GET.get("error", ""), ""),
            "needs_turnstile": True,
        })

    form = AuditOrderForm(request.POST)
    if not form.is_valid():
        code = "terms" if "terms" in form.errors and len(form.errors) == 1 else "invalid"
        return redirect(f"/audit?error={code}")
    if limited := limit(request, "audit-order", "5/h", message="You've started several orders in a short time."):
        return limited
    if not is_human(request, form):
        return redirect("/audit?error=captcha")

    price = pricing.audit_price(form.cleaned_data["currency"])     # server-set amount
    order = Order.objects.create(
        email=form.cleaned_data["email"], website=form.cleaned_data["website"],
        currency=price["currency"], amount=price["total"], gst_amount=price["gst"],
    )
    funnel.record("checkout_started", product=order.product, currency=order.currency)
    callback = request.build_absolute_uri(reverse("audit_callback"))
    try:
        link_id, url = razorpay.create_payment_link(order, callback, f"Website AI-readiness audit ({order.reference})")
    except razorpay.PaymentLinkError as e:
        log.error("Payment link for %s failed: %s", order.reference, e)
        return redirect("/audit?error=payment")
    order.razorpay_link_id, order.razorpay_link_url = link_id, url
    order.save(update_fields=["razorpay_link_id", "razorpay_link_url"])
    return redirect("audit_pay", token=order.token)


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_GET
@system_access_view("private token link: the token is the proof of access (rule 8)")
def audit_pay(request, token: str):
    """Order summary with a plain link to Razorpay's hosted page (keeps CSP form-action 'self')."""
    if limited := limit(request, "audit-view", "60/m", method="GET"):
        return limited
    order = _order_or_404(token)
    if order.status == Order.Status.PAID:
        return redirect("audit_report", token=order.token)
    return render(request, "audit/pay.html", {
        "order": order,
        "total": pricing.format_money(order.amount, order.currency),
        "gst": pricing.format_money(order.gst_amount, order.currency) if order.gst_amount else "",
    })


# --------------------------------------------------------------------------- redirect back from Razorpay
@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_GET
@system_access_view("Razorpay redirect: signature-checked, then finds the order by link id and reference")
def audit_callback(request):
    if limited := limit(request, "audit-callback", "30/m", method="GET"):
        return limited
    q = request.GET
    link_id = q.get("razorpay_payment_link_id", "")
    reference = q.get("razorpay_payment_link_reference_id", "")
    status = q.get("razorpay_payment_link_status", "")
    payment_id = q.get("razorpay_payment_id", "")
    signature = q.get("razorpay_signature", "")
    well_formed = (razorpay.LINK_ID_RE.fullmatch(link_id) and REFERENCE_RE.fullmatch(reference)
                   and status in CALLBACK_STATUSES and razorpay.PAYMENT_ID_RE.fullmatch(payment_id))
    if not well_formed or not razorpay.verify_callback_signature(link_id, reference, status, payment_id, signature):
        log.warning("Rejected Razorpay callback with a bad or missing signature")
        return HttpResponseBadRequest("This payment link could not be verified.", content_type="text/plain")
    order = Order.objects.filter(razorpay_link_id=link_id, reference=reference).first()
    if order is None:
        raise Http404
    # Paid status is set only by the webhook; the report page waits for it.
    return redirect("audit_report", token=order.token)


# --------------------------------------------------------------------------- signed webhook (rule 19)
def _apply_payment_link_paid(payload: dict) -> tuple[str, Order | None]:
    """Mark the matching order paid if, and only if, everything matches. Returns (outcome, order)."""
    try:
        link = payload["payment_link"]["entity"]
        payment = payload["payment"]["entity"]
    except (KeyError, TypeError):
        return "malformed", None
    order = (Order.objects.select_for_update()
             .filter(razorpay_link_id=str(link.get("id", "")), reference=str(link.get("reference_id", "")))
             .first())
    if order is None:
        return "unknown_order", None
    if order.status == Order.Status.PAID:
        return "already_paid", order
    matches = (
        link.get("status") == "paid" and payment.get("status") == "captured"
        and link.get("amount") == order.amount and link.get("amount_paid") == order.amount
        and payment.get("amount") == order.amount
        and link.get("currency") == order.currency and payment.get("currency") == order.currency
        and isinstance(payment.get("id"), str) and razorpay.PAYMENT_ID_RE.fullmatch(payment["id"])
    )
    if not matches:
        log.error("Payment for order %s does not match it: not marked paid", order.reference)
        order.status = Order.Status.REJECTED
        order.save(update_fields=["status"])
        return "mismatch", order
    order.status = Order.Status.PAID
    order.razorpay_payment_id = payment["id"]
    order.paid_at = timezone.now()
    order.save(update_fields=["status", "razorpay_payment_id", "paid_at"])
    log.info("Order %s paid", order.reference)
    funnel.record("paid", product=order.product, currency=order.currency)
    return "paid", order


@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@csrf_exempt    # authenticated by the HMAC signature instead of a CSRF token
@require_POST
@system_access_view("signed Razorpay webhook: updates any organisation's order or subscription (rule 19)")
def razorpay_webhook(request):
    if limited := limit(request, "razorpay-webhook", "300/m"):
        return limited                      # Razorpay retries later (Retry-After is set)
    if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_WEBHOOK_BODY:
        return HttpResponse(status=413)
    body = request.body
    if len(body) > MAX_WEBHOOK_BODY:
        return HttpResponse(status=413)
    if not razorpay.verify_webhook_signature(body, request.headers.get("X-Razorpay-Signature", "")):
        log.warning("Rejected Razorpay webhook with a bad signature")
        return HttpResponse(status=400)
    event_id = request.headers.get("X-Razorpay-Event-Id", "")
    if not EVENT_ID_RE.fullmatch(event_id):
        return HttpResponse(status=400)
    try:
        data = json.loads(body)
        event = str(data["event"])[:60]
        payload = data.get("payload") or {}
    except (ValueError, KeyError, TypeError):
        return HttpResponse(status=400)

    with transaction.atomic():
        try:
            with transaction.atomic():
                record = WebhookEvent.objects.create(event_id=event_id, event=event)
        except IntegrityError:
            return HttpResponse("duplicate", content_type="text/plain")   # replay: already handled
        if event == "payment_link.paid":
            outcome, order = _apply_payment_link_paid(payload)
        elif event.startswith("subscription."):
            from billing import webhooks as subscription_webhooks  # billing depends on core, not the reverse
            outcome, order = subscription_webhooks.apply(event, payload), None
        else:
            outcome, order = "ignored", None
        record.outcome, record.order = outcome, order
        record.save(update_fields=["outcome", "order"])
        if outcome == "paid":
            tasks.queue_report(order.pk)     # the worker starts once this transaction commits
    return HttpResponse("ok", content_type="text/plain")


# --------------------------------------------------------------------------- the private report
@login_not_required     # public on purpose (rule 2): listed in docs/routes.md
@require_GET
@system_access_view("private token link: the token is the proof of access (rule 8)")
def audit_report(request, token: str):
    if limited := limit(request, "audit-view", "60/m", method="GET"):
        return limited
    order = _order_or_404(token)
    if order.status != Order.Status.PAID:
        return render(request, "audit/waiting.html", {"order": order})
    if order.product == Order.Product.SEARCH_AUDIT:
        return redirect("service_setup")      # done for you: the next step is the setup form

    if order.report is None:
        # The report is written by a background worker (core/tasks.py): this page only queues it and waits.
        retry = request.GET.get("retry") == "1" and order.report_status == Order.ReportStatus.FAILED
        if retry and _limited(request, f"audit-retry-{order.pk}", "6/h", method="GET", key=lambda g, r: "order"):
            return render(request, "audit/waiting.html", {"order": order, "error": REPORT_ERRORS["rate"]}, status=429)
        tasks.queue_report(order.pk, retry=retry)        # no-op if already queued, running or done
        if retry:
            return redirect("audit_report", token=order.token)   # so a reload doesn't press "Try again" again
        order.refresh_from_db()
        if order.report is None:
            failed = order.report_status == Order.ReportStatus.FAILED
            return render(request, "audit/waiting.html", {
                "order": order, "error": REPORT_ERRORS.get(order.report_error, REPORT_ERRORS["ai_unavailable"])
                if failed else "", "delayed": order.report_status == Order.ReportStatus.RETRYING})

    checks = order.audit_data.get("checks", [])
    explanations = {e["check"]: e for e in order.report.get("explanations", [])}
    categories = summarise_checks(checks)
    for cat in categories:
        for c in cat["checks"]:
            c["explanation"] = explanations.get(c["name"], {})
    return render(request, "audit/report.html", {
        "order": order, "d": order.audit_data, "plan": order.report, "categories": categories,
        "passed": sum(1 for c in checks if c["passed"]), "total_checks": len(checks),
    })
