"""Checkout, billing and setup for the done-for-you plans and the AI Search Audit.

Security notes (rules 2, 3, 4, 8, 12, 19):
- Every view requires a signed-in user and acts only on that user's organisation.
- Only an organisation's owner can buy or cancel.
- Prices come from core.pricing on the server; the browser chooses only whitelisted plan, period and currency.
- Subscription status changes only in the signed webhook (billing.webhooks), never here.
"""
import logging
from datetime import UTC, datetime

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import Membership, ServiceProfile
from accounts.signals import record
from accounts.tenancy import current_membership
from core import funnel, pricing, razorpay
from core.models import Order
from core.ratelimits import limit

from . import razorpay_subs
from .forms import AUDIT, CheckoutForm, SetupForm
from .models import RazorpayPlan, Subscription, live_subscription

log = logging.getLogger("topnotch.payments")

CHECKOUT_ERRORS = {
    "invalid": "Something in that form wasn't right. Please check and try again.",
    "terms": "Please accept the Terms and Refund policy to continue.",
    "payment": "We couldn't start the payment just now. Nothing was charged. Please try again in a few minutes.",
}


def _owner_membership(request):
    """The signed-in user's membership if they own the organisation, else None (with a message)."""
    membership = current_membership(request.user)
    if membership is None:
        messages.error(request, "Your account isn't linked to a company yet. Please contact us.")
        return None
    if membership.role != Membership.Role.OWNER:
        messages.error(request, "Only the account owner can change billing.")
        return None
    return membership


def _offer(plan: str, period: str, currency: str) -> dict:
    """Everything the checkout page shows for one choice, priced on the server."""
    if plan == AUDIT:
        card = pricing.search_audit_card(currency)
        return {"plan": AUDIT, "period": "", "name": card["name"], "includes": card["includes"],
                "price": pricing.search_audit_price(currency), "billing": "One-off payment"}
    p = pricing.PLANS_BY_KEY[plan]
    months = pricing.PERIOD_MONTHS[period]
    billing = {1: "Billed every month", 6: "Billed every 6 months", 12: "Billed every year"}[months]
    return {"plan": plan, "period": period, "name": p["name"], "includes": pricing.plan_includes(plan),
            "price": pricing.plan_cycle_price(plan, period, currency), "billing": billing,
            "period_label": next(x["label"] for x in pricing.PERIODS if x["key"] == period)}


@login_required
@require_http_methods(["GET", "POST"])
def checkout(request):
    if not settings.PAYMENTS_ENABLED:
        messages.info(request, "Online payment isn't open yet. Tell us which plan you'd like and we'll set it up with you.")
        return redirect("/?where=contact#contact")
    membership = _owner_membership(request)
    if membership is None:
        return redirect("dashboard")
    org = membership.organisation
    source = request.POST if request.method == "POST" else request.GET
    plan, period = source.get("plan", ""), source.get("period", "monthly")
    if plan not in dict(CheckoutForm.base_fields["plan"].choices) or (
            plan != AUDIT and period not in pricing.PERIOD_MONTHS):
        return redirect("/#pricing")
    if plan != AUDIT and live_subscription(org):
        messages.info(request, "You already have a plan. You can manage it here.")
        return redirect("billing")

    if request.method == "GET":
        currency, _ = pricing.resolve_currency(request)
        return render(request, "billing/checkout.html", {
            "offer": _offer(plan, period, currency), "currency": currency, "currencies": pricing.CURRENCIES,
            "offers": {c: _offer(plan, period, c) for c in pricing.CURRENCIES},
            "error": CHECKOUT_ERRORS.get(request.GET.get("error", ""), ""),
        })

    form = CheckoutForm(request.POST)
    back = f"{reverse('checkout')}?plan={plan}&period={period}"
    if not form.is_valid():
        code = "terms" if list(form.errors) == ["terms"] else "invalid"
        return redirect(f"{back}&error={code}")
    if limited := limit(request, "checkout", "10/h", key="user"):
        return limited
    currency = form.cleaned_data["currency"]
    if plan == AUDIT:
        return _start_audit(request, org, currency, back)
    return _start_subscription(request, org, plan, period, currency, back)


def _start_audit(request, org, currency: str, back: str):
    price = pricing.search_audit_price(currency)
    order = Order.objects.create(
        product=Order.Product.SEARCH_AUDIT, organisation=org, email=request.user.email,
        currency=currency, amount=price["total"], gst_amount=price["gst"],
    )
    funnel.record("checkout_started", product=order.product, currency=currency)
    callback = request.build_absolute_uri(reverse("audit_callback"))
    try:
        link_id, url = razorpay.create_payment_link(order, callback, f"AI Search Audit ({order.reference})")
    except razorpay.PaymentLinkError as e:
        log.error("Payment link for %s failed: %s", order.reference, e)
        return redirect(f"{back}&error=payment")
    order.razorpay_link_id, order.razorpay_link_url = link_id, url
    order.save(update_fields=["razorpay_link_id", "razorpay_link_url"])
    record("checkout_started", request, request.user, product="search_audit", order=order.reference)
    return redirect("audit_pay", token=order.token)


def _start_subscription(request, org, plan: str, period: str, currency: str, back: str):
    price = pricing.plan_cycle_price(plan, period, currency)
    rp_plan = RazorpayPlan.objects.filter(plan_key=plan, period=period, currency=currency,
                                          amount=price["total"]).first()
    if rp_plan is None:
        log.error("No Razorpay plan for %s/%s/%s at %s: run sync_razorpay_plans", plan, period, currency, price["total"])
        return redirect(f"{back}&error=payment")
    sub = Subscription.objects.create(organisation=org, created_by=request.user, plan_key=plan, period=period,
                                      currency=currency, amount=price["total"], razorpay_plan=rp_plan)
    funnel.record("checkout_started", product=plan, currency=currency)
    try:
        sub_id, url, expires = razorpay_subs.create_subscription(
            rp_plan.razorpay_plan_id, period, {"organisation": org.pk, "subscription": sub.pk})
    except razorpay_subs.RazorpayError as e:
        log.error("Subscription %s failed: %s", sub.pk, e)
        sub.status = Subscription.Status.EXPIRED
        sub.save(update_fields=["status"])
        return redirect(f"{back}&error=payment")
    sub.razorpay_subscription_id, sub.short_url = sub_id, url
    sub.checkout_expires_at = datetime.fromtimestamp(expires, tz=UTC)
    sub.save(update_fields=["razorpay_subscription_id", "short_url", "checkout_expires_at"])
    record("checkout_started", request, request.user, product=plan, period=period, currency=currency)
    return redirect("billing")


@login_required
@require_http_methods(["GET"])
def billing(request):
    membership = current_membership(request.user)
    org = membership.organisation if membership else None
    subs = list(org.subscriptions.all()[:10]) if org else []
    live = next((s for s in subs if s.is_live), None)
    now = timezone.now()
    awaiting = next((s for s in subs if s.status == Subscription.Status.CREATED and s.short_url
                     and s.checkout_expires_at and s.checkout_expires_at > now), None)
    charges = [{"date": c.paid_at, "amount": pricing.format_money(c.amount, c.currency), "id": c.razorpay_payment_id}
               for s in subs for c in s.charges.all()[:24]]
    audits = [{"date": o.paid_at, "amount": pricing.format_money(o.amount, o.currency), "ref": o.reference}
              for o in (org.orders.filter(status=Order.Status.PAID) if org else [])]
    return render(request, "account/billing.html", {
        "membership": membership, "live": live, "awaiting": None if live else awaiting,
        "live_plan": pricing.PLANS_BY_KEY.get(live.plan_key) if live else None,
        "live_amount": pricing.format_money(live.amount, live.currency) if live else "",
        "periods": {p["key"]: p["label"] for p in pricing.PERIODS},
        "charges": charges, "audits": audits,
        "is_owner": bool(membership and membership.role == Membership.Role.OWNER),
    })


@login_required
@require_POST
def cancel(request):
    membership = _owner_membership(request)
    if membership is None:
        return redirect("billing")
    if limited := limit(request, "billing-cancel", "5/h", key="user"):
        return limited
    with transaction.atomic():
        sub = (Subscription.objects.select_for_update()
               .filter(organisation=membership.organisation, status__in=Subscription.LIVE).first())
        if sub is None or sub.cancel_at_period_end:
            return redirect("billing")
        try:
            razorpay_subs.cancel_at_cycle_end(sub.razorpay_subscription_id or "")
        except razorpay_subs.RazorpayError as e:
            log.error("Cancel of subscription %s failed: %s", sub.pk, e)
            messages.error(request, "We couldn't cancel just now. Please try again in a few minutes, or contact us.")
            return redirect("billing")
        sub.cancel_at_period_end = True
        sub.save(update_fields=["cancel_at_period_end"])
    record("subscription_cancel_requested", request, request.user, plan=sub.plan_key)
    messages.success(request, "Your plan won't renew. It stays on until the end of the period you've paid for.")
    return redirect("billing")


def _eligible_for_setup(org) -> bool:
    return bool(org and (live_subscription(org) or org.orders.filter(
        product=Order.Product.SEARCH_AUDIT, status=Order.Status.PAID).exists()))


@login_required
@require_http_methods(["GET", "POST"])
def setup(request):
    membership = current_membership(request.user)
    org = membership.organisation if membership else None
    if not _eligible_for_setup(org):
        messages.info(request, "Setup opens once you've chosen a plan or booked the AI Search Audit.")
        return redirect("/#pricing")
    profile = ServiceProfile.objects.filter(organisation=org).first()
    form = SetupForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        first_time = profile is None
        saved = form.save(commit=False)
        saved.organisation = org
        saved.save()
        record("service_setup_saved", request, request.user, first_time=first_time)
        if first_time:
            _tell_team(org, saved)
        messages.success(request, "Thanks. We've got everything we need to start.")
        return redirect("dashboard")
    return render(request, "app/setup.html", {"form": form, "membership": membership})


def _tell_team(org, profile) -> None:
    """Email the team that a new customer is ready. Plain text; a failure is logged, never shown."""
    sub = live_subscription(org)
    what = pricing.PLANS_BY_KEY[sub.plan_key]["name"] + " plan" if sub else "AI Search Audit"
    body = (f"{org.name} has finished setup for the {what}.\n\n"
            f"Business: {profile.brand_name}\nWebsite: {profile.website}\nIndustry: {profile.industry}\n"
            f"Locations: {profile.locations or '-'}\nCompetitors: {', '.join(profile.competitor_list()) or '-'}\n")
    if not sub:
        body += "\nBook their 45-minute growth-plan session.\n"
    try:
        send_mail(f"New customer ready: {org.name}", body, None, [settings.AGENCY_EMAIL])
    except Exception:   # noqa: BLE001 - mail must never break the customer's request
        log.exception("Could not email the team about organisation %s", org.pk)
