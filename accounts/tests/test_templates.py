"""Every allauth page we can show is our own Jinja2 template, never allauth's default design."""
from pathlib import Path

import allauth
from django.conf import settings
from django.template import engines
from django.test import SimpleTestCase

ALLAUTH_TEMPLATES = Path(allauth.__file__).parent / "templates"
# allauth pages our settings never show: phones, passkeys/security keys, link-based email
# confirmation and reset (we use codes), multiple-email management, "trust this browser", sign-up closed.
NOT_USED = {
    "account/confirm_phone_verification_code.html", "account/phone_change.html",
    "account/signup_by_passkey.html", "account/signup_closed.html", "account/email.html",
    "account/email_confirm.html", "account/password_reset_done.html", "account/verified_email_required.html",
    "mfa/trust.html",
}


class TemplateCoverageTests(SimpleTestCase):
    def test_jinja2_is_tried_first(self):
        self.assertEqual(settings.TEMPLATES[0]["BACKEND"], "django.template.backends.jinja2.Jinja2")

    def test_every_shown_allauth_page_has_our_template(self):
        ours = Path(settings.TEMPLATES[0]["DIRS"][0])
        missing = []
        for path in ALLAUTH_TEMPLATES.glob("*/**/*.html"):
            name = path.relative_to(ALLAUTH_TEMPLATES).as_posix()
            if not name.startswith(("account/", "mfa/")) or name in NOT_USED:
                continue
            if "/snippets/" in name or "/webauthn/" in name or path.name.startswith("base"):
                continue
            if not (ours / name).exists():
                missing.append(name)
        self.assertEqual(missing, [])

    def test_our_templates_load_in_jinja2_with_autoescape(self):
        env = engines["jinja2"].env
        self.assertTrue(env.autoescape)
        ours = Path(settings.TEMPLATES[0]["DIRS"][0])
        for path in [*ours.glob("account/*.html"), *ours.glob("mfa/**/*.html"), *ours.glob("app/*.html")]:
            env.get_template(path.relative_to(ours).as_posix())  # syntax errors fail here
