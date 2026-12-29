"""Subscriptions, AI Search Audit checkout, webhooks, billing page and setup (rules 2, 3, 4, 8, 12, 19)."""
import json
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase

from accounts.models import Membership, Organisation, ServiceProfile, User
from billing import razorpay_subs
from billing.models import RazorpayPlan, Subscription, SubscriptionCharge
from core import pricing
from core.models import AuditLog, Order, WebhookEvent
from core.tests.test_payments import link_response, sign

SUB_ID = "sub_TestSub0001"
PLAN_ID = "plan_TestPlan001"


def ok(body):
    r = mock.Mock(status_code=200)
    r.json.return_value = body
    return r


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.org = Organisation.objects.create(name="Back Bay Dental")
        self.user = User.objects.create_user("owner@example.com", "a-long-test-password-1")
        Membership.objects.create(user=self.user, organisation=self.org, role=Membership.Role.OWNER)
        self.client.force_login(self.user)

    def get(self, path, **kw):
        return self.client.get(path, secure=True, **kw)

    def post(self, path, data=None, **kw):
        return self.client.post(path, data or {}, secure=True, **kw)

    def rp_plan(self, plan="starter", period="monthly", currency="USD"):
        amount = pricing.plan_cycle_price(plan, period, currency)["total"]
        return RazorpayPlan.objects.create(plan_key=plan, period=period, currency=currency, amount=amount,
                                           razorpay_plan_id=PLAN_ID)

    def subscription(self, status=Subscription.Status.CREATED, **kw):
        rp = kw.pop("rp", None) or self.rp_plan()
        return Subscription.objects.create(organisation=self.org, plan_key=rp.plan_key, period=rp.period,
                                           currency=rp.currency, amount=rp.amount, razorpay_plan=rp,
                                           razorpay_subscription_id=SUB_ID, status=status, **kw)

    def webhook(self, event, entity, payment=None, event_id="evt_sub_0001"):
        payload = {"subscription": {"entity": entity}}
        if payment:
            payload["payment"] = {"entity": payment}
        body = json.dumps({"entity": "event", "event": event, "payload": payload}).encode()
        return self.client.post("/webhooks/razorpay", body, content_type="application/json", secure=True,
                                HTTP_X_RAZORPAY_SIGNATURE=sign(settings.RAZORPAY_WEBHOOK_SECRET, body),
                                HTTP_X_RAZORPAY_EVENT_ID=event_id)


class PricingTests(TestCase):
    def test_cycle_price_is_monthly_price_times_months_plus_gst_for_inr(self):
        self.assertEqual(pricing.plan_cycle_price("starter", "monthly", "USD")["total"], 1499)
        self.assertEqual(pricing.plan_cycle_price("pro", "yearly", "USD")["total"], 28788)
        inr = pricing.plan_cycle_price("starter", "monthly", "INR")
        self.assertEqual(inr["total"], inr["base"] + inr["gst"])
        self.assertEqual(pricing.CHECKOUT_PLANS, ("starter", "pro"))

    def test_search_audit_price(self):
        self.assertEqual(pricing.search_audit_price("USD")["total"], 7999)
        inr = pricing.search_audit_price("INR")
        self.assertEqual(inr["base"], 699900)


class SyncPlansTests(TestCase):
    @mock.patch("billing.razorpay_subs.httpx.request")
    def test_creates_twelve_plans_once(self, request):
        counter = iter(range(100))

        def reply(method, url, json, **kw):
            return ok({"id": f"plan_Created{next(counter):04d}", "item": json["item"]})
        request.side_effect = reply
        call_command("sync_razorpay_plans", stdout=mock.Mock())
        self.assertEqual(RazorpayPlan.objects.count(), 12)
        self.assertEqual(request.call_count, 12)
        yearly = RazorpayPlan.objects.get(plan_key="pro", period="yearly", currency="USD")
        self.assertEqual(yearly.amount, 28788)
        half = [c for c in request.call_args_list if c.kwargs["json"]["interval"] == 6]
        self.assertEqual(len(half), 4)
        call_command("sync_razorpay_plans", stdout=mock.Mock())
        self.assertEqual(request.call_count, 12)      # nothing new at the same prices

    @mock.patch("billing.razorpay_subs.httpx.request")
    def test_rejects_a_plan_with_a_different_amount(self, request):
        request.return_value = ok({"id": "plan_Bad0000001", "item": {"amount": 1, "currency": "USD"}})
        with self.assertRaises(Exception):
            call_command("sync_razorpay_plans", stdout=mock.Mock())
        self.assertEqual(RazorpayPlan.objects.count(), 0)


class CheckoutTests(Base):
    def test_requires_sign_in(self):
        self.client.logout()
        r = self.get("/app/checkout/?plan=starter&period=monthly")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/account/login/", r["Location"])

    def test_page_shows_server_prices_in_both_currencies(self):
        html = self.get("/app/checkout/?plan=pro&period=yearly").content.decode()
        self.assertIn("$287.88", html)
        self.assertIn("Billed every year", html)
        self.assertIn('name="csrfmiddlewaretoken"', html)

    def test_unknown_plan_and_enterprise_go_back_to_pricing(self):
        for q in ("plan=enterprise&period=monthly", "plan=growth", "plan=starter&period=weekly"):
            r = self.get(f"/app/checkout/?{q}")
            self.assertEqual(r["Location"], "/#pricing", q)

    def test_members_cannot_buy(self):
        Membership.objects.filter(user=self.user).update(role=Membership.Role.MEMBER)
        r = self.get("/app/checkout/?plan=starter&period=monthly")
        self.assertEqual(r["Location"], "/app/")

    @mock.patch("billing.razorpay_subs.httpx.request")
    def test_subscription_checkout_uses_the_server_price_and_razorpay_plan(self, request):
        rp = self.rp_plan()
        request.return_value = ok({"id": SUB_ID, "plan_id": PLAN_ID, "short_url": "https://rzp.io/i/Sub123",
                                   "status": "created"})
        r = self.post("/app/checkout/", {"plan": "starter", "period": "monthly", "currency": "USD",
                                         "terms": "on", "amount": "1"})
        self.assertEqual(r["Location"], "/account/billing/")
        sub = Subscription.objects.get()
        self.assertEqual((sub.amount, sub.razorpay_plan, sub.status), (rp.amount, rp, "created"))
        self.assertEqual(request.call_args.kwargs["json"]["plan_id"], PLAN_ID)
        self.assertTrue(request.call_args.args[1].startswith("https://"))
        page = self.get("/account/billing/").content.decode()
        self.assertIn("https://rzp.io/i/Sub123", page)
        self.assertTrue(AuditLog.objects.filter(action="checkout_started").exists())

    @mock.patch("billing.razorpay_subs.httpx.request")
    def test_missing_razorpay_plan_fails_safely(self, request):
        r = self.post("/app/checkout/", {"plan": "pro", "period": "monthly", "currency": "INR", "terms": "on"})
        self.assertIn("error=payment", r["Location"])
        request.assert_not_called()
        self.assertFalse(Subscription.objects.exists())

    @mock.patch("billing.razorpay_subs.httpx.request")
    def test_unexpected_checkout_url_is_refused(self, request):
        self.rp_plan()
        request.return_value = ok({"id": SUB_ID, "plan_id": PLAN_ID, "short_url": "https://evil.example/pay"})
        r = self.post("/app/checkout/", {"plan": "starter", "period": "monthly", "currency": "USD", "terms": "on"})
        self.assertIn("error=payment", r["Location"])
        self.assertEqual(Subscription.objects.get().status, "expired")

    def test_terms_and_whitelists_are_enforced(self):
        r = self.post("/app/checkout/", {"plan": "starter", "period": "monthly", "currency": "USD"})
        self.assertIn("error=terms", r["Location"])
        r = self.post("/app/checkout/", {"plan": "starter", "period": "monthly", "currency": "EUR", "terms": "on"})
        self.assertIn("error=invalid", r["Location"])

    def test_cannot_buy_a_second_plan(self):
        self.subscription(status=Subscription.Status.ACTIVE)
        r = self.get("/app/checkout/?plan=pro&period=monthly")
        self.assertEqual(r["Location"], "/account/billing/")

    @mock.patch("billing.razorpay_subs.httpx.request")
    def test_checkout_is_rate_limited(self, request):
        data = {"plan": "pro", "period": "monthly", "currency": "USD", "terms": "on"}
        for _ in range(10):
            self.post("/app/checkout/", data)
        r = self.post("/app/checkout/", data)
        self.assertEqual(r.status_code, 429)
        self.assertTrue(0 < int(r["Retry-After"]) <= 3600)

    @mock.patch("core.razorpay.httpx.post")
    def test_search_audit_checkout_creates_an_organisation_order(self, post):
        post.return_value = link_response(order_amount=7999, currency="USD")
        r = self.post("/app/checkout/", {"plan": "audit", "currency": "USD", "terms": "on"})
        order = Order.objects.get()
        self.assertEqual(r["Location"], f"/audit/pay/{order.token}")
        self.assertEqual((order.product, order.organisation, order.amount, order.email),
                         ("search_audit", self.org, 7999, "owner@example.com"))
        self.assertIn("AI Search Audit", self.get(r["Location"]).content.decode())


class WebhookTests(Base):
    def entity(self, status="active", plan_id=PLAN_ID, sub_id=SUB_ID):
        return {"id": sub_id, "plan_id": plan_id, "status": status, "current_end": 1800000000}

    def test_activation_and_charge(self):
        sub = self.subscription()
        self.webhook("subscription.activated", self.entity())
        payment = {"id": "pay_Renew0001", "amount": sub.amount, "currency": "USD", "status": "captured"}
        self.webhook("subscription.charged", self.entity(), payment, event_id="evt_sub_0002")
        sub.refresh_from_db()
        self.assertEqual(sub.status, "active")
        self.assertIsNotNone(sub.current_end)
        self.assertEqual(SubscriptionCharge.objects.get().amount, sub.amount)

    def test_replayed_event_is_ignored(self):
        self.subscription()
        payment = {"id": "pay_Renew0001", "amount": 1499, "currency": "USD", "status": "captured"}
        self.webhook("subscription.charged", self.entity(), payment)
        self.webhook("subscription.charged", self.entity(), payment)
        self.assertEqual(SubscriptionCharge.objects.count(), 1)
        self.assertEqual(WebhookEvent.objects.count(), 1)

    def test_charge_with_wrong_amount_is_not_recorded(self):
        sub = self.subscription()
        payment = {"id": "pay_Renew0001", "amount": 1, "currency": "USD", "status": "captured"}
        self.webhook("subscription.charged", self.entity(), payment)
        sub.refresh_from_db()
        self.assertEqual(sub.status, "created")
        self.assertFalse(SubscriptionCharge.objects.exists())
        self.assertEqual(WebhookEvent.objects.get().outcome, "charge_mismatch")

    def test_wrong_plan_or_unknown_subscription_changes_nothing(self):
        sub = self.subscription()
        self.webhook("subscription.activated", self.entity(plan_id="plan_Other00001"))
        self.webhook("subscription.activated", self.entity(sub_id="sub_Unknown0001"), event_id="evt_sub_0002")
        sub.refresh_from_db()
        self.assertEqual(sub.status, "created")
        self.assertEqual(sorted(WebhookEvent.objects.values_list("outcome", flat=True)),
                         ["plan_mismatch", "unknown_subscription"])

    def test_bad_signature_is_rejected(self):
        self.subscription()
        body = json.dumps({"event": "subscription.activated", "payload": {"subscription": {"entity": self.entity()}}})
        r = self.client.post("/webhooks/razorpay", body, content_type="application/json", secure=True,
                             HTTP_X_RAZORPAY_SIGNATURE="0" * 64, HTTP_X_RAZORPAY_EVENT_ID="evt_sub_0009")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Subscription.objects.get().status, "created")

    def test_pending_is_grace_and_halted_pauses_service(self):
        sub = self.subscription(status=Subscription.Status.ACTIVE)
        self.webhook("subscription.pending", self.entity("pending"))
        sub.refresh_from_db()
        self.assertTrue(sub.is_live)
        self.assertIn("Payment retrying", self.get("/account/billing/").content.decode())
        self.webhook("subscription.halted", self.entity("halted"), event_id="evt_sub_0002")
        sub.refresh_from_db()
        self.assertFalse(sub.is_live)


class BillingPageTests(Base):
    @mock.patch("billing.razorpay_subs.httpx.request")
    def test_cancel_at_period_end(self, request):
        sub = self.subscription(status=Subscription.Status.ACTIVE)
        request.return_value = ok({"id": SUB_ID, "status": "active"})
        self.post("/account/billing/cancel/")
        sub.refresh_from_db()
        self.assertTrue(sub.cancel_at_period_end)
        self.assertEqual(sub.status, "active")       # runs to the end of the paid period
        self.assertEqual(request.call_args.kwargs["json"], {"cancel_at_cycle_end": 1})
        self.assertIn("Ends at period end", self.get("/account/billing/").content.decode())
        self.assertTrue(AuditLog.objects.filter(action="subscription_cancel_requested").exists())

    def test_cancel_needs_post_and_owner(self):
        self.subscription(status=Subscription.Status.ACTIVE)
        self.assertEqual(self.get("/account/billing/cancel/").status_code, 405)
        Membership.objects.filter(user=self.user).update(role=Membership.Role.MEMBER)
        with mock.patch("billing.razorpay_subs.httpx.request") as request:
            self.post("/account/billing/cancel/")
            request.assert_not_called()

    def test_another_organisations_subscription_is_invisible(self):
        other = Organisation.objects.create(name="Other Co")
        rp = self.rp_plan()
        Subscription.objects.create(organisation=other, plan_key="starter", period="monthly", currency="USD",
                                    amount=rp.amount, razorpay_plan=rp, razorpay_subscription_id="sub_Other000001",
                                    status="active")
        html = self.get("/account/billing/").content.decode()
        self.assertIn("You don't have a plan yet", html)
        with mock.patch("billing.razorpay_subs.httpx.request") as request:
            self.post("/account/billing/cancel/")
            request.assert_not_called()


class SetupTests(Base):
    FORM = {"brand_name": "Back Bay Dental", "website": "backbaydental.com", "industry": "Dentist",
            "competitors": "Smile Co\nBright Teeth", "locations": "Boston"}

    def test_setup_needs_a_paid_plan_or_audit(self):
        self.assertEqual(self.get("/app/setup/")["Location"], "/#pricing")
        self.post("/app/setup/", self.FORM)
        self.assertFalse(ServiceProfile.objects.exists())

    def test_setup_after_paid_audit_emails_the_team_once(self):
        Order.objects.create(product="search_audit", organisation=self.org, email="owner@example.com",
                             currency="USD", amount=7999, status="paid")
        self.assertIn("Set up your service", self.get("/app/").content.decode())
        r = self.post("/app/setup/", self.FORM)
        self.assertEqual(r["Location"], "/app/")
        profile = ServiceProfile.objects.get(organisation=self.org)
        self.assertEqual(profile.competitor_list(), ["Smile Co", "Bright Teeth"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("45-minute", mail.outbox[0].body)
        self.post("/app/setup/", {**self.FORM, "industry": "Dental clinic"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("under way", self.get("/app/").content.decode())

    def test_setup_validates_input(self):
        self.subscription(status=Subscription.Status.ACTIVE)
        bad = {**self.FORM, "website": "javascript:alert(1)", "brand_name": "<script>"}
        html = self.post("/app/setup/", bad).content.decode()
        self.assertFalse(ServiceProfile.objects.exists())
        self.assertNotIn("<script>", html)
        self.post("/app/setup/", {**self.FORM, "competitors": "\n".join(f"c{i}" for i in range(11))})
        self.assertFalse(ServiceProfile.objects.exists())

    def test_paid_search_audit_order_redirects_to_setup(self):
        order = Order.objects.create(product="search_audit", organisation=self.org, email="owner@example.com",
                                     currency="USD", amount=7999, status="paid")
        self.assertEqual(self.get(f"/audit/r/{order.token}")["Location"], "/app/setup/")


class ClientValidationTests(TestCase):
    def test_ids_are_checked(self):
        with self.assertRaises(razorpay_subs.RazorpayError):
            razorpay_subs.cancel_at_cycle_end("sub_../../x")
