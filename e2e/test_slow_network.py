"""Slow connections (production readiness item 24): pages stay light, load on slow 3G, and forms can't be sent
twice. Throttling uses Chromium's DevTools protocol, so those tests run in Chromium only."""
from unittest import mock, skipUnless

from core.models import Order
from e2e.base import BROWSERS, BrowserTestCase

# Bytes the browser downloads from our server for each page (HTML, CSS, JS, fonts, images). Set from the sizes on
# 24 December 2026 plus about 20%. Raise one only on purpose, never to make a failing test pass.
# "/" raised on purpose on 29 December 2026 for the redesign's 3D layer (owner-approved design): web3d.js is about
# 690 KB here, where the test server sends files uncompressed, and about 190 KB as Caddy serves it (zstd/gzip).
# It loads after the page's load event and is skipped on Save-Data and 2G connections, so the slow-3G test below
# still measures the page without it. The video loads only when scrolled near, so it is not counted.
# Raised on purpose for the redesign (Playfair Display + Manrope, site.css): sign-in measured about 273,000 bytes
# uncompressed, of which about 90,000 is the Turnstile script; /privacy about 180,000. Old design: 221,539 / 155,508.
BUDGET = {"/": 900_000, "/audit": 310_000, "/account/login/": 300_000, "/account/signup/": 300_000,
          "/privacy": 210_000}
SLOW_3G = {"offline": False, "latency": 400, "downloadThroughput": 400 * 1024 // 8,
           "uploadThroughput": 400 * 1024 // 8}
SLOW_3G_SECONDS = 20


@skipUnless("chromium" in BROWSERS, "throttling needs Chromium")
class SlowNetworkTests(BrowserTestCase):
    def throttled_page(self):
        page = self.page("chromium")
        cdp = page.context.new_cdp_session(page)
        cdp.send("Network.enable")
        cdp.send("Network.emulateNetworkConditions", SLOW_3G)
        return page

    def page_bytes(self, path):
        page = self.page("chromium")
        sizes = []
        page.on("requestfinished", lambda r: sizes.append(r.sizes()["responseBodySize"]))
        page.goto(self.url(path), wait_until="networkidle")
        return sum(sizes)

    def test_pages_stay_within_their_weight_budget(self):
        for path, budget in BUDGET.items():
            with self.subTest(path=path):
                size = self.page_bytes(path)
                print(f"\n  page weight {path}: {size:,} bytes (budget {budget:,})")
                self.assertLessEqual(size, budget, f"{path} downloads {size:,} bytes; budget {budget:,}")

    def test_home_and_sign_in_load_on_slow_3g(self):
        page = self.throttled_page()
        for path in ("/", "/account/login/"):
            with self.subTest(path=path):
                page.goto(self.url(path), wait_until="load", timeout=SLOW_3G_SECONDS * 1000)
                seconds = page.evaluate("performance.getEntriesByType('navigation')[0].loadEventEnd / 1000")
                print(f"\n  slow 3G load {path}: {seconds:.1f} s")
                self.assertTrue(page.locator("form").first.is_visible())

    def test_a_double_click_on_a_slow_connection_sends_the_order_once(self):
        link = ("plink_E2ESLOW000001", "https://rzp.io/i/e2e-slow")
        with mock.patch("core.razorpay.create_payment_link", return_value=link):
            page = self.throttled_page()
            page.goto(self.url("/audit"), timeout=SLOW_3G_SECONDS * 1000)
            page.fill("#a-website", "slow.example")
            page.fill("#a-email", "slow@shop.example")
            page.check("input[name=terms]")
            button = page.locator("text=Continue to secure payment")
            button.dblclick()
            page.keyboard.press("Enter")                       # and Enter, for good measure
            page.wait_for_url("**/audit/pay/**", timeout=SLOW_3G_SECONDS * 1000)
        self.assertEqual(Order.objects.filter(email="slow@shop.example").count(), 1)
