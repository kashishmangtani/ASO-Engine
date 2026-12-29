"""Every private route x every kind of visitor (checklist items 3 and 20).

- Signed out: test_routes.py (every private route redirects to sign-in).
- Another customer: AnotherCustomerMatrixTests below.
- The owner: OwnerMatrixTests below, driven by the OWNER table, which must list every private route.

Every private route, called by ANOTHER customer, shows and changes nothing of yours.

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


# What the signed-in owner gets from a plain GET of each private route: (status, text that must appear, or None).
# Adding a private route fails test_every_private_route_is_in_the_owner_table until it is listed here.
OWNER = {
    "dashboard": (200, "Alpha Marker Clinic"),
    "service_setup": (200, "Alpha Marker Clinic"),
    "account_overview": (200, "Alpha Marker Clinic"),
    "checkout": (302, None),                      # no plan chosen: back to pricing
    "billing": (200, None),
    "billing_cancel": (405, None),                # POST only
    "account_data": (200, None),
    "account_data_export": (405, None),           # POST only
    "account_delete": (405, None),                # POST only
    "account_email": (200, "alice-marker@a.example"),
    "account_change_password": (200, None),
    "account_set_password": (302, None),          # she already has a password: to "change password"
    "account_reauthenticate": (200, None),
    "account_request_reauthentication_code": (200, None),
    "account_confirm_reauthentication_code": (302, None),   # no code requested yet
    "mfa_index": (200, None),
    "mfa_reauthenticate": (302, None),
    "mfa_activate_totp": (200, None),
    "mfa_deactivate_totp": (404, None),           # no authenticator app set up
    "mfa_view_recovery_codes": (404, None),       # no codes yet
    "mfa_generate_recovery_codes": (200, None),
    "mfa_download_recovery_codes": (404, None),
    "staff_overview": (404, None),                # staff: core/tests/test_staff_admin.py
    "staff_customers": (404, None),
    "staff_orders": (404, None),
    "staff_leads": (404, None),
    "staff_security": (404, None),
    "staff_settings": (404, None),
    "staff_ai_spend": (404, None),                # customers never see staff pages (staff: core/tests/test_ai_spend.py)
    "staff_funnel": (404, None),                  # customers never see staff pages (staff: core/tests/test_funnel.py)
    "staff_calls": (404, None),                   # staff: core/tests/test_calls.py
    "staff_call_outcome": (405, None),            # POST only; customers get 404 (core/tests/test_calls.py)
    "staff_call_scan": (405, None),
    "staff_call_follow_up": (405, None),
}


class OwnerMatrixTests(AnotherCustomerMatrixTests):
    """Alice, signed in, on her own pages: each answers as the table says and shows her own details."""

    def setUp(self):
        super().setUp()
        EmailAddress.objects.create(user=self.alice, email=self.alice.email, primary=True, verified=True)
        self.client.logout()
        self.client.force_login(self.alice)
        self.assertEqual(self.client.post("/account/reauthenticate/", {"password": "pw-alice-matrix-123456"},
                                          secure=True).status_code, 302)

    def test_every_private_route_is_in_the_owner_table(self):
        names = {name for name, _ in self.private_routes()}
        self.assertEqual(sorted(names - OWNER.keys()), [], "add these routes to OWNER")
        self.assertEqual(sorted(OWNER.keys() - names), [], "these OWNER entries no longer exist")

    def test_owner_gets_what_the_table_says(self):
        for name, route in self.private_routes():
            status, text = OWNER[name]
            response = self.client.get(route, secure=True)
            self.assertEqual(response.status_code, status, f"GET {name}")
            if response.status_code == 302:
                self.assertFalse(response["Location"].startswith("/account/login/"), f"{name} signed her out")
            if text:
                self.assertIn(text, response.content.decode(), f"{name} should show {text!r}")

    # The other-customer tests don't apply to the owner.
    test_every_private_page_shows_bob_nothing_of_alice = None
    test_every_private_action_changes_nothing_of_alice = None
