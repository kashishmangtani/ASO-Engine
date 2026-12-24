"""Monthly AI limits by plan and the staff spend page (production readiness item 18)."""
import time
from unittest import mock

from allauth.mfa.models import Authenticator
from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.models import Organisation
from accounts.signals import AUTH_AT
from billing.models import RazorpayPlan, Subscription
from core import ai_budget
from core.models import AiSpend, AuditLog, Order

User = get_user_model()


def spend(org, usd, purpose="visibility_tracking", **extra):
    return AiSpend.objects.create(purpose=purpose, organisation=org, model="claude-haiku-5-5",
                                  cost_microusd=round(usd * 1_000_000), settled=True, **extra)


def call(org, purpose="visibility_tracking"):
    with ai_budget.ai_call(purpose, "claude-haiku-5-5", organisation=org, max_output_tokens=1000,
                           prompt_chars=3000) as usage:
        usage.record(1000, 500)


class PlanMonthlyBudgetTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Clinic A")

    def subscribe(self, plan_key):
        plan = RazorpayPlan.objects.create(plan_key=plan_key, period="monthly", currency="USD", amount=1499,
                                           razorpay_plan_id=f"plan_{plan_key.upper()}00000001")
        Subscription.objects.create(organisation=self.org, plan_key=plan_key, period="monthly", currency="USD",
                                    amount=1499, razorpay_plan=plan, status=Subscription.Status.ACTIVE)

    def test_no_plan_is_capped_at_one_dollar_a_month(self):
        spend(self.org, 0.9998)                         # each test call reserves $0.0007
        with self.assertLogs("topnotch.ai_budget", "ERROR"), self.assertRaises(ai_budget.BudgetExceeded) as refused:
            call(self.org)
        self.assertEqual(refused.exception.code, "plan_monthly_budget")

    def test_each_plan_has_its_own_limit(self):
        self.subscribe("starter")
        spend(self.org, 1.5)
        call(self.org)                                  # under Starter's $2
        spend(self.org, 0.4998)
        with self.assertLogs("topnotch.ai_budget", "ERROR"), self.assertRaises(ai_budget.BudgetExceeded):
            call(self.org)

    def test_paid_reports_neither_count_nor_are_limited(self):
        spend(self.org, 0.99, purpose="paid_audit_report")
        call(self.org)                                  # the paid report's cost doesn't count
        spend(self.org, 0.99)
        call(self.org, purpose="paid_audit_report")     # and a paid report isn't stopped by the plan limit

    def test_last_months_spend_does_not_count(self):
        old = spend(self.org, 0.99)
        AiSpend.objects.filter(pk=old.pk).update(created_at=ai_budget.start_of_month().replace(year=2020))
        call(self.org)

    def test_calls_without_an_organisation_skip_plan_limits(self):
        call(None)


class StaffSpendPageTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Visible Clinic")
        order = Order.objects.create(email="a@example.com", currency="USD", amount=2900, status=Order.Status.PAID)
        spend(self.org, 0.0123, purpose="paid_audit_report", order=order)
        self.reference = order.reference

    def sign_in(self, staff=True, mfa=True):
        user = User.objects.create_user("staff@example.com" if staff else "user@example.com", "pw-staff-123456789",
                                        is_staff=staff)  # gitleaks:allow (made-up test password)
        if mfa:
            Authenticator.objects.create(user=user, type=Authenticator.Type.TOTP, data={"secret": "x"})
        self.client.force_login(user)
        session = self.client.session
        session[AUTH_AT] = int(time.time())
        session.save()
        return user

    def get(self):
        return self.client.get("/staff/ai-spend/", secure=True)

    def test_signed_out_visitors_are_sent_to_sign_in(self):
        self.assertEqual(self.get().status_code, 302)

    def test_customers_get_a_404(self):
        self.sign_in(staff=False)
        self.assertEqual(self.get().status_code, 404)

    def test_staff_without_2fa_must_set_it_up(self):
        self.sign_in(mfa=False)
        r = self.get()
        self.assertEqual(r.status_code, 302)
        self.assertIn("/account/2fa/", r["Location"])

    def test_staff_see_spend_by_company_and_order(self):
        user = self.sign_in()
        r = self.get()
        self.assertEqual(r.status_code, 200)
        for text in ("Visible Clinic", self.reference, "paid_audit_report", "0.0123", "Circuit breakers"):
            self.assertContains(r, text)
        self.assertEqual(r["X-Robots-Tag"], "noindex, nofollow")
        self.assertContains(r, 'content="noindex, nofollow"')
        self.assertTrue(AuditLog.objects.filter(action="staff_viewed_ai_spend", actor=user).exists())

    def test_robots_txt_disallows_staff_pages(self):
        self.assertIn("Disallow: /staff/", self.client.get("/robots.txt", secure=True).content.decode())

    def test_the_page_is_never_linked_from_public_pages(self):
        self.assertNotIn("/staff/", self.client.get("/", secure=True).content.decode())
