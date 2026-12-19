"""Accounts, sign-in codes, password reset, 2FA and the staff rules, under production settings."""
import re
import time
from unittest import mock

from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import SECRET_SESSION_KEY, format_hotp_value, hotp_value
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, TransactionTestCase

from accounts.models import Membership, Organisation
from accounts.signals import AUTH_AT
from core.models import AuditLog

User = get_user_model()
PASSWORD = "correct horse battery staple"
HUMAN = {"cf-turnstile-response": "tok"}


def code_from_last_email() -> str:
    match = re.search(r"\n\n([A-Z0-9-]{4,12})\n\n", mail.outbox[-1].body)
    assert match, mail.outbox[-1].body
    return match.group(1)


def make_user(email="owner@example.com", password=PASSWORD, verified=True, **extra):
    user = User.objects.create_user(email, password, **extra)
    EmailAddress.objects.create(user=user, email=email, primary=True, verified=verified)
    return user


class AccountMixin:
    def setUp(self):
        cache.clear()
        patcher = mock.patch("accounts.views.verify_turnstile", return_value=True)
        self.captcha = patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, path, **kw):
        return self.client.get(path, secure=True, **kw)

    def post(self, path, data=None, **kw):
        return self.client.post(path, data or {}, secure=True, **kw)

    def signup(self, email="new@example.com", organisation="Back Bay Dental", **extra):
        data = {"organisation": organisation, "email": email, "password1": PASSWORD, "terms": "on", **HUMAN, **extra}
        return self.post("/account/signup/", data)

    def login(self, email="owner@example.com", password=PASSWORD):
        return self.post("/account/login/", {"login": email, "password": password, **HUMAN})


class AccountTestCase(AccountMixin, TestCase):
    pass


class CommittingTestCase(AccountMixin, TransactionTestCase):
    """allauth sends 2FA signals and emails after the transaction commits, so these tests commit."""


class SignupTests(AccountTestCase):
    def test_signup_creates_user_organisation_and_owner_membership(self):
        response = self.signup()
        self.assertRedirects(response, "/account/confirm-email/", fetch_redirect_response=False)
        user = User.objects.get(email="new@example.com")
        membership = Membership.objects.get(user=user)
        self.assertEqual(membership.role, Membership.Role.OWNER)
        self.assertEqual(membership.organisation.name, "Back Bay Dental")
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(AuditLog.objects.filter(action="signup", actor=user).exists())

    def test_email_must_be_confirmed_with_the_emailed_code(self):
        self.signup()
        self.assertNotIn("_auth_user_id", self.client.session)
        response = self.post("/account/confirm-email/", {"code": code_from_last_email()})
        self.assertRedirects(response, "/app/", fetch_redirect_response=False)
        self.assertTrue(EmailAddress.objects.get(email="new@example.com").verified)
        self.assertIn(AUTH_AT, self.client.session)
        self.assertContains(self.get("/app/"), "Back Bay Dental")

    def test_existing_email_gets_no_second_account_and_no_hint(self):
        make_user("taken@example.com")
        response = self.signup(email="TAKEN@example.com", organisation="Someone Else")
        self.assertRedirects(response, "/account/confirm-email/", fetch_redirect_response=False)
        self.assertEqual(User.objects.filter(email__iexact="taken@example.com").count(), 1)
        self.assertFalse(Organisation.objects.filter(name="Someone Else").exists())

    def test_terms_password_length_and_field_limits_are_enforced(self):
        self.signup(terms="")
        self.signup(email="short@example.com", password1="short")
        self.signup(email="long@example.com", organisation="x" * 121)
        self.assertFalse(User.objects.exists())

    def test_captcha_and_honeypot_block_bots_before_allauth(self):
        self.captcha.return_value = False
        response = self.signup()
        self.assertRedirects(response, "/account/signup/", fetch_redirect_response=False)
        self.captcha.return_value = True
        self.signup(company_url="http://spam.example")
        self.assertFalse(User.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_signup_page_is_ours_with_csrf_captcha_and_honeypot(self):
        response = self.get("/account/signup/")
        html = response.content.decode()
        for needle in ('name="csrfmiddlewaretoken"', 'class="cf-turnstile"', 'name="company_url"',
                       'maxlength="120"', 'Create your <em>account</em>'):
            self.assertIn(needle, html)
        self.assertNotIn("<script>", html)
        self.assertFalse([t.name for t in response.templates if t.name and t.name.startswith("account/")])


class LoginTests(AccountTestCase):
    def test_password_login_and_audit(self):
        user = make_user()
        response = self.login()
        self.assertRedirects(response, "/app/", fetch_redirect_response=False)
        self.assertTrue(AuditLog.objects.filter(action="login", actor=user).exists())

    def test_wrong_password_is_logged_without_the_password(self):
        make_user()
        response = self.login(password="wrong password here")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        entry = AuditLog.objects.get(action="login_failed")
        self.assertEqual(entry.detail, {"email": "owner@example.com"})
        self.assertNotIn("wrong password", str(entry.detail))

    def test_failed_logins_are_rate_limited_per_email(self):
        make_user()
        for _ in range(5):
            self.login(password="wrong password here")
        response = self.login()  # even the right password is refused for a while
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(response, "Too many failed login attempts")

    def test_unverified_email_cannot_sign_in(self):
        make_user(verified=False)
        self.login()
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_by_emailed_code(self):
        user = make_user()
        response = self.post("/account/login/code/", {"email": "owner@example.com", **HUMAN})
        self.assertRedirects(response, "/account/login/code/confirm/", fetch_redirect_response=False)
        response = self.post("/account/login/code/confirm/", {"code": code_from_last_email()})
        self.assertRedirects(response, "/app/", fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_unknown_email_for_code_looks_the_same(self):
        response = self.post("/account/login/code/", {"email": "nobody@example.com", **HUMAN})
        self.assertRedirects(response, "/account/login/code/confirm/", fetch_redirect_response=False)

    def test_password_reset_by_code(self):
        user = make_user()
        self.post("/account/password/reset/", {"email": "owner@example.com", **HUMAN})
        response = self.post("/account/password/reset/confirm/", {"code": code_from_last_email()})
        self.assertRedirects(response, "/account/password/reset/complete/", fetch_redirect_response=False)
        new = "a brand new passphrase"
        self.post("/account/password/reset/complete/", {"password1": new, "password2": new})
        user.refresh_from_db()
        self.assertTrue(user.check_password(new))
        self.assertTrue(AuditLog.objects.filter(action="password_reset", actor=user).exists())

    def test_logout_needs_post(self):
        make_user()
        self.login()
        self.assertContains(self.get("/account/logout/"), "Sign <em>out</em>?")
        self.assertIn("_auth_user_id", self.client.session)
        self.post("/account/logout/")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_session_cookie_is_secure_and_host_only(self):
        make_user()
        response = self.login()
        cookie = response.cookies["__Host-sessionid"]
        self.assertTrue(cookie["secure"])
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")


class TwoFactorTests(CommittingTestCase):
    def activate_totp(self):
        # Turning 2FA on asks for the password again first (allauth reauthentication).
        response = self.get("/account/2fa/totp/activate/")
        if response.status_code == 302 and response["Location"].startswith("/account/reauthenticate/"):
            self.post(response["Location"], {"password": PASSWORD})
            self.get("/account/2fa/totp/activate/")
        secret = self.client.session[SECRET_SESSION_KEY]
        code = format_hotp_value(hotp_value(secret, int(time.time()) // 30))
        return self.post("/account/2fa/totp/activate/", {"code": code})

    def test_activate_totp_encrypts_secrets_and_makes_recovery_codes(self):
        user = make_user()
        self.login()
        response = self.activate_totp()
        self.assertRedirects(response, "/account/2fa/recovery-codes/", fetch_redirect_response=False)
        totp = Authenticator.objects.get(user=user, type=Authenticator.Type.TOTP)
        self.assertTrue(totp.data["secret"].startswith("f1:"))
        codes = Authenticator.objects.get(user=user, type=Authenticator.Type.RECOVERY_CODES)
        self.assertEqual(len(codes.wrap().get_unused_codes()), 10)
        self.assertTrue(AuditLog.objects.filter(action="2fa_added", actor=user).exists())
        page = self.get("/account/2fa/recovery-codes/")
        self.assertContains(page, codes.wrap().get_unused_codes()[0])

    def test_sign_in_then_needs_the_second_factor(self):
        user = make_user()
        self.login()
        self.activate_totp()
        recovery = Authenticator.objects.get(user=user, type=Authenticator.Type.RECOVERY_CODES).wrap()
        self.post("/account/logout/")
        response = self.login()
        self.assertRedirects(response, "/account/2fa/authenticate/", fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.post("/account/2fa/authenticate/", {"code": "000000"})
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(AuditLog.objects.filter(action="2fa_failed", actor=user).exists())
        response = self.post("/account/2fa/authenticate/", {"code": recovery.get_unused_codes()[0]})
        self.assertRedirects(response, "/app/", fetch_redirect_response=False)

    def test_email_code_sign_in_still_needs_the_second_factor(self):
        make_user()
        self.login()
        self.activate_totp()
        self.post("/account/logout/")
        self.post("/account/login/code/", {"email": "owner@example.com", **HUMAN})
        response = self.post("/account/login/code/confirm/", {"code": code_from_last_email()})
        self.assertRedirects(response, "/account/2fa/authenticate/", fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)


class StaffTests(CommittingTestCase):
    def test_staff_must_set_up_2fa_before_anything_else(self):
        make_user("staff@example.com", is_staff=True)
        self.login("staff@example.com")
        self.assertRedirects(self.get("/app/"), "/account/2fa/totp/activate/", fetch_redirect_response=False)
        self.assertRedirects(self.get("/account/"), "/account/2fa/totp/activate/", fetch_redirect_response=False)
        # Confirming their password and setting up 2FA are still allowed.
        response = self.get("/account/2fa/totp/activate/")
        self.assertTrue(response["Location"].startswith("/account/reauthenticate/"))
        self.assertEqual(self.get(response["Location"]).status_code, 200)
        self.post(response["Location"], {"password": PASSWORD})
        self.assertContains(self.get("/account/2fa/totp/activate/"), "Staff accounts must turn on two-factor")

    def test_staff_cannot_turn_2fa_off(self):
        user = make_user("staff@example.com", is_staff=True)
        self.login("staff@example.com")
        TwoFactorTests.activate_totp(self)
        self.assertEqual(self.get("/app/").status_code, 200)
        self.post("/account/2fa/totp/deactivate/")
        self.assertTrue(Authenticator.objects.filter(user=user, type=Authenticator.Type.TOTP).exists())

    def test_staff_sessions_end_after_12_hours(self):
        make_user("staff@example.com", is_staff=True)
        self.login("staff@example.com")
        session = self.client.session
        session[AUTH_AT] = int(time.time()) - 12 * 3600 - 1
        session.save()
        response = self.get("/app/")
        self.assertRedirects(response, "/account/login/?next=%2Fapp%2F", fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(AuditLog.objects.filter(action="staff_session_expired").exists())
