"""Customers can download their data and close their account (India's DPDP Act 2023)."""
import json

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.models import Membership, Organisation, ServiceProfile
from billing.models import RazorpayPlan, Subscription
from core.models import AuditLog, Order

User = get_user_model()
PASSWORD = "pw-alice-123456"  # gitleaks:allow (made-up test password)


class DataRightsTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Clinic A")
        self.other = Organisation.objects.create(name="Clinic B")
        self.alice = User.objects.create_user("alice@a.example", PASSWORD)
        bob = User.objects.create_user("bob@b.example", "pw-bob-1234567")
        EmailAddress.objects.create(user=self.alice, email=self.alice.email, primary=True, verified=True)
        Membership.objects.create(user=self.alice, organisation=self.org, role=Membership.Role.OWNER)
        Membership.objects.create(user=bob, organisation=self.other, role=Membership.Role.OWNER)
        ServiceProfile.objects.create(organisation=self.org, brand_name="Clinic A", website="a.example",
                                      industry="Dermatology")
        ServiceProfile.objects.create(organisation=self.other, brand_name="Clinic B", website="b.example",
                                      industry="Dental")
        self.order = Order.objects.create(organisation=self.org, email="alice@a.example", currency="USD",
                                          amount=7999, status=Order.Status.PAID)
        Order.objects.create(organisation=self.other, email="bob@b.example", currency="USD", amount=7999)
        self.client.force_login(self.alice)

    def post(self, path, data=None):
        return self.client.post(path, data or {}, secure=True)

    def reauthenticate(self):
        r = self.post("/account/reauthenticate/", {"password": PASSWORD})
        self.assertEqual(r.status_code, 302)

    def test_page_needs_sign_in_and_is_not_indexed(self):
        page = self.client.get("/account/data/", secure=True)
        self.assertContains(page, "Download my data")
        self.assertContains(page, 'name="robots" content="noindex')
        self.client.logout()
        self.assertEqual(self.client.get("/account/data/", secure=True).status_code, 302)
        self.assertEqual(self.post("/account/data/export/").status_code, 302)

    def test_export_asks_for_the_password_first(self):
        r = self.post("/account/data/export/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/account/reauthenticate/", r["Location"])

    def test_export_holds_your_data_and_nobody_elses(self):
        self.reauthenticate()
        r = self.post("/account/data/export/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment;", r["Content-Disposition"])
        data = json.loads(r.content)
        self.assertEqual(data["account"]["email"], "alice@a.example")
        self.assertEqual([p["brand_name"] for p in data["service_profiles"]], ["Clinic A"])
        self.assertEqual([o["email"] for o in data["orders"]], ["alice@a.example"])
        self.assertNotIn("Clinic B", r.content.decode())
        self.assertNotIn("bob@b.example", r.content.decode())
        self.assertTrue(AuditLog.objects.filter(action="data_exported", actor=self.alice).exists())

    def test_closing_the_account_needs_password_and_confirmation(self):
        r = self.post("/account/delete/", {"confirm": "DELETE"})
        self.assertIn("/account/reauthenticate/", r["Location"])
        self.reauthenticate()
        self.post("/account/delete/", {"confirm": "yes"})
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.is_active)

    def test_closing_the_account_deletes_personal_data_and_keeps_billing_records(self):
        self.reauthenticate()
        r = self.post("/account/delete/", {"confirm": "DELETE"})
        self.assertRedirects(r, "/", fetch_redirect_response=False)
        self.alice.refresh_from_db()
        self.assertFalse(self.alice.is_active)
        self.assertFalse(self.alice.has_usable_password())
        self.assertTrue(self.alice.email.endswith("@deleted.invalid"))
        self.assertFalse(EmailAddress.objects.filter(user=self.alice).exists())
        self.assertFalse(Membership.objects.filter(user=self.alice).exists())
        self.assertFalse(ServiceProfile.objects.filter(organisation=self.org).exists())
        self.assertTrue(Order.objects.filter(pk=self.order.pk).exists(), "tax records stay")
        self.assertTrue(ServiceProfile.objects.filter(organisation=self.other).exists(), "others untouched")
        self.assertTrue(AuditLog.objects.filter(action="account_deleted", actor=self.alice).exists())
        self.assertEqual(self.client.get("/app/", secure=True).status_code, 302, "signed out")

    def test_an_active_plan_must_be_cancelled_first(self):
        plan = RazorpayPlan.objects.create(plan_key="starter", period="monthly", currency="USD", amount=1499,
                                           razorpay_plan_id="plan_TESTDATA000001")
        Subscription.objects.create(organisation=self.org, plan_key="starter", period="monthly", currency="USD",
                                    amount=1499, razorpay_plan=plan, status=Subscription.Status.ACTIVE)
        self.assertContains(self.client.get("/account/data/", secure=True), "Cancel it on the Billing page")
        self.reauthenticate()
        self.post("/account/delete/", {"confirm": "DELETE"})
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.is_active)
