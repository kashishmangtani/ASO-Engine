"""The staff admin pages: overview, customers, orders, leads, security log and settings (rules 2, 3, 8, 12, 14)."""
import re
import time
from datetime import timedelta

from allauth.mfa.models import Authenticator
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Membership, Organisation, ServiceProfile
from accounts.signals import AUTH_AT
from billing.models import RazorpayPlan, Subscription
from core.models import AuditLog, Lead, Order

User = get_user_model()
PAGES = {
    "/staff/": "staff_viewed_overview",
    "/staff/customers/": "staff_viewed_customers",
    "/staff/orders/": "staff_viewed_orders",
    "/staff/leads/": "staff_viewed_leads",
    "/staff/security/": "staff_viewed_security_log",
    "/staff/settings/": "staff_viewed_settings",
}
FAKE_SECRET = "sk-ant-test-NEVERSHOWNMARKER0001"  # gitleaks:allow (made-up value, proves secrets are never shown)


class StaffAdminTests(TestCase):
    def setUp(self):
        cache.clear()
        self.org = Organisation.objects.create(name="Lakeside Dental")
        ServiceProfile.objects.create(organisation=self.org, brand_name="Lakeside Dental",
                                      website="lakeside.example", industry="Dentist")
        self.customer = User.objects.create_user("owner@lakeside.example", "pw-customer-123456789")  # gitleaks:allow
        self.customer.last_login = timezone.now() - timedelta(days=2)
        self.customer.save()
        Membership.objects.create(user=self.customer, organisation=self.org, role=Membership.Role.OWNER)
        plan = RazorpayPlan.objects.create(plan_key="pro", period="monthly", currency="INR", amount=299900,
                                           razorpay_plan_id="plan_STAFFADMIN01")
        Subscription.objects.create(organisation=self.org, plan_key="pro", period="monthly", currency="INR",
                                    amount=299900, razorpay_plan=plan, status=Subscription.Status.ACTIVE)
        self.order = Order.objects.create(organisation=self.org, email="owner@lakeside.example", currency="USD",
                                          amount=1099, status=Order.Status.PAID, paid_at=timezone.now())
        Lead.objects.create(email="lead@clinic.example", name="Asha Rao", website="clinic.example",
                            source="free-check", score=64)
        Lead.objects.create(email="hello@law.example", source="contact", message="Can you help a law firm?")
        AuditLog.objects.create(action="login_failed", detail={"email": "someone@example.com"})

    def sign_in(self, staff=True, mfa=True):
        user = User.objects.create_user("staff@ourteam.example" if staff else "user@example.com",
                                        "pw-staff-admin-123456789", is_staff=staff)  # gitleaks:allow
        if mfa:
            Authenticator.objects.create(user=user, type=Authenticator.Type.TOTP, data={"secret": "x"})
        self.client.force_login(user)
        session = self.client.session
        session[AUTH_AT] = int(time.time())
        session.save()
        return user

    def get(self, path):
        return self.client.get(path, secure=True)

    # --------------------------------------------------------------------------- who may open them
    def test_signed_out_visitors_are_sent_to_sign_in(self):
        for path in PAGES:
            self.assertEqual(self.get(path).status_code, 302, path)

    def test_customers_get_a_404(self):
        self.sign_in(staff=False)
        for path in PAGES:
            self.assertEqual(self.get(path).status_code, 404, path)

    def test_staff_without_2fa_must_set_it_up(self):
        self.sign_in(mfa=False)
        for path in PAGES:
            response = self.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertIn("/account/2fa/", response["Location"])

    def test_staff_see_every_page_noindexed_with_each_view_logged(self):
        user = self.sign_in()
        for path, action in PAGES.items():
            response = self.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow", path)
            self.assertContains(response, 'content="noindex, nofollow"')
            self.assertContains(response, 'aria-current="page"')
            self.assertTrue(AuditLog.objects.filter(action=action, actor=user).exists(), path)
            body = response.content.decode()
            self.assertIsNone(re.search(r"<script(?![^>]*\bsrc=)", body), f"{path}: inline script")
            self.assertNotIn(" style=", body, f"{path}: inline style")
            self.assertNotIn("cloudflareinsights", body, f"{path}: analytics on a staff page")

    # --------------------------------------------------------------------------- what they show
    def test_overview_counts_active_customers_and_live_plans(self):
        self.sign_in()
        response = self.get("/staff/")
        self.assertContains(response, "Active customers, 7 days")
        self.assertContains(response, "₹2,999 a month")
        self.assertContains(response, "$10.99")
        self.assertContains(response, "login_failed")

    def test_customers_lists_companies_and_people_but_not_staff(self):
        self.sign_in()
        response = self.get("/staff/customers/")
        for text in ("Lakeside Dental", "lakeside.example", "owner@lakeside.example", "Pro"):
            self.assertContains(response, text)
        self.assertNotContains(response, "<td><b>staff@ourteam.example")

    def test_customer_search_filters_and_rejects_odd_input(self):
        self.sign_in()
        self.assertNotContains(self.get("/staff/customers/?q=nomatch"), "owner@lakeside.example")
        response = self.get("/staff/customers/?q=%3Cscript%3E")   # fails the whitelist: ignored, never reflected
        self.assertContains(response, "owner@lakeside.example")
        self.assertNotContains(response, "<script>")

    def test_orders_show_audits_and_plans_and_whitelist_the_filter(self):
        self.sign_in()
        response = self.get("/staff/orders/")
        self.assertContains(response, self.order.reference)
        self.assertContains(response, "₹2,999")
        self.assertNotContains(self.get("/staff/orders/?status=pending"), self.order.reference)
        self.assertContains(self.get("/staff/orders/?status=bogus"), self.order.reference)

    def test_leads_list_and_filter_by_source(self):
        self.sign_in()
        response = self.get("/staff/leads/")
        self.assertContains(response, "Asha Rao")
        self.assertContains(response, "Can you help a law firm?")
        filtered = self.get("/staff/leads/?source=contact")
        self.assertContains(filtered, "hello@law.example")
        self.assertNotContains(filtered, "lead@clinic.example")

    def test_security_log_filters_only_by_actions_that_exist(self):
        self.sign_in()
        response = self.get("/staff/security/?action=login_failed")
        self.assertContains(response, "someone@example.com")
        self.assertNotContains(response, "staff_viewed_security_log</span>")
        self.assertContains(self.get("/staff/security/?action=%3Cb%3E"), "All events")

    @override_settings(ANTHROPIC_API_KEY=FAKE_SECRET, RAZORPAY_KEY_SECRET=FAKE_SECRET,
                       RAZORPAY_WEBHOOK_SECRET=FAKE_SECRET, CAL_WEBHOOK_SECRET=FAKE_SECRET)
    def test_settings_never_show_secret_values(self):
        self.sign_in()
        response = self.get("/staff/settings/")
        self.assertContains(response, "PAYMENTS_ENABLED")
        self.assertContains(response, "Anthropic API key")
        self.assertNotContains(response, FAKE_SECRET)
