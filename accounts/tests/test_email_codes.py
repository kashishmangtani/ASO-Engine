"""Emailed codes (verification, password reset) expire, work once and lock after 3 wrong tries; a reset or a password
change signs out the person's other sessions (production readiness items 8 and 9)."""
import time
from unittest import mock

from allauth.account.models import EmailAddress
from django.conf import settings
from django.core import mail
from django.test import Client

from accounts.tests.test_accounts import HUMAN, PASSWORD, AccountTestCase, code_from_last_email, make_user

LATER = 15 * 60 + 5     # just past the 15-minute lifetime


def wrong(code: str) -> str:
    return code[:-1] + ("0" if code[-1] != "0" else "1")


class CodeSettingsTests(AccountTestCase):
    def test_lifetimes_and_attempts_are_set_explicitly(self):
        self.assertEqual(settings.ACCOUNT_EMAIL_VERIFICATION_BY_CODE_TIMEOUT, 900)
        self.assertEqual(settings.ACCOUNT_PASSWORD_RESET_BY_CODE_TIMEOUT, 900)
        self.assertEqual(settings.ACCOUNT_LOGIN_BY_CODE_TIMEOUT, 900)
        for name in ("EMAIL_VERIFICATION", "PASSWORD_RESET", "LOGIN"):
            self.assertEqual(getattr(settings, f"ACCOUNT_{name}_BY_CODE_MAX_ATTEMPTS"), 3)


class VerificationCodeTests(AccountTestCase):
    def test_expired_code_is_refused(self):
        self.signup()
        code = code_from_last_email()
        with mock.patch("time.time", return_value=time.time() + LATER):
            self.post("/account/confirm-email/", {"code": code})
        self.assertFalse(EmailAddress.objects.get(email="new@example.com").verified)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_three_wrong_tries_cancel_the_code(self):
        self.signup()
        code = code_from_last_email()
        for _ in range(3):
            self.post("/account/confirm-email/", {"code": wrong(code)})
        self.post("/account/confirm-email/", {"code": code})        # the right code is now refused too
        self.assertFalse(EmailAddress.objects.get(email="new@example.com").verified)


class ResetCodeTests(AccountTestCase):
    def start_reset(self):
        self.post("/account/password/reset/", {"email": "owner@example.com", **HUMAN})
        return code_from_last_email()

    def test_expired_reset_code_is_refused(self):
        make_user()
        code = self.start_reset()
        with mock.patch("time.time", return_value=time.time() + LATER):
            response = self.post("/account/password/reset/confirm/", {"code": code})
        self.assertNotEqual(response.get("Location"), "/account/password/reset/complete/")

    def test_three_wrong_tries_cancel_the_reset_code(self):
        make_user()
        code = self.start_reset()
        for _ in range(3):
            self.post("/account/password/reset/confirm/", {"code": wrong(code)})
        response = self.post("/account/password/reset/confirm/", {"code": code})
        self.assertNotEqual(response.get("Location"), "/account/password/reset/complete/")

    def test_a_reset_code_works_once(self):
        user = make_user()
        code = self.start_reset()
        self.post("/account/password/reset/confirm/", {"code": code})
        self.post("/account/password/reset/complete/", {"password1": "first new passphrase",
                                                         "password2": "first new passphrase"})
        response = self.post("/account/password/reset/confirm/", {"code": code})
        self.assertNotEqual(response.get("Location"), "/account/password/reset/complete/")
        self.post("/account/password/reset/complete/", {"password1": "second passphrase x",
                                                         "password2": "second passphrase x"})
        user.refresh_from_db()
        self.assertTrue(user.check_password("first new passphrase"))

    def test_reset_signs_out_every_other_session(self):
        user = make_user()
        laptop = Client()
        laptop.post("/account/login/", {"login": "owner@example.com", "password": PASSWORD, **HUMAN}, secure=True)
        self.assertEqual(laptop.get("/app/", secure=True).status_code, 200)
        code = self.start_reset()
        self.post("/account/password/reset/confirm/", {"code": code})
        self.post("/account/password/reset/complete/", {"password1": "a brand new passphrase",
                                                         "password2": "a brand new passphrase"})
        user.refresh_from_db()
        self.assertTrue(user.check_password("a brand new passphrase"))
        self.assertEqual(laptop.get("/app/", secure=True).status_code, 302, "the old session must be signed out")


class PasswordChangeTests(AccountTestCase):
    def test_change_keeps_this_session_and_signs_out_the_others(self):
        make_user()
        laptop = Client()
        laptop.post("/account/login/", {"login": "owner@example.com", "password": PASSWORD, **HUMAN}, secure=True)
        self.login()
        new = "another new passphrase"
        response = self.post("/account/password/change/", {"oldpassword": PASSWORD, "password1": new, "password2": new})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.get("/app/").status_code, 200, "the person who changed it stays signed in")
        self.assertEqual(laptop.get("/app/", secure=True).status_code, 302, "every other session is signed out")
        self.assertTrue(any("password" in m.subject.lower() for m in mail.outbox), "a 'password changed' email")
