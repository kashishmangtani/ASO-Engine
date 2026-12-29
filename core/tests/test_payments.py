"""Paid one-off audit: pricing, checkout, webhook security and the private report."""
import hashlib
import hmac
import json
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings
from markupsafe import escape

from core import pricing, razorpay, tasks
from core.models import Order, WebhookEvent, new_report_token

AUDIT = {
    "url": "https://example.com/", "score": 70, "bots": {"GPTBot": True}, "page_text": "not stored",
    "checks": [
        {"category": "Content", "name": "Single clear H1", "passed": True, "weight": 4, "detail": "1 H1", "fix": ""},
        {"category": "Metadata", "name": "HTTPS", "passed": False, "weight": 3, "detail": "<b>http</b>", "fix": "Use HTTPS"},
    ],
}
PLAN = {
    "summary": "Good start. Switch to HTTPS first.",
    "explanations": [
        {"check": "Single clear H1", "what_it_means": "One main heading.", "why_it_matters": "Clarity."},
        {"check": "HTTPS", "what_it_means": "Secure connection <script>x</script>", "why_it_matters": "Trust."},
    ],
    "priorities": [{"title": "Turn on HTTPS", "checks": ["HTTPS"], "why": "Trust signal.",
                    "steps": ["Ask your host for a certificate"], "impact": "high", "effort": "quick"}],
}
ORDER_FORM = {"website": "example.com", "email": "owner@example.com", "currency": "INR", "terms": "on",
              "cf-turnstile-response": "tok"}


def sign(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def link_response(order_amount=109900, currency="INR", link_id="plink_TestLink123"):
    r = mock.Mock(status_code=200)
    r.json.return_value = {"id": link_id, "short_url": "https://rzp.io/i/AbC123",
                           "amount": order_amount, "currency": currency, "status": "created"}
    return r


class Base(TestCase):
    def setUp(self):
        cache.clear()

    def get(self, path, **kw):
        return self.client.get(path, secure=True, **kw)

    def post(self, path, data, **kw):
        return self.client.post(path, data, secure=True, **kw)

    def make_order(self, **kw):
        defaults = {"email": "a@example.com", "website": "example.com", "currency": "INR", "amount": 109900,
                    "razorpay_link_id": "plink_TestLink123", "razorpay_link_url": "https://rzp.io/i/AbC123"}
        return Order.objects.create(**{**defaults, **kw})

    def webhook(self, payload: dict, event_id="evt_0001", signature=None, secret=None):
        body = json.dumps(payload).encode()
        sig = signature if signature is not None else sign(secret or settings.RAZORPAY_WEBHOOK_SECRET, body)
        return self.client.post("/webhooks/razorpay", body, content_type="application/json", secure=True,
                                HTTP_X_RAZORPAY_SIGNATURE=sig, HTTP_X_RAZORPAY_EVENT_ID=event_id)

    @staticmethod
    def paid_event(order, amount=None, currency=None, link_status="paid", payment_status="captured"):
        amount = order.amount if amount is None else amount
        currency = currency or order.currency
        return {
            "entity": "event", "event": "payment_link.paid", "contains": ["payment_link", "order", "payment"],
            "payload": {
                "payment_link": {"entity": {"id": order.razorpay_link_id, "reference_id": order.reference,
                                            "amount": amount, "amount_paid": amount, "currency": currency,
                                            "status": link_status}},
                "payment": {"entity": {"id": "pay_TestPay456", "amount": amount, "currency": currency,
                                       "status": payment_status}},
                "order": {"entity": {"id": "order_Test789"}},
            },
        }


class PricingTests(Base):
    def test_exact_prices_and_true_savings(self):
        usd = {c["key"]: c for c in pricing.plan_cards("USD")}
        starter = {o["period"]: o for o in usd["starter"]["options"]}
        self.assertEqual(starter["monthly"]["per_month"], "$14.99")
        self.assertEqual(starter["half_yearly"]["billed"], "$83.94")
        self.assertEqual(starter["yearly"]["billed"], "$155.88")
        self.assertEqual((starter["half_yearly"]["savings"], starter["yearly"]["savings"]), (6, 13))
        pro = {o["period"]: o for o in usd["pro"]["options"]}
        self.assertEqual((pro["half_yearly"]["billed"], pro["yearly"]["billed"]), ("$161.94", "$287.88"))
        self.assertEqual((pro["half_yearly"]["savings"], pro["yearly"]["savings"]), (10, 20))

        inr = {c["key"]: c for c in pricing.plan_cards("INR")}
        s = {o["period"]: o for o in inr["starter"]["options"]}
        self.assertEqual((s["monthly"]["per_month"], s["half_yearly"]["billed"], s["yearly"]["billed"]),
                         ("₹1,499", "₹8,394", "₹15,588"))
        self.assertEqual((s["half_yearly"]["savings"], s["yearly"]["savings"]), (6, 13))
        p = {o["period"]: o for o in inr["pro"]["options"]}
        self.assertEqual((p["half_yearly"]["billed"], p["yearly"]["billed"]), ("₹14,994", "₹26,988"))
        self.assertEqual((p["half_yearly"]["savings"], p["yearly"]["savings"]), (10, 19))   # 19.65% rounded down
        e = {o["period"]: o for o in inr["enterprise"]["options"]}
        self.assertEqual(e["yearly"]["per_month"], "₹5,999")
        self.assertTrue(inr["enterprise"]["contact_sales"])

    def test_audit_price_is_server_set_without_gst_by_default(self):
        self.assertFalse(settings.GST_ENABLED)
        self.assertEqual(pricing.audit_price("USD")["total"], 1099)
        self.assertEqual(pricing.audit_price("INR")["total_display"], "₹1,099")

    @override_settings(GST_ENABLED=True, GST_RATE_PERCENT=18)
    def test_gst_switch_adds_gst_to_inr_only(self):
        inr = pricing.audit_price("INR")
        self.assertEqual((inr["base"], inr["gst"], inr["total"]), (109900, 19782, 129682))
        self.assertEqual(pricing.audit_price("USD")["total"], 1099)

    def test_currency_whitelist_and_detection(self):
        # Both currencies are in the page (the switch needs no reload); the server picks which one is shown.
        r = self.get("/", HTTP_CF_IPCOUNTRY="IN")
        self.assertContains(r, '<span data-cur="inr">₹1,499</span>')
        self.assertContains(r, '<span data-cur="usd" hidden>$14.99</span>')
        r = self.get("/", HTTP_CF_IPCOUNTRY="US")
        self.assertContains(r, '<span data-cur="usd">$14.99</span>')
        r = self.get("/?cur=inr", HTTP_CF_IPCOUNTRY="US")          # manual switch wins and is saved
        self.assertContains(r, '<span data-cur="inr">₹1,499</span>')
        self.assertEqual(r.cookies["cur"].value, "INR")
        self.assertTrue(r.cookies["cur"]["httponly"] and r.cookies["cur"]["secure"])
        r = self.get("/pricing", HTTP_CF_IPCOUNTRY="US")             # remembered from the cookie, on every page
        self.assertContains(r, 'data-cur="inr">₹1,499</span>')
        self.client.cookies.clear()
        r = self.get("/?cur=eur<script>", HTTP_CF_IPCOUNTRY="US")  # not whitelisted: ignored, not reflected
        self.assertContains(r, '<span data-cur="usd">$14.99</span>')
        self.assertNotIn("cur", r.cookies)
        self.assertNotContains(r, "eur<script>")

    def test_pricing_page_has_switches_buttons_add_ons_and_audits(self):
        html = self.get("/pricing", HTTP_CF_IPCOUNTRY="US").content.decode()
        self.assertIn('aria-label="Currency"', html)
        self.assertIn('href="?cur=INR"', html)
        self.assertEqual(html.count('<button type="button" aria-pressed'), 3)      # billing periods
        self.assertEqual(html.count(">Get started</a>"), 2)
        self.assertEqual(html.count(">Talk to us</a>"), 1)
        self.assertIn('data-href-yearly="/app/checkout/?plan=pro&amp;period=yearly"', html)
        self.assertIn("$161.94 billed every 6 months", html)                      # Pro half-yearly, from PLANS
        for addon in pricing.ADDONS.values():
            self.assertIn(addon["name"], html)
        for price in ("$9.99", "$19.99", "$39.99", "₹899", "₹1,899", "₹3,999",
                      "$14.99", "$29.99", "$59.99", "₹1,499", "₹2,999", "₹5,999"):
            self.assertIn(price, html)
        self.assertIn("$10.99", html)                       # self-serve website audit
        self.assertIn('href="/audit"', html)
        self.assertNotIn("trial", html.lower().replace("no free trial", ""))

    def test_plans_are_done_for_you_with_contents_from_one_place(self):
        html = self.get("/", HTTP_CF_IPCOUNTRY="US").content.decode()
        html = html.replace("<b>", "").replace("</b>", "")      # the leading number of each line is bold
        for key, c in pricing.PLAN_CONTENTS.items():
            includes = pricing.plan_includes(key)
            self.assertIn(f"{c['keywords_per_week']} Google keywords tracked every week", includes)
            self.assertIn(f"{c['questions_per_week']} AI questions tracked every week in ChatGPT, Gemini, "
                          "Claude and Perplexity", includes)
            self.assertIn(f"{c['listings']} business listings set up and corrected for you", includes)
            for item in includes:
                self.assertIn(escape(item), html)
        self.assertIn("2 articles written and published for you a month", html)
        self.assertIn("1 article written and published for you a month", html)
        self.assertIn("1 AI fact-check a month, wrong answers fixed at the source", html)
        self.assertIn("Google Business Profile set up and kept up to date", html)
        self.assertIn("Several locations, brands or products", html)
        for gone in ("Growth", "Authority", "$497", "$1,499"):
            self.assertNotIn(gone, html)

    def test_search_audit_card_is_79_99_with_45_minute_session(self):
        for country, price in (("US", "$79.99"), ("IN", "₹6,999")):
            self.client.cookies.clear()
            html = self.get("/", HTTP_CF_IPCOUNTRY=country).content.decode()
            self.assertIn(price, html)
            self.assertIn("45-minute call with us", html)
            self.assertIn('href="/app/checkout/?plan=audit"', html)
        self.assertIn("AI Search Audit", pricing.PLAN_NAMES)
        self.assertNotIn("Growth", pricing.PLAN_NAMES)

    @mock.patch("core.security.verify_turnstile", return_value=True)
    def test_contact_accepts_search_audit(self, _captcha):
        from core.models import Lead
        self.post("/contact", {"email": "a@example.com", "plan": "AI Search Audit", "cf-turnstile-response": "t"})
        self.assertEqual(Lead.objects.get().source, "contact – AI Search Audit")

    @mock.patch("core.security.verify_turnstile", return_value=True)
    def test_contact_accepts_plan_with_period(self, _captcha):
        from core.models import Lead
        self.post("/contact", {"email": "a@example.com", "plan": "Pro – Yearly", "cf-turnstile-response": "t"})
        self.assertEqual(Lead.objects.get().source, "contact – Pro – Yearly")


class CheckoutTests(Base):
    @mock.patch("core.security.verify_turnstile", return_value=True)
    @mock.patch("core.razorpay.httpx.post", return_value=link_response())
    def test_order_amount_is_set_by_server_not_request(self, post, _captcha):
        r = self.post("/audit", {**ORDER_FORM, "amount": "1", "currency": "INR"})
        order = Order.objects.get()
        self.assertEqual((order.amount, order.currency, order.status), (109900, "INR", "pending"))
        self.assertRedirects(r, f"/audit/pay/{order.token}", fetch_redirect_response=False)
        sent = post.call_args.kwargs["json"]
        self.assertEqual((sent["amount"], sent["currency"], sent["reference_id"]), (109900, "INR", order.reference))
        self.assertFalse(sent["accept_partial"])
        self.assertTrue(sent["callback_url"].startswith("https://testserver/audit/callback"))
        self.assertTrue(post.call_args.args[0].startswith("https://"))
        page = self.get(r["Location"])
        self.assertContains(page, 'href="https://rzp.io/i/AbC123"')
        self.assertEqual(page["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(page["Cache-Control"], "no-store")

    @mock.patch("core.security.verify_turnstile", return_value=True)
    @mock.patch("core.razorpay.httpx.post")
    def test_currency_whitelist_on_order(self, post, _captcha):
        r = self.post("/audit", {**ORDER_FORM, "currency": "EUR"})
        self.assertEqual(r["Location"], "/audit?error=invalid")
        self.assertEqual(Order.objects.count(), 0)
        post.assert_not_called()

    @mock.patch("core.security.verify_turnstile", return_value=True)
    @mock.patch("core.razorpay.httpx.post")
    def test_terms_required(self, post, _captcha):
        r = self.post("/audit", {k: v for k, v in ORDER_FORM.items() if k != "terms"})
        self.assertEqual(r["Location"], "/audit?error=terms")
        post.assert_not_called()

    @mock.patch("core.razorpay.httpx.post")
    def test_order_needs_captcha_and_blocks_honeypot(self, post):
        with mock.patch("core.security.httpx.post") as captcha:
            captcha.return_value.json.return_value = {"success": False}
            r = self.post("/audit", ORDER_FORM)
        self.assertEqual(r["Location"], "/audit?error=captcha")
        r = self.post("/audit", {**ORDER_FORM, "company_url": "http://spam"})
        self.assertEqual(r["Location"], "/audit?error=captcha")
        post.assert_not_called()

    @mock.patch("core.security.verify_turnstile", return_value=True)
    @mock.patch("core.razorpay.httpx.post",
                side_effect=[link_response(link_id=f"plink_RateLink{i}") for i in range(5)])
    def test_order_rate_limited(self, _post, _captcha):
        for _ in range(5):
            self.post("/audit", ORDER_FORM)
        r = self.post("/audit", ORDER_FORM)
        self.assertEqual(r.status_code, 429)
        self.assertTrue(0 < int(r["Retry-After"]) <= 3600)

    @mock.patch("core.security.verify_turnstile", return_value=True)
    def test_unexpected_razorpay_responses_are_refused(self, _captcha):
        bad = [link_response(order_amount=1), mock.Mock(status_code=500)]
        evil = link_response()
        evil.json.return_value = {**evil.json.return_value, "short_url": "https://evil.example/pay"}
        for response in bad + [evil]:
            with mock.patch("core.razorpay.httpx.post", return_value=response):
                r = self.post("/audit", ORDER_FORM)
            self.assertEqual(r["Location"], "/audit?error=payment")
        self.assertFalse(Order.objects.exclude(razorpay_link_id=None).exists())

    def test_order_page_renders_with_form_protections(self):
        html = self.get("/audit?cur=usd").content.decode()
        self.assertIn("$10.99", html)
        self.assertIn('name="csrfmiddlewaretoken"', html)
        self.assertIn("cf-turnstile", html)
        self.assertIn('class="hp"', html)
        self.assertNotIn('name="amount"', html)


class WebhookTests(Base):
    def test_valid_webhook_marks_order_paid(self):
        order = self.make_order()
        r = self.webhook(self.paid_event(order))
        self.assertEqual(r.status_code, 200)
        order.refresh_from_db()
        self.assertEqual((order.status, order.razorpay_payment_id), ("paid", "pay_TestPay456"))
        self.assertIsNotNone(order.paid_at)
        self.assertEqual(WebhookEvent.objects.get().outcome, "paid")

    def test_fake_signature_rejected(self):
        order = self.make_order()
        for sig in ("", "0" * 64, sign("wrong-secret", json.dumps(self.paid_event(order)).encode())):
            r = self.webhook(self.paid_event(order), signature=sig)
            self.assertEqual(r.status_code, 400)
        order.refresh_from_db()
        self.assertEqual(order.status, "pending")
        self.assertEqual(WebhookEvent.objects.count(), 0)

    def test_tampered_body_rejected(self):
        order = self.make_order()
        good = json.dumps(self.paid_event(order, amount=1)).encode()
        sig = sign(settings.RAZORPAY_WEBHOOK_SECRET, good)
        tampered = json.dumps(self.paid_event(order)).encode()
        r = self.client.post("/webhooks/razorpay", tampered, content_type="application/json", secure=True,
                             HTTP_X_RAZORPAY_SIGNATURE=sig, HTTP_X_RAZORPAY_EVENT_ID="evt_x")
        self.assertEqual(r.status_code, 400)

    def test_replayed_webhook_ignored(self):
        order = self.make_order()
        self.webhook(self.paid_event(order), event_id="evt_same")
        Order.objects.filter(pk=order.pk).update(status="pending", razorpay_payment_id="")   # detect re-processing
        r = self.webhook(self.paid_event(order), event_id="evt_same")
        self.assertEqual(r.content, b"duplicate")
        order.refresh_from_db()
        self.assertEqual(order.status, "pending")
        self.assertEqual(WebhookEvent.objects.count(), 1)

    def test_amount_mismatch_rejected(self):
        order = self.make_order()
        self.webhook(self.paid_event(order, amount=100))
        order.refresh_from_db()
        self.assertEqual(order.status, "rejected")
        self.assertEqual(WebhookEvent.objects.get().outcome, "mismatch")

    def test_currency_mismatch_and_uncaptured_payment_rejected(self):
        a = self.make_order()
        self.webhook(self.paid_event(a, currency="USD"), event_id="evt_a")
        b = self.make_order(razorpay_link_id="plink_OtherLink99")
        self.webhook(self.paid_event(b, payment_status="authorized"), event_id="evt_b")
        self.assertEqual(sorted(Order.objects.values_list("status", flat=True)), ["rejected", "rejected"])

    def test_unknown_order_and_other_events_do_nothing(self):
        order = self.make_order()
        event = self.paid_event(order)
        event["payload"]["payment_link"]["entity"]["reference_id"] = "tnl_" + "0" * 24
        self.webhook(event, event_id="evt_unknown")
        self.webhook({"event": "payment.failed", "payload": {}}, event_id="evt_other")
        order.refresh_from_db()
        self.assertEqual(order.status, "pending")
        self.assertEqual(sorted(WebhookEvent.objects.values_list("outcome", flat=True)), ["ignored", "unknown_order"])

    def test_missing_event_id_and_oversized_body_rejected(self):
        order = self.make_order()
        body = json.dumps(self.paid_event(order)).encode()
        r = self.client.post("/webhooks/razorpay", body, content_type="application/json", secure=True,
                             HTTP_X_RAZORPAY_SIGNATURE=sign(settings.RAZORPAY_WEBHOOK_SECRET, body))
        self.assertEqual(r.status_code, 400)
        big = b"{" + b" " * (70 * 1024) + b"}"
        r = self.client.post("/webhooks/razorpay", big, content_type="application/json", secure=True,
                             HTTP_X_RAZORPAY_SIGNATURE=sign(settings.RAZORPAY_WEBHOOK_SECRET, big),
                             HTTP_X_RAZORPAY_EVENT_ID="evt_big")
        self.assertEqual(r.status_code, 413)

    def test_webhook_only_accepts_post(self):
        self.assertEqual(self.get("/webhooks/razorpay").status_code, 405)


class CallbackTests(Base):
    def callback(self, order, status="paid", payment_id="pay_TestPay456", signature=None):
        msg = f"{order.razorpay_link_id}|{order.reference}|{status}|{payment_id}".encode()
        sig = signature if signature is not None else sign(settings.RAZORPAY_KEY_SECRET, msg)
        return self.get("/audit/callback", data={
            "razorpay_payment_id": payment_id, "razorpay_payment_link_id": order.razorpay_link_id,
            "razorpay_payment_link_reference_id": order.reference,
            "razorpay_payment_link_status": status, "razorpay_signature": sig})

    def test_valid_callback_redirects_to_report_but_does_not_mark_paid(self):
        order = self.make_order()
        r = self.callback(order)
        self.assertRedirects(r, f"/audit/r/{order.token}", fetch_redirect_response=False)
        order.refresh_from_db()
        self.assertEqual(order.status, "pending")
        page = self.get(r["Location"])
        self.assertContains(page, "Waiting for payment confirmation")
        self.assertContains(page, 'http-equiv="refresh"')

    def test_fake_callback_signature_rejected(self):
        order = self.make_order()
        self.assertEqual(self.callback(order, signature="0" * 64).status_code, 400)
        self.assertEqual(self.callback(order, signature="").status_code, 400)
        forged = sign("wrong", f"{order.razorpay_link_id}|{order.reference}|paid|pay_TestPay456".encode())
        self.assertEqual(self.callback(order, signature=forged).status_code, 400)

    def test_callback_rejects_malformed_values(self):
        order = self.make_order()
        self.assertEqual(self.callback(order, payment_id="<script>").status_code, 400)
        self.assertEqual(self.callback(order, status="hacked").status_code, 400)

    def test_signature_helper_matches_razorpay_format(self):
        msg = b"plink_A|tnl_ref|paid|pay_B"
        self.assertTrue(razorpay.verify_callback_signature(
            "plink_A", "tnl_ref", "paid", "pay_B", sign(settings.RAZORPAY_KEY_SECRET, msg)))


class ReportTests(Base):
    def open_report(self, order):
        """First visit queues the background job; it runs once the request's transaction commits (as in
        production, where the worker picks it up). The second visit shows the result."""
        with self.captureOnCommitCallbacks(execute=True):
            first = self.get(f"/audit/r/{order.token}")
        self.assertContains(first, "Writing your report")
        return self.get(f"/audit/r/{order.token}")

    def test_report_tokens_are_not_guessable(self):
        tokens = {new_report_token() for _ in range(200)}
        self.assertEqual(len(tokens), 200)
        self.assertTrue(all(len(t) >= 43 for t in tokens))          # 32 random bytes, url-safe base64
        order = self.make_order()
        self.assertGreaterEqual(len(order.token), 43)
        self.assertNotEqual(order.token, str(order.pk))
        self.assertFalse(order.token.isdigit())                     # random, not derived from the id
        self.assertEqual(self.get("/audit/r/short").status_code, 404)
        self.assertEqual(self.get("/audit/r/" + "a" * 43).status_code, 404)
        self.assertEqual(self.get(f"/audit/r/{order.pk}").status_code, 404)
        self.assertEqual(self.get("/audit/pay/" + "a" * 43).status_code, 404)

    @mock.patch("core.report.llm.structured", return_value=PLAN)
    @mock.patch("core.report.run_audit", return_value=dict(AUDIT))
    def test_report_generated_once_and_saved(self, audit, claude):
        order = self.make_order(status="paid")
        r = self.open_report(order)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Turn on HTTPS")
        self.assertContains(r, "One main heading.")
        self.assertContains(r, "&lt;script&gt;x&lt;/script&gt;")   # autoescaped Claude output
        self.assertNotContains(r, "<b>http</b>")                     # autoescaped scan output
        self.assertEqual(r["X-Robots-Tag"], "noindex, nofollow")
        audit.assert_called_once_with("example.com", public=True)   # SSRF guard on
        self.assertEqual(claude.call_args.kwargs["model"], "claude-haiku-5-5")
        self.get(f"/audit/r/{order.token}")
        self.assertEqual((audit.call_count, claude.call_count), (1, 1))   # generated once
        order.refresh_from_db()
        self.assertEqual(order.report, PLAN)
        self.assertNotIn("page_text", order.audit_data)

    @mock.patch("core.report.llm.structured")
    @mock.patch("core.report.run_audit")
    def test_unpaid_orders_get_no_report(self, audit, claude):
        for status in ("pending", "rejected"):
            order = self.make_order(status=status, razorpay_link_id=f"plink_{status}Link1")
            r = self.get(f"/audit/r/{order.token}")
            self.assertEqual(r.status_code, 200)
            self.assertNotContains(r, "YOUR FIX PLAN")
        audit.assert_not_called()
        claude.assert_not_called()

    @mock.patch("core.report.llm.structured")
    @mock.patch("core.report.run_audit", return_value=dict(AUDIT))
    def test_incomplete_plan_is_not_saved(self, _audit, claude):
        claude.return_value = {**PLAN, "explanations": PLAN["explanations"][:1]}
        order = self.make_order(status="paid")
        r = self.open_report(order)
        self.assertContains(r, "didn&#39;t cover every check")
        order.refresh_from_db()
        self.assertIsNone(order.report)
        self.assertEqual(order.report_error, "plan_incomplete")
        self.assertEqual(claude.call_count, tasks.MAX_ATTEMPTS, "retried automatically before giving up")

    @mock.patch("core.report.llm.structured")
    @mock.patch("core.report.run_audit", return_value={"url": "https://x.test", "score": 0, "checks": [],
                                                       "error": "Could not fetch page (no response)"})
    def test_unreachable_site_shows_retry_without_saving(self, _audit, claude):
        order = self.make_order(status="paid")
        r = self.open_report(order)
        self.assertContains(r, "couldn&#39;t load your website")
        self.assertContains(r, "?retry=1")
        self.assertNotContains(r, "Traceback")
        claude.assert_not_called()
        order.refresh_from_db()
        self.assertIsNone(order.report)
        self.assertEqual(order.report_attempts, 1, "a site that can't be loaded isn't retried automatically")

    def test_robots_disallows_private_paths(self):
        robots = self.get("/robots.txt").content.decode()
        for p in ("/audit/r/", "/audit/pay/", "/audit/callback", "/webhooks/"):
            self.assertIn(f"Disallow: {p}", robots)


class LegalPagesTests(Base):
    def test_legal_pages_are_public_and_marked_draft(self):
        for path in ("/terms", "/privacy", "/refunds", "/contact"):     # /contact: the business details card
            r = self.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertContains(r, "Draft – owner to review")
        self.assertEqual(self.get("/cookies").status_code, 404)
        home = self.get("/").content.decode()
        for path in ("/terms", "/privacy", "/refunds", "/contact"):
            self.assertIn(f'href="{path}"', home)

    def test_privacy_policy_states_the_real_retention_periods_and_every_cookie(self):
        from django.conf import settings
        with self.settings(RETENTION_DAYS={**settings.RETENTION_DAYS, "leads": 123}):
            r = self.get("/privacy")
        self.assertContains(r, "Free-check results and messages: 123 days.")
        for cookie in ("(sessionid)", "(csrftoken)", "(messages)", "(cur)", "__cf_bm"):
            self.assertContains(r, cookie)
        self.assertContains(r, 'href="/account/data/"')

    @mock.patch("core.security.verify_turnstile", return_value=True)
    def test_contact_page_form_returns_to_contact_page(self, _captcha):
        r = self.post("/contact", {"email": "a@example.com", "back": "contact", "cf-turnstile-response": "t"})
        self.assertEqual(r["Location"], "/contact?sent=1")
        r = self.post("/contact", {"email": "a@example.com", "back": "https://evil.example", "cf-turnstile-response": "t"})
        self.assertEqual(r["Location"], "/contact?sent=1")        # never sent to a URL from the request

    def test_contact_page_preselects_only_known_plans(self):
        r = self.get("/contact?plan=Pro+%E2%80%93+Yearly")
        self.assertContains(r, '<option value="Pro – Yearly" selected>')
        r = self.get("/contact?plan=%3Cscript%3E")
        self.assertNotContains(r, " selected>")
        self.assertNotContains(r, "<script>")
