"""Rule 4 / checklist item 4: every limit on accounts answers 429 with a Retry-After header."""
from django.test import TestCase

from accounts.tests.test_accounts import HUMAN, PASSWORD, AccountMixin, make_user


class AccountRateLimitTests(AccountMixin, TestCase):
    def assert429(self, response, max_seconds):
        self.assertEqual(response.status_code, 429)
        self.assertTrue(0 < int(response["Retry-After"]) <= max_seconds, response["Retry-After"])
        self.assertContains(response, "Please wait a moment", status_code=429)

    def test_signup_is_limited_per_ip(self):
        for i in range(10):                       # ACCOUNT_RATE_LIMITS signup: 10/h per IP
            self.signup(email=f"person{i}@example.com", organisation=f"Clinic {i}")
        self.assert429(self.signup(email="one-more@example.com", organisation="Clinic X"), 3600)

    def test_password_reset_is_limited_per_email(self):
        make_user()
        for _ in range(3):                        # reset: 3/h per email
            self.post("/account/password/reset/", {"email": "owner@example.com", **HUMAN})
        self.assert429(self.post("/account/password/reset/", {"email": "owner@example.com", **HUMAN}), 3600)

    def test_emailed_sign_in_code_is_limited_per_email(self):
        """allauth refuses this one with a form message (like the failed sign-in lockout), not a 429 page."""
        from django.core import mail
        make_user()
        for _ in range(3):                        # login code: 3 per 15 minutes per email
            self.client.logout()
            self.post("/account/login/code/", {"email": "owner@example.com", **HUMAN})
        sent = len(mail.outbox)
        self.client.logout()
        response = self.post("/account/login/code/", {"email": "owner@example.com", **HUMAN})
        self.assertContains(response, "Too many failed login attempts")
        self.assertEqual(len(mail.outbox), sent, "no further code is emailed")

    def test_public_account_forms_are_limited_per_ip(self):
        for _ in range(30):                       # human_checked: 30/min per IP across the four forms
            self.login(password="wrong password here")
        self.assert429(self.login(), 60)


class DataRightsRateLimitTests(AccountMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user()
        self.client.force_login(self.user)
        self.assertEqual(self.post("/account/reauthenticate/", {"password": PASSWORD}).status_code, 302)

    def test_export_is_limited_per_user(self):
        for _ in range(5):
            self.assertEqual(self.post("/account/data/export/").status_code, 200)
        self.assert429(self.post("/account/data/export/"), 3600)

    def test_delete_is_limited_per_user(self):
        for _ in range(5):                        # without the DELETE confirmation nothing is deleted
            self.post("/account/delete/")
        self.assert429(self.post("/account/delete/"), 3600)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    assert429 = AccountRateLimitTests.assert429
