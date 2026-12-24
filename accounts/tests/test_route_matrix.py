"""Checklist item 3: every private route, called by ANOTHER customer, shows and changes nothing of yours.

Private pages are scoped to the signed-in person's organisation (no other organisation's IDs appear in any URL),
so "user A can never read, edit or delete user B's data" is tested by signing in as Bob, calling every private
route with GET and POST, and proving that Alice's details never appear and Alice's data is unchanged.
Signed-out visitors are covered by test_routes.py (every private route redirects to sign-in).
"""
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from accounts.models import Membership, Organisation, ServiceProfile
from accounts.tests.test_routes import PUBLIC, named_patterns
from billing.models import RazorpayPlan, Subscription
from core.models import Order

User = get_user_model()
BOB_PASSWORD = "pw-bob-matrix-1234567"  # gitleaks:allow (made-up test password)
ALICE_MARKERS = ("Alpha Marker Clinic", "alpha-marker.example", "alice-marker@a.example", "sub_ALICEMARKER01")


class AnotherCustomerMatrixTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org_a = Organisation.objects.create(name="Alpha Marker Clinic")
        self.alice = User.objects.create_user("alice-marker@a.example", "pw-alice-matrix-123456")  # gitleaks:allow
        Membership.objects.create(user=self.alice, organisation=self.org_a, role=Membership.Role.OWNER)
        ServiceProfile.objects.create(organisation=self.org_a, brand_name="Alpha Marker Clinic",
                                      website="alpha-marker.example", industry="Dermatology")
        self.order = Order.objects.create(organisation=self.org_a, email="alice-marker@a.example", currency="USD",
                                          amount=7999, status=Order.Status.PAID)
        plan = RazorpayPlan.objects.create(plan_key="starter", period="monthly", currency="USD", amount=1499,
                                           razorpay_plan_id="plan_ALICEMARKER01")
        self.subscription = Subscription.objects.create(
            organisation=self.org_a, plan_key="starter", period="monthly", currency="USD", amount=1499,
            razorpay_plan=plan, razorpay_subscription_id="sub_ALICEMARKER01", status=Subscription.Status.ACTIVE)

        org_b = Organisation.objects.create(name="Bravo Clinic")
        self.bob = User.objects.create_user("bob@b.example", BOB_PASSWORD)
        EmailAddress.objects.create(user=self.bob, email=self.bob.email, primary=True, verified=True)
        Membership.objects.create(user=self.bob, organisation=org_b, role=Membership.Role.OWNER)
        self.client.force_login(self.bob)
        # Bob has just re-entered his password, so even the password-protected actions run for him.
        self.assertEqual(self.client.post("/account/reauthenticate/", {"password": BOB_PASSWORD},
                                          secure=True).status_code, 302)

    def private_routes(self):
        routes = [(name, "/" + route) for name, route in named_patterns() if name not in PUBLIC]
        self.assertTrue(routes)
        for name, route in routes:
            self.assertNotIn("<", route, f"{name}: a private route with an ID needs its own other-customer test")
        return routes

    def assertNothingOfAlice(self, response, label):
        self.assertLess(response.status_code, 500, label)
        if response.get("Content-Disposition", "").startswith("attachment") or response.status_code == 200:
            body = response.content.decode("utf-8", "replace")
            for marker in ALICE_MARKERS:
                self.assertNotIn(marker, body, f"{label} shows Alice's {marker!r}")

    def test_every_private_page_shows_bob_nothing_of_alice(self):
        for name, route in self.private_routes():
            self.assertNothingOfAlice(self.client.get(route, secure=True), f"GET {name}")

    def test_every_private_action_changes_nothing_of_alice(self):
        for name, route in self.private_routes():
            self.assertNothingOfAlice(self.client.post(route, {}, secure=True), f"POST {name}")
        self.subscription.refresh_from_db()
        self.alice.refresh_from_db()
        self.org_a.refresh_from_db()
        self.assertEqual(self.subscription.status, Subscription.Status.ACTIVE)
        self.assertFalse(self.subscription.cancel_at_period_end)
        self.assertTrue(self.alice.is_active)
        self.assertEqual(self.alice.email, "alice-marker@a.example")
        self.assertEqual(self.org_a.name, "Alpha Marker Clinic")
        self.assertTrue(Membership.objects.filter(user=self.alice, organisation=self.org_a).exists())
        self.assertTrue(ServiceProfile.objects.filter(organisation=self.org_a).exists())
        self.assertTrue(Order.objects.filter(pk=self.order.pk, email="alice-marker@a.example").exists())
