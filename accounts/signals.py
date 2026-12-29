"""Write security events to the audit log (rule 12). Never log passwords, codes or tokens."""
import ipaddress
import logging
import time

from allauth.account import signals as account_signals
from allauth.mfa import signals as mfa_signals
from django.contrib.auth import signals as auth_signals
from django.dispatch import receiver

from core.models import AuditLog

log = logging.getLogger("topnotch.audit")
AUTH_AT = "auth_at"  # session key: when this session signed in (used for the staff 12-hour limit)


def _ip(request):
    raw = (request.META.get("REMOTE_ADDR", "") if request else "") or ""
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        return None


def record(action: str, request=None, user=None, **detail) -> None:
    actor_id = getattr(user, "pk", None)  # by id: allauth sometimes passes a lazy request.user
    try:
        AuditLog.objects.create(
            action=action[:64], actor_id=actor_id, ip=_ip(request),
            user_agent=(request.META.get("HTTP_USER_AGENT", "") if request else "")[:300],
            detail={k: (str(v)[:254] if v is not None else None) for k, v in detail.items()},
        )
    except Exception:  # an audit write must never break sign-in; it is logged for follow-up
        log.exception("audit log write failed for %s", action)


@receiver(auth_signals.user_logged_in)
def on_login(sender, request, user, **kwargs):
    if request is not None and hasattr(request, "session"):
        request.session[AUTH_AT] = int(time.time())
    record("login", request, user)


@receiver(auth_signals.user_logged_out)
def on_logout(sender, request, user, **kwargs):
    record("logout", request, user)


@receiver(auth_signals.user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    # Django masks secrets in `credentials`; we keep only the email that was tried.
    record("login_failed", request, None, email=(credentials.get("email") or credentials.get("username") or "").lower())


@receiver(account_signals.user_signed_up)
def on_signup(sender, request, user, **kwargs):
    record("signup", request, user)


@receiver(account_signals.password_changed)
def on_password_changed(sender, request, user, **kwargs):
    record("password_changed", request, user)


@receiver(account_signals.password_set)
def on_password_set(sender, request, user, **kwargs):
    record("password_set", request, user)


@receiver(account_signals.password_reset)
def on_password_reset(sender, request, user, **kwargs):
    record("password_reset", request, user)


@receiver(account_signals.email_changed)
def on_email_changed(sender, request, user, from_email_address, to_email_address, **kwargs):
    record("email_changed", request, user,
           old=getattr(from_email_address, "email", None), new=getattr(to_email_address, "email", None))


@receiver(account_signals.email_confirmed)
def on_email_confirmed(sender, request, email_address, **kwargs):
    record("email_confirmed", request, email_address.user, email=email_address.email)


@receiver(mfa_signals.authenticator_added)
def on_mfa_added(sender, request, user, authenticator, **kwargs):
    record("2fa_added", request, user, type=authenticator.type)


@receiver(mfa_signals.authenticator_removed)
def on_mfa_removed(sender, request, user, authenticator, **kwargs):
    record("2fa_removed", request, user, type=authenticator.type)


@receiver(mfa_signals.authenticator_reset)
def on_mfa_reset(sender, request, user, authenticator, **kwargs):
    record("2fa_recovery_codes_regenerated", request, user, type=authenticator.type)


@receiver(account_signals.login_code_rejected)
def on_login_code_rejected(sender, request, user, last_attempt=False, **kwargs):
    record("login_code_rejected", request, user, last_attempt=last_attempt)


@receiver(account_signals.password_reset_code_rejected)
def on_reset_code_rejected(sender, request, user, last_attempt=False, **kwargs):
    record("password_reset_code_rejected", request, user, last_attempt=last_attempt)


@receiver(mfa_signals.authentication_failed)
def on_mfa_failed(sender, request, user, authenticator=None, reauthentication=False, **kwargs):
    record("2fa_failed", request, user, type=getattr(authenticator, "type", None), reauthentication=reauthentication)
