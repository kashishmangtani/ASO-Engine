"""Find and erase a person's data: the account-deletion half of India's DPDP Act 2023 and GDPR.

Billing records stay (tax law), but without the person's email. Everything else that names them is
deleted or blanked. `accounts/tests/test_data_rights.py` searches every table afterwards to prove it.
"""
import csv
import io
import json
import logging
import zipfile

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .rls import system_access

log = logging.getLogger(__name__)

# AuditLog.detail keys that can hold an email address (accounts/signals.py).
EMAIL_DETAIL_KEYS = ("email", "old", "new")


def placeholder_email(user) -> str:
    return f"deleted-{user.pk}@deleted.invalid"


def addresses(user) -> set[str]:
    """Every address proven to be this person's: verified ones, plus any they changed away from."""
    from allauth.account.models import EmailAddress

    from core.models import AuditLog

    found = {user.email}
    found |= set(EmailAddress.objects.filter(user=user, verified=True).values_list("email", flat=True))
    for detail in AuditLog.objects.filter(actor=user, action="email_changed").values_list("detail", flat=True):
        found |= {detail.get(key) for key in ("old", "new")}
    return {email.strip().lower() for email in found if email and not email.endswith("@deleted.invalid")}


def orders_by_email(emails: set[str]):
    """Orders bought with these addresses, in any organisation or none (self-serve audits)."""
    from core.models import Order

    if not emails:
        return Order.objects.none()
    with system_access("personal data: orders bought with the person's own verified email"):
        return list(Order.objects.filter(_any_of("email", emails)).order_by("-created_at"))


def leads_by_email(emails: set[str]):
    from core.models import Lead

    if not emails:
        return Lead.objects.none()
    return Lead.objects.filter(_any_of("email", emails))


def calls_by_email(emails: set[str]):
    from core.models import DiscoveryCall

    if not emails:
        return DiscoveryCall.objects.none()
    return DiscoveryCall.objects.filter(_any_of("email", emails))


def export(user, org_ids, owned_org_ids=None) -> dict:
    """Everything we hold about the person: their account, their companies' records (row-level
    security limits these to their own organisations) and anything bought or sent with their email.

    A company's orders, subscriptions and payments are included only for the companies the person owns
    (`owned_org_ids`); members see their company's service details and their own purchases."""
    from allauth.account.models import EmailAddress
    from allauth.mfa.models import Authenticator

    from billing.models import Subscription, SubscriptionCharge
    from core.models import AuditLog, Order

    from .models import Membership, ServiceProfile

    def rows(queryset, *fields):
        return [dict(zip(fields, values, strict=True)) for values in queryset.values_list(*fields)]

    emails = addresses(user)
    owned = list(org_ids) if owned_org_ids is None else [pk for pk in owned_org_ids if pk in org_ids]
    orders = {order.pk: order for order in Order.objects.filter(organisation_id__in=owned)}
    orders.update({order.pk: order for order in orders_by_email(emails)})
    order_fields = ("reference", "product", "email", "website", "currency", "amount", "status", "created_at",
                    "paid_at", "report_status", "audit_data", "report")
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
        "orders": [{field: getattr(order, field) for field in order_fields}
                   for order in sorted(orders.values(), key=lambda o: o.created_at, reverse=True)],
        "subscriptions": rows(Subscription.objects.filter(organisation_id__in=owned), "plan_key", "period",
                              "currency", "amount", "status", "current_end", "created_at"),
        "subscription_payments": rows(SubscriptionCharge.objects.filter(subscription__organisation_id__in=owned),
                                      "razorpay_payment_id", "amount", "currency", "paid_at"),
        "free_checks_and_messages": rows(leads_by_email(emails), "source", "name", "email", "website", "message",
                                         "score", "audit_data", "created_at"),
        "discovery_calls": rows(calls_by_email(emails), "start_at", "status", "name", "email", "website",
                                "business_type", "notes", "outcome", "created_at"),
        "security_log": rows(AuditLog.objects.filter(actor=user)[:1000], "created_at", "action", "ip", "user_agent"),
    }


def csv_zip(data: dict) -> bytes:
    """The export as a zip of CSV files, one per section, for opening in a spreadsheet."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for section, value in data.items():
            if section == "exported_at":
                continue
            if isinstance(value, dict):
                value = [value]
            elif value and not isinstance(value[0], dict):
                value = [{"value": item} for item in value]
            out = io.StringIO()
            columns = list(value[0]) if value else ["(none)"]
            writer = csv.DictWriter(out, fieldnames=columns)
            writer.writeheader()
            for row in value:
                writer.writerow({key: _cell(item) for key, item in row.items()})
            archive.writestr(f"{section}.csv", "\ufeff" + out.getvalue())   # BOM so Excel reads UTF-8
    return buffer.getvalue()


def _cell(value) -> str:
    """One CSV cell. Text that a spreadsheet would run as a formula gets a leading apostrophe."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, default=str)
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def close_account(user) -> None:
    """Delete personal data; keep billing records, which tax law requires us to keep.

    Organisations the user owns alone lose their service profile and name; their orders and
    subscriptions stay (without the person's details) for the accounts.
    """
    from allauth.account.models import EmailAddress
    from allauth.mfa.models import Authenticator
    from django.contrib.sessions.models import Session

    from core.models import Order

    from .models import Membership, ServiceProfile

    emails = addresses(user)
    farewell_to = user.email
    with transaction.atomic():
        for membership in Membership.objects.filter(user=user).select_related("organisation"):
            org = membership.organisation
            if membership.role == Membership.Role.OWNER:
                ServiceProfile.objects.filter(organisation=org).delete()
                org.name = f"Closed account {org.pk}"
                org.save(update_fields=["name"])
            membership.delete()

        order_ids = [order.pk for order in orders_by_email(emails)]
        with system_access("personal data: orders bought with the person's own verified email"):
            Order.objects.filter(pk__in=order_ids).update(email=placeholder_email(user))
        leads_by_email(emails).delete()
        calls_by_email(emails).delete()
        _scrub_security_log(user, emails)

        EmailAddress.objects.filter(user=user).delete()
        Authenticator.objects.filter(user=user).delete()
        user.email = placeholder_email(user)
        user.name = ""
        user.is_active = False
        user.set_unusable_password()
        user.save()
        for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
            if session.get_decoded().get("_auth_user_id") == str(user.pk):
                session.delete()
        transaction.on_commit(lambda: _send_farewell(farewell_to))
        # Outside the database on purpose: after a backup restore, this line is how closures made since that
        # backup are found and run again (docs/runbooks/restore.md). The user ID only, never an email.
        transaction.on_commit(lambda: log.info("account closed: user_id=%s", user.pk))


def _scrub_security_log(user, emails: set[str]) -> None:
    """Keep what happened and when; drop the IP address, browser and any email address."""
    from core.models import AuditLog

    entries = AuditLog.objects.filter(actor=user)
    failed = AuditLog.objects.filter(_any_of("detail__email", emails), actor__isnull=True) if emails else []
    for entry in [*entries, *failed]:
        entry.ip = None
        entry.user_agent = ""
        entry.detail = {k: v for k, v in entry.detail.items() if k not in EMAIL_DETAIL_KEYS}
        entry.save(update_fields=["ip", "user_agent", "detail"])


def _send_farewell(address: str) -> None:
    body = (
        "Your account is closed and your personal details have been deleted.\n\n"
        "We keep payment records without your name or email, because tax law requires it.\n\n"
        "If you did not ask for this, reply to this email straight away.\n\n"
        f"{settings.AGENCY_NAME}\n"
    )
    try:
        send_mail("Your account is closed", body, None, [address])
    except Exception as e:  # noqa: BLE001 (the account is already closed; the email is a courtesy)
        log.error("Could not send the account-closed email: %s", type(e).__name__)


def _any_of(field: str, emails: set[str]) -> Q:
    """field matches any of the addresses, ignoring case."""
    query = Q()
    for email in emails:
        query |= Q(**{f"{field}__iexact": email})
    return query
