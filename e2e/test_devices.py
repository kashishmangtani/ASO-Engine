"""Phones and tablets (production readiness item 23): every public page fits the screen, the free check is
reachable, and buttons are big enough to tap. Real-device testing stays on the owner's list."""
from e2e.base import BROWSERS, BrowserTestCase
from e2e.test_journeys import IN_VIEW, first_screen_link

DEVICES = {"iPhone 15": "webkit", "Pixel 7": "chromium", "iPad (gen 7)": "webkit", "Galaxy S24": "chromium"}
PAGES = ["/", "/how-it-works", "/services", "/pricing", "/faq", "/contact", "/audit", "/account/login/",
         "/account/signup/", "/privacy"]


class DeviceTests(BrowserTestCase):
    def devices(self):
        for device, engine in DEVICES.items():
            if engine in BROWSERS:
                with self.subTest(device=device):
                    yield device, self.page(engine, **self._pw.devices[device])

    def test_no_page_scrolls_sideways(self):
        for device, page in self.devices():
            for path in PAGES:
                page.goto(self.url(path))
                overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                self.assertLessEqual(overflow, 1, f"{device} {path} is {overflow}px too wide")

    def test_free_check_is_one_tap_from_the_first_screen(self):
        for device, page in self.devices():
            page.goto(self.url("/"))
            link = first_screen_link(page)
            self.assertIsNotNone(link, f"{device}: no free check button on the first screen")
            self.assertGreaterEqual(link.bounding_box()["height"], 44, f"{device}: free check button too small to tap")
            link.tap()
            page.wait_for_function(IN_VIEW, arg="#check-website")
            button = page.locator("text=Run my free check").bounding_box()
            self.assertGreaterEqual(button["height"], 44, f"{device}: button too small to tap")

    def test_form_buttons_are_big_enough_to_tap(self):
        for device, page in self.devices():
            for path, label in (("/audit", "Continue to secure payment"), ("/account/login/", "Sign in"),
                                ("/account/signup/", "Create account")):
                page.goto(self.url(path))
                box = page.locator("form button", has_text=label).first.bounding_box()
                self.assertGreaterEqual(box["height"], 44, f"{device} {path}: '{label}' is {box['height']}px tall")
