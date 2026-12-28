"""The one place customer queries are scoped to the signed-in user's organisations (rule 8).

Every view that reads customer data must go through `scoped()` or `get_scoped_or_404()`;
tests in accounts/tests/test_tenancy.py try to read another organisation's data.
"""
from django.http import Http404

from .models import Membership, Organisation


def organisation_ids(user) -> list[int]:
    if not getattr(user, "is_authenticated", False):
        return []
    return list(Membership.objects.filter(user=user).values_list("organisation_id", flat=True))


def owned_organisation_ids(user) -> list[int]:
    """The organisations the user owns. Billing records are for owners only (docs/access-inventory.md)."""
    if not getattr(user, "is_authenticated", False):
        return []
    return list(Membership.objects.filter(user=user, role=Membership.Role.OWNER)
                .values_list("organisation_id", flat=True))


def scoped(queryset, user, field: str = "organisation"):
    """Filter any queryset down to rows owned by the user's organisations."""
    lookup = "pk__in" if queryset.model is Organisation else f"{field}__in"
    return queryset.filter(**{lookup: organisation_ids(user)})


def get_scoped_or_404(queryset, user, field: str = "organisation", **lookup):
    """Fetch one row; another organisation's row is a 404, never a 403 (don't reveal it exists)."""
    try:
        return scoped(queryset, user, field).get(**lookup)
    except queryset.model.DoesNotExist:
        raise Http404 from None


def current_membership(user):
    if not getattr(user, "is_authenticated", False):
        return None
    return Membership.objects.select_related("organisation").filter(user=user).order_by("created_at").first()
