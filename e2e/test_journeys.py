"""The main journeys, in Chromium, Firefox and WebKit (production readiness items 22 and 23)."""
from unittest import mock

from allauth.account.models import EmailAddress
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, generate_totp_secret, hotp_value
from django.contrib.auth import get_user_model

from accounts.models import Membership, Organisation
from core.models import Lead, Order
from e2e.base import BrowserTestCase
from evals.cases import scan

User = get_user_model()
PASSWORD = "pw-e2e-journeys-123456"  # gitleaks:allow (made-up test password)
SITE = ("<html><head><title>Bright Smile Dental Clinic in Pune</title></head><body><h1>Bright Smile</h1>"
        + "<p>" + "Family dentistry in Pune since 2011. " * 40 + "</p></body></html>")


CHECK_LINKS = "a[href='#check']"       # the header button and the hero button both jump to the form
IN_VIEW = """sel => { const r = document.querySelector(sel).getBoundingClientRect();
                      return r.top >= 0 && r.bottom <= window.innerHeight; }"""


def first_screen_link(page):
    """The first free-check link fully visible without scrolling, or None."""
    height = page.viewport_size["height"]
    for link in page.locator(CHECK_LINKS).all():
        box = link.bounding_box() if link.is_visible() else None
        if box and box["y"] >= 0 and box["y"] + box["height"] <= height:
            return link
    return None


def customer(email, org_name="E2E Clinic"):
    user = User.objects.create_user(email, PASSWORD)
    EmailAddress.objects.create(user=user, email=email, primary=True, verified=True)
    Membership.objects.create(user=user, organisation=Organisation.objects.create(name=org_name),
                              role=Membership.Role.OWNER)
    return user


class JourneyTests(BrowserTestCase):
    def sign_in(self, page, email):
        page.goto(self.url("/account/login/"))
        page.fill("input[name=login]", email)
        page.fill("input[name=password]", PASSWORD)
        page.click("form >> text=Sign in")

    def test_free_check_is_up_front_and_runs(self):
        with mock.patch("core.views.run_audit", side_effect=lambda url, public: scan(SITE)):
            for i, name in enumerate(self.each_browser()):
                with self.subTest(browser=name):
                    page = self.page(name, viewport={"width": 1280, "height": 800})
                    page.goto(self.url("/"))
                    link = first_screen_link(page)
                    self.assertIsNotNone(link, "a free check button should be on the first screen")
                    link.click()
                    page.wait_for_function(IN_VIEW, arg="#check-website")
                    page.fill("#check-website", f"brightsmile{i}.example")
                    page.fill("#check-email", f"owner{i}@brightsmile.example")
                    page.locator("text=Run my free check").click()
                    page.wait_for_url("**/check/**")
                    self.assertRegex(page.locator(".score").inner_text(), r"^\d+\s*/\s*100$")
        self.assertEqual(Lead.objects.count(), len(list(self.each_browser())))

    def test_currency_switch_shows_rupees(self):
        for name in self.each_browser():
            with self.subTest(browser=name):
                page = self.page(name)
                page.goto(self.url("/"))
                page.locator(".switch-opt", has_text="INR").first.click()
                page.wait_for_url("**cur=inr**")
                self.assertIn("₹", page.locator("#pricing").inner_text())

    def test_sign_up_confirm_the_emailed_code_and_reach_the_dashboard(self):
        for i, name in enumerate(self.each_browser()):
            with self.subTest(browser=name):
                page = self.page(name)
                page.goto(self.url("/account/signup/"))
                page.fill("input[name=organisation]", f"New Clinic {i}")
                page.fill("input[name=email]", f"new{i}@clinic.example")
                page.fill("input[name=password1]", PASSWORD)
                page.check("input[name=terms]")
                page.click("text=Create account")
                page.wait_for_selector("input[name=code]")
                page.fill("input[name=code]", self.last_code())
                page.locator("input[name=code]").press("Enter")
                page.wait_for_url("**/app/**")
                self.assertTrue(EmailAddress.objects.get(email=f"new{i}@clinic.example").verified)

    def test_sign_in_with_two_factor(self):
        for i, name in enumerate(self.each_browser()):
            with self.subTest(browser=name):
                email = f"twofa{i}@clinic.example"
                user = customer(email)
                secret = generate_totp_secret()
                TOTP.activate(user, secret)
                page = self.page(name)
                self.sign_in(page, email)
                page.wait_for_selector("input[name=code]")
                self.assertNotIn("/app/", page.url)
                import time
                page.fill("input[name=code]", format_hotp_value(hotp_value(secret, int(time.time()) // 30)))
                page.locator("input[name=code]").press("Enter")
                page.wait_for_url("**/app/**")

    def test_order_a_paid_audit_up_to_the_payment_page(self):
        def payment_link(order, callback, description):       # Razorpay's answer, without calling Razorpay
            return f"plink_E2E{order.pk:011d}", f"https://rzp.io/i/e2e-{order.pk}"
        with mock.patch("core.razorpay.create_payment_link", side_effect=payment_link):
            for i, name in enumerate(self.each_browser()):
                with self.subTest(browser=name):
                    page = self.page(name)
                    page.goto(self.url("/audit"))
                    page.fill("#a-website", f"shop{i}.example")
                    page.fill("#a-email", f"buyer{i}@shop.example")
                    page.check("input[name=terms]")
                    page.click("text=Continue to secure payment")
                    page.wait_for_url("**/audit/pay/**")
                    order = Order.objects.get(email=f"buyer{i}@shop.example")
                    self.assertEqual(order.status, Order.Status.PENDING)
                    self.assertEqual(page.locator(f"a[href='{order.razorpay_link_url}']").count(), 1)

    def test_a_delayed_report_says_so_and_keeps_checking(self):
        order = Order.objects.create(email="paid@shop.example", website="shop.example", currency="USD", amount=7999,
                                     status=Order.Status.PAID, report_status=Order.ReportStatus.RETRYING)
        with mock.patch("core.tasks.queue_report"):
            for name in self.each_browser():
                with self.subTest(browser=name):
                    page = self.page(name)
                    page.goto(self.url(f"/audit/r/{order.token}"))
                    self.assertIn("delayed", page.locator("h1").inner_text())
                    self.assertEqual(page.locator("meta[http-equiv=refresh]").get_attribute("content"), "30")

    def test_download_my_data_then_close_the_account(self):
        for i, name in enumerate(self.each_browser()):
            with self.subTest(browser=name):
                email = f"leaving{i}@clinic.example"
                customer(email)
                page = self.page(name)
                self.sign_in(page, email)
                page.wait_for_url("**/app/**")
                page.goto(self.url("/account/data/"))
                page.click("text=Download as JSON")
                page.wait_for_url("**/account/reauthenticate/**")      # sensitive: asks for the password again
                page.fill("input[name=password]", PASSWORD)
                with page.expect_download() as download:
                    page.click("form >> text=Continue")
                self.assertTrue(download.value.suggested_filename.endswith(".json"))
                page.goto(self.url("/account/data/"))
                page.fill("#confirm", "DELETE")
                with page.expect_navigation():
                    page.click("text=Close my account")
                self.assertFalse(User.objects.filter(email=email).exists())
                page.goto(self.url("/app/"))
                self.assertIn("/account/login/", page.url)
