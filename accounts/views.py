"""Our pages around allauth: the CAPTCHA gate on public forms, the dashboard and the account page."""
import json
from functools import wraps

from allauth.account import views as account_views
from allauth.account.decorators import reauthentication_required
from allauth.mfa.utils import is_mfa_enabled
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django_ratelimit.core import is_ratelimited

from core.security import client_ip, verify_turnstile

from .models import ServiceProfile
from .signals import record
from .tenancy import current_membership, organisation_ids

HUMAN_CHECK_FAILED = "Please complete the verification and try again."
RATE_LIMITED = "Too many attempts. Please wait a few minutes and try again."


def human_checked(view):
    """Rule 11: Turnstile + honeypot on every public account form, checked before allauth sees it.

    A failed check never reaches allauth, so a bot can't create accounts, send emails or try
    passwords. The person gets a fixed message (rule 3: nothing they typed is reflected).
    """
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.method == "POST":
            if is_ratelimited(request, group="account-forms", key="ip", rate="30/m", method="POST", increment=True):
                messages.error(request, RATE_LIMITED)
                return redirect(request.get_full_path())
            bot = bool((request.POST.get("company_url") or "").strip())
            if bot or not verify_turnstile(request.POST.get("cf-turnstile-response", ""), client_ip(request)):
                messages.error(request, HUMAN_CHECK_FAILED)
                return redirect(request.get_full_path())
        return view(request, *args, **kwargs)
    return wrapped


login = human_checked(account_views.login)
signup = human_checked(account_views.signup)
password_reset = human_checked(account_views.password_reset)
request_login_code = human_checked(account_views.request_login_code)


@require_GET
@login_required
def dashboard(request):
    from billing.models import Subscription, live_subscription   # billing depends on accounts
    from core.models import Order
    from core.pricing import PLANS_BY_KEY

    membership = current_membership(request.user)
    org = membership.organisation if membership else None
    live = live_subscription(org)
    paid_audit = bool(org and org.orders.filter(product=Order.Product.SEARCH_AUDIT, status=Order.Status.PAID).exists())
    has_profile = bool(org and ServiceProfile.objects.filter(organisation=org).exists())
    awaiting = bool(org and not live and org.subscriptions.filter(
        status=Subscription.Status.CREATED, checkout_expires_at__gt=timezone.now()).exists())
    return render(request, "app/dashboard.html", {
        "membership": membership, "live": live, "live_plan": PLANS_BY_KEY.get(live.plan_key) if live else None,
        "paid_audit": paid_audit, "awaiting": awaiting, "needs_setup": bool((live or paid_audit) and not has_profile),
    })


@require_GET
@login_required
def account_overview(request):
    return render(request, "account/overview.html", {
        "membership": current_membership(request.user),
        "mfa_enabled": is_mfa_enabled(request.user),
    })


# ------------------------------------------------------------------ your data (India's DPDP Act 2023)
# Customers can download everything we hold about them and close their account themselves.
# Both need the password (or a code) again in the last 10 minutes, are rate limited and are audited.
EXPORT_RATE, DELETE_RATE = "5/h", "5/h"
DELETE_CONFIRMATION = "DELETE"


def _user_key(group, request):
    return str(request.user.pk)


@require_GET
@login_required
def account_data(request):
    return render(request, "account/data.html", {"confirmation": DELETE_CONFIRMATION,
                                                 "blocker": _deletion_blocker(request.user)})


@login_required          # first, so signed-out visitors are sent to sign in (rule 2)
@require_POST
@reauthentication_required
def account_data_export(request):
    if is_ratelimited(request, group="account-export", key=_user_key, rate=EXPORT_RATE, method="POST", increment=True):
        messages.error(request, RATE_LIMITED)
        return redirect("account_data")
    record("data_exported", request, request.user)
    body = json.dumps(_export(request.user), indent=2, ensure_ascii=False, default=str)
    response = HttpResponse(body, content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="my-data-{timezone.now():%Y-%m-%d}.json"'
    return response


def _export(user) -> dict:
    """Everything we hold about the user. Row-level security limits it to their own organisations."""
    from allauth.account.models import EmailAddress
    from allauth.mfa.models import Authenticator
    from billing.models import Subscription, SubscriptionCharge
    from core.models import AuditLog, Order

    from .models import Membership

    def rows(queryset, *fields):
        return [dict(zip(fields, values)) for values in queryset.values_list(*fields)]

    org_ids = organisation_ids(user)
    return {
        "exported_at": timezone.now().isoformat(),
        "account": {"email": user.email, "name": user.name, "joined": user.date_joined,
                    "last_sign_in": user.last_login},
        "email_addresses": rows(EmailAddress.objects.filter(user=user), "email", "verified", "primary"),
        "two_factor": sorted(Authenticator.objects.filter(user=user).values_list("type", flat=True)),
        "organisations": rows(Membership.objects.filter(user=user), "organisation__name", "role", "created_at"),
        "service_profiles": rows(ServiceProfile.objects.filter(organisation_id__in=org_ids),
                                 "organisation__name", "brand_name", "other_names", "website", "industry",
                                 "competitors", "locations", "created_at", "updated_at"),
        "orders": rows(Order.objects.filter(organisation_id__in=org_ids), "reference", "product", "email",
                       "website", "currency", "amount", "status", "created_at", "paid_at"),
        "subscriptions": rows(Subscription.objects.filter(organisation_id__in=org_ids), "plan_key", "period",
                              "currency", "amount", "status", "current_end", "created_at"),
        "subscription_payments": rows(SubscriptionCharge.objects.filter(subscription__organisation_id__in=org_ids),
                                      "razorpay_payment_id", "amount", "currency", "paid_at"),
        "security_log": rows(AuditLog.objects.filter(actor=user)[:1000], "created_at", "action", "ip", "user_agent"),
    }


def _deletion_blocker(user) -> str:
    """Why the account can't be closed yet, or "" if it can."""
    from billing.models import live_subscription

    from .models import Membership
    for membership in Membership.objects.filter(user=user, role=Membership.Role.OWNER).select_related("organisation"):
        org = membership.organisation
        if live_subscription(org):
            return "Your company has an active plan. Cancel it on the Billing page first; you can close your account once it has ended."
        if org.memberships.exclude(user=user).exists():
            return "Other people use your company's account. Email us to make one of them the owner first."
    return ""


@login_required          # first, so signed-out visitors are sent to sign in (rule 2)
@require_POST
@reauthentication_required
def account_delete(request):
    if is_ratelimited(request, group="account-delete", key=_user_key, rate=DELETE_RATE, method="POST", increment=True):
        messages.error(request, RATE_LIMITED)
        return redirect("account_data")
    if (request.POST.get("confirm") or "").strip() != DELETE_CONFIRMATION:
        messages.error(request, f"Type {DELETE_CONFIRMATION} to confirm.")
        return redirect("account_data")
    blocker = _deletion_blocker(request.user)
    if blocker:
        messages.error(request, blocker)
        return redirect("account_data")
    user = request.user
    record("account_deleted", request, user)
    _close_account(user)
    logout(request)
    messages.success(request, "Your account is closed and your personal details are deleted.")
    return redirect("/")


def _close_account(user) -> None:
    """Delete personal data; keep billing records, which tax law requires us to keep.

    Organisations the user owns alone lose their service profile and name; their orders and
    subscriptions stay (without the person's details) for the accounts.
    """
    from allauth.account.models import EmailAddress
    from allauth.mfa.models import Authenticator
    from django.contrib.sessions.models import Session

    from .models import Membership
    with transaction.atomic():
        for membership in Membership.objects.filter(user=user).select_related("organisation"):
            org = membership.organisation
            if membership.role == Membership.Role.OWNER:
                ServiceProfile.objects.filter(organisation=org).delete()
                org.name = f"Closed account {org.pk}"
                org.save(update_fields=["name"])
            membership.delete()
        EmailAddress.objects.filter(user=user).delete()
        Authenticator.objects.filter(user=user).delete()
        user.email = f"deleted-{user.pk}@deleted.invalid"
        user.name = ""
        user.is_active = False
        user.set_unusable_password()
        user.save()
        for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
            if session.get_decoded().get("_auth_user_id") == str(user.pk):
                session.delete()
