"""docs/access-inventory.md lists every route and what each role may do; these tests keep it true."""
import json
import re
import time
from pathlib import Path

from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from accounts.models import Membership, Organisation
from accounts.signals import AUTH_AT
from accounts.tests.test_routes import PUBLIC, named_patterns
from billing.models import RazorpayPlan, Subscription
from core.models import Order

User = get_user_model()
DOC = Path(settings.BASE_DIR) / "docs" / "access-inventory.md"
ROW = re.compile(r"^\| `(?P<name>[a-z_]+)` \| (?P<path>[^|]+) \| (?P<methods>[^|]+) \| (?P<visitor>[^|]+) \| "
                 r"(?P<member>[^|]+) \| (?P<owner>[^|]+) \| (?P<staff>[^|]+) \|$")
MEMBER_PASSWORD = "pw-member-inventory-1234"  # gitleaks:allow (made-up test password)


def inventory() -> dict[str, dict]:
    rows = {}
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if match := ROW.match(line):
            assert match["name"] not in rows, f"{match['name']} is listed twice"
            rows[match["name"]] = {k: v.strip() for k, v in match.groupdict().items()}
    return rows


class InventoryDocTests(SimpleTestCase):
    def test_every_route_is_listed_once_and_nothing_else(self):
        routes = {name for name, _ in named_patterns()}
        listed = set(inventory())
        self.assertEqual(sorted(routes - listed), [], "add these routes to docs/access-inventory.md")
        self.assertEqual(sorted(listed - routes), [], "these routes no longer exist")

    def test_visitors_need_sign_in_exactly_for_private_routes(self):
        for name, row in inventory().items():
            self.assertEqual(row["visitor"] == "sign in", name not in PUBLIC, f"{name}: visitor column")

    def test_customers_never_reach_staff_pages(self):
        for name, row in inventory().items():
            if name.startswith("staff_"):
                self.assertEqual((row["member"], row["owner"], row["staff"]), ("404", "404", "yes"), name)
            else:
                self.assertNotEqual(row["member"], "404", name)

    def test_there_is_no_django_admin_site(self):
        self.assertNotIn("django.contrib.admin", settings.INSTALLED_APPS)
        self.assertFalse(any(route.startswith("admin") for _, route in named_patterns()))


class RolePrivilegeTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = Organisation.objects.create(name="Clinic A")
        self.owner = User.objects.create_user("owner@a.example", "pw-owner-inventory-1234")  # gitleaks:allow
        Membership.objects.create(user=self.owner, organisation=self.org, role=Membership.Role.OWNER)
        self.member = User.objects.create_user("member@a.example", MEMBER_PASSWORD)
        EmailAddress.objects.create(user=self.member, email=self.member.email, primary=True, verified=True)
        Membership.objects.create(user=self.member, organisation=self.org, role=Membership.Role.MEMBER)
        Order.objects.create(organisation=self.org, email="owner@a.example", currency="USD", amount=7999,
                             status=Order.Status.PAID)
        Order.objects.create(email="member@a.example", currency="USD", amount=7999, status=Order.Status.PAID)
        plan = RazorpayPlan.objects.create(plan_key="starter", period="monthly", currency="USD", amount=1499,
                                           razorpay_plan_id="plan_INVENTORY00001")
        Subscription.objects.create(organisation=self.org, plan_key="starter", period="monthly", currency="USD",
                                    amount=1499, razorpay_plan=plan, razorpay_subscription_id="sub_INVENTORY01",
                                    status=Subscription.Status.ACTIVE)

    def test_a_members_download_has_their_purchases_but_not_the_company_billing(self):
        self.client.force_login(self.member)
        self.assertEqual(self.client.post("/account/reauthenticate/", {"password": MEMBER_PASSWORD},
                                          secure=True).status_code, 302)
        response = self.client.post("/account/data/export/", secure=True)
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertEqual([o["email"] for o in data["orders"]], ["member@a.example"])
        self.assertEqual((data["subscriptions"], data["subscription_payments"]), ([], []))
        self.assertEqual([p["organisation__name"] for p in data["organisations"]], ["Clinic A"])
        self.assertNotIn("owner@a.example", response.content.decode())

    def test_members_cannot_cancel_the_plan(self):
        self.client.force_login(self.member)
        self.client.post("/account/billing/cancel/", secure=True)
        self.assertEqual(Subscription.objects.get().status, Subscription.Status.ACTIVE)

    def test_a_superuser_without_staff_gets_nothing_extra(self):
        boss = User.objects.create_user("root@example.com", "pw-root-inventory-1234",  # gitleaks:allow
                                        is_superuser=True, is_staff=False)
        self.client.force_login(boss)
        for path in ("/staff/funnel/", "/staff/calls/", "/staff/ai-spend/", "/admin/"):
            self.assertEqual(self.client.get(path, secure=True).status_code, 404, path)

    def test_staff_with_2fa_reach_staff_pages_but_no_admin_site(self):
        staff = User.objects.create_user("staff@example.com", "pw-staff-inventory-1234",  # gitleaks:allow
                                         is_staff=True)
        Authenticator.objects.create(user=staff, type=Authenticator.Type.TOTP, data={"secret": "x"})
        self.client.force_login(staff)
        session = self.client.session
        session[AUTH_AT] = int(time.time())
        session.save()
        self.assertEqual(self.client.get("/staff/funnel/", secure=True).status_code, 200)
        self.assertEqual(self.client.get("/admin/", secure=True).status_code, 404)
