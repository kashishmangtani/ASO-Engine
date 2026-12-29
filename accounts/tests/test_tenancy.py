"""Rule 8: a customer can never read another organisation's data."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.http import Http404
from django.test import TestCase

from accounts.models import Membership, Organisation
from accounts.tenancy import current_membership, get_scoped_or_404, organisation_ids, scoped

User = get_user_model()


class TenancyTests(TestCase):
    def setUp(self):
        self.org_a = Organisation.objects.create(name="Clinic A")
        self.org_b = Organisation.objects.create(name="Clinic B")
        self.alice = User.objects.create_user("alice@a.example", "pw-alice-123456")
        self.bob = User.objects.create_user("bob@b.example", "pw-bob-1234567")
        Membership.objects.create(user=self.alice, organisation=self.org_a, role=Membership.Role.OWNER)
        Membership.objects.create(user=self.bob, organisation=self.org_b, role=Membership.Role.OWNER)

    def test_scoped_returns_only_own_organisation(self):
        self.assertEqual(list(scoped(Organisation.objects.all(), self.alice)), [self.org_a])
        self.assertEqual(list(scoped(Membership.objects.all(), self.bob).values_list("user", flat=True)), [self.bob.pk])

    def test_other_organisations_rows_are_404_not_403(self):
        self.assertEqual(get_scoped_or_404(Organisation.objects.all(), self.alice, pk=self.org_a.pk), self.org_a)
        with self.assertRaises(Http404):
            get_scoped_or_404(Organisation.objects.all(), self.alice, pk=self.org_b.pk)

    def test_anonymous_and_unattached_users_see_nothing(self):
        loner = User.objects.create_user("loner@example.com", "pw-loner-123456")
        for user in (AnonymousUser(), loner):
            self.assertEqual(organisation_ids(user), [])
            self.assertFalse(scoped(Organisation.objects.all(), user).exists())
        self.assertIsNone(current_membership(AnonymousUser()))

    def test_dashboard_shows_only_your_organisation(self):
        from allauth.account.models import EmailAddress
        EmailAddress.objects.create(user=self.alice, email=self.alice.email, primary=True, verified=True)
        self.client.force_login(self.alice)
        page = self.client.get("/app/", secure=True).content.decode()
        self.assertIn("Clinic A", page)
        self.assertNotIn("Clinic B", page)

    def test_emails_are_unique_ignoring_case(self):
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create(email="ALICE@a.example")
        self.assertEqual(User.objects.get(email="alice@a.example"), self.alice)
