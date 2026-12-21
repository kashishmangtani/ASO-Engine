"""Our pages around allauth: the CAPTCHA gate on public forms, the dashboard and the account page."""
from functools import wraps

from allauth.account import views as account_views
from allauth.mfa.utils import is_mfa_enabled
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET
from django_ratelimit.core import is_ratelimited

from core.security import client_ip, verify_turnstile

from .models import ServiceProfile
from .tenancy import current_membership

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
