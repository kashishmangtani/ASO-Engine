"""Customers can download their data and close their account (India's DPDP Act 2023)."""
import io
import json
import zipfile

from django.apps import apps
from django.core import mail
from django.db import models
from django.db.models.functions import Cast

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.models import Membership, Organisation, ServiceProfile
from billing.models import RazorpayPlan, Subscription
from accounts.rls import system_access
from core.models import AuditLog, Lead, Order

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
        self.assertContains(page, "Download as spreadsheets (CSV)")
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

    def test_export_adds_self_serve_orders_leads_and_reports_for_verified_addresses_only(self):
        Order.objects.filter(pk=self.order.pk).update(audit_data={"score": 71}, report={"summary": "Fix FAQs"})
        Order.objects.create(email="ALICE@a.example", currency="INR", amount=99900, website="a.example")
        EmailAddress.objects.create(user=self.alice, email="pending@x.example", verified=False)
        Order.objects.create(email="pending@x.example", currency="USD", amount=2900)   # not proven hers
        Lead.objects.create(email="alice@a.example", source="free_check", score=64)
        Lead.objects.create(email="pending@x.example", source="contact", message="not hers")
        self.reauthenticate()
        data = json.loads(self.post("/account/data/export/", {"format": "json"}).content)
        self.assertEqual(sorted(o["amount"] for o in data["orders"]), [7999, 99900])
        self.assertIn({"summary": "Fix FAQs"}, [o["report"] for o in data["orders"]])
        self.assertEqual([(lead["source"], lead["score"]) for lead in data["free_checks_and_messages"]],
                         [("free_check", 64)])
        self.assertNotIn("pending@x.example", json.dumps(data["orders"] + data["free_checks_and_messages"]))

    def test_export_as_csv_zip_with_formulas_defused(self):
        ServiceProfile.objects.filter(organisation=self.org).update(competitors="=HYPERLINK(\"http://x\")")
        self.reauthenticate()
        r = self.post("/account/data/export/", {"format": "csv"})
        self.assertEqual(r["Content-Type"], "application/zip")
        self.assertIn(".zip", r["Content-Disposition"])
        archive = zipfile.ZipFile(io.BytesIO(r.content))
        self.assertIn("orders.csv", archive.namelist())
        self.assertIn("free_checks_and_messages.csv", archive.namelist())
        profiles = archive.read("service_profiles.csv").decode("utf-8-sig")
        self.assertIn("'=HYPERLINK", profiles)
        self.assertNotIn(",=HYPERLINK", profiles)
        self.assertNotIn("bob@b.example", "".join(archive.read(n).decode("utf-8-sig") for n in archive.namelist()))

    def test_unknown_export_format_falls_back_to_json(self):
        self.reauthenticate()
        r = self.post("/account/data/export/", {"format": "<script>"})
        self.assertEqual(r["Content-Type"], "application/json; charset=utf-8")
        self.assertTrue(AuditLog.objects.filter(action="data_exported", detail__format="json").exists())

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


class DeletionLeavesNothingTests(TestCase):
    """After closing an account, no table holds the person's email, old email or name."""

    def setUp(self):
        self.org = Organisation.objects.create(name="Clinic A")
        self.alice = User.objects.create_user("alice@a.example", PASSWORD, name="Alice Fernandes")
        EmailAddress.objects.create(user=self.alice, email="alice@a.example", primary=True, verified=True)
        Membership.objects.create(user=self.alice, organisation=self.org, role=Membership.Role.OWNER)
        ServiceProfile.objects.create(organisation=self.org, brand_name="Clinic A", website="a.example",
                                      industry="Dermatology")
        # Her company's order, a self-serve audit with her old address, and someone else's order.
        self.org_order = Order.objects.create(organisation=self.org, email="alice@a.example", currency="USD",
                                              amount=7999, status=Order.Status.PAID)
        self.self_serve = Order.objects.create(email="Alice.Old@a.example", currency="INR", amount=99900,
                                               status=Order.Status.PAID)
        self.someone_else = Order.objects.create(email="carol@c.example", currency="USD", amount=2900)
        Lead.objects.create(name="Alice Fernandes", email="ALICE@a.example", source="free_check")
        Lead.objects.create(email="alice.old@a.example", message="Please call me")
        Lead.objects.create(name="Carol", email="carol@c.example", source="contact")
        AuditLog.objects.create(actor=self.alice, action="email_changed", ip="203.0.113.7", user_agent="Firefox",
                                detail={"old": "alice.old@a.example", "new": "alice@a.example"})
        AuditLog.objects.create(actor=None, action="login_failed", ip="198.51.100.4", user_agent="curl",
                                detail={"email": "alice@a.example"})
        AuditLog.objects.create(actor=None, action="login_failed", ip="198.51.100.5",
                                detail={"email": "carol@c.example"})
        self.client.force_login(self.alice)
        r = self.client.post("/account/reauthenticate/", {"password": PASSWORD}, secure=True)
        self.assertEqual(r.status_code, 302)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post("/account/delete/", {"confirm": "DELETE"}, secure=True)
        self.assertRedirects(r, "/", fetch_redirect_response=False)

    def text_columns(self):
        for model in apps.get_models():
            for field in model._meta.concrete_fields:
                if isinstance(field, (models.CharField, models.TextField, models.JSONField)):
                    yield model, field

    def test_no_table_holds_her_email_or_name(self):
        needles = ["alice@a.example", "alice.old@a.example", "Alice Fernandes"]
        found = []
        with system_access("test: search every table"):
            for model, field in self.text_columns():
                rows = model._default_manager.annotate(_text=Cast(field.name, models.TextField()))
                for needle in needles:
                    if rows.filter(_text__icontains=needle).exists():
                        found.append(f"{model._meta.label}.{field.name} holds {needle}")
        self.assertEqual(found, [])

    def test_billing_records_stay_without_her_email(self):
        with system_access("test: search every table"):
            for order in (self.org_order, self.self_serve):
                order.refresh_from_db()
                self.assertEqual(order.email, f"deleted-{self.alice.pk}@deleted.invalid")
                self.assertEqual(order.status, Order.Status.PAID)
            self.someone_else.refresh_from_db()
        self.assertEqual(self.org_order.amount, 7999)
        self.assertEqual(self.someone_else.email, "carol@c.example", "other people's orders untouched")

    def test_her_leads_go_and_others_stay(self):
        self.assertEqual(list(Lead.objects.values_list("email", flat=True)), ["carol@c.example"])

    def test_security_log_keeps_events_but_not_ip_browser_or_email(self):
        mine = AuditLog.objects.filter(actor=self.alice)
        self.assertTrue(mine.filter(action="account_deleted").exists())
        self.assertFalse(mine.exclude(ip=None).exists())
        self.assertFalse(mine.exclude(user_agent="").exists())
        failed = AuditLog.objects.get(action="login_failed", ip=None)
        self.assertEqual(failed.detail, {})
        carol = AuditLog.objects.get(action="login_failed", ip="198.51.100.5")
        self.assertEqual(carol.detail, {"email": "carol@c.example"}, "other people's entries untouched")

    def test_a_goodbye_email_goes_to_her_address(self):
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["alice@a.example"])
        self.assertIn("account is closed", mail.outbox[0].body)
