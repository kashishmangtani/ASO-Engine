"""Staging can't be mistaken for the live site, can't email real people, and has fake data (item 26)."""
from io import StringIO

from django.core import mail
from django.core.mail import EmailMessage, get_connection
from django.core.management import CommandError, call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings

from accounts.models import Organisation, User
from core.models import Lead, Order
from topnotch.mail import allowed

STAGING = dict(IS_STAGING=True, SITE_ENVIRONMENT="staging", STAGING_EMAIL_ALLOWLIST=["me@team.example", "@ourco.example"],
               STAGING_REAL_EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
HTTPS = {"secure": True}


class AllowListTests(SimpleTestCase):
    def test_exact_addresses_and_whole_domains(self):
        allow = ["me@team.example", "@ourco.example"]
        self.assertTrue(allowed("me@team.example", allow))
        self.assertTrue(allowed("ME@Team.Example", allow))
        self.assertTrue(allowed("Kim <kim@ourco.example>", allow))
        self.assertFalse(allowed("you@team.example", allow))
        self.assertFalse(allowed("kim@ourco.example.evil.test", allow))
        self.assertFalse(allowed("kim@sub.ourco.example", allow))
        self.assertFalse(allowed("a@b@ourco.example", allow))
        self.assertFalse(allowed("customer@gmail.com", []))

    @override_settings(**STAGING)
    def test_only_allowed_recipients_get_email_and_others_are_logged(self):
        backend = get_connection("topnotch.mail.StagingAllowListBackend")
        message = EmailMessage("Your code", "1234", "from@ourco.example",
                               ["customer@gmail.com", "me@team.example"], cc=["boss@ourco.example"],
                               bcc=["other@elsewhere.example"])
        with self.assertLogs("topnotch.mail", "WARNING") as logs:
            sent = backend.send_messages([message])
        self.assertEqual(sent, 1)
        out = mail.outbox[-1]
        self.assertEqual((out.to, out.cc, out.bcc), (["me@team.example"], ["boss@ourco.example"], []))
        self.assertEqual(out.subject, "[STAGING] Your code")
        self.assertIn("dropped 2 recipient", logs.output[0])
        self.assertNotIn("gmail", logs.output[0])                 # addresses are never logged
        self.assertEqual(message.to, ["customer@gmail.com", "me@team.example"])  # caller's message unchanged

    @override_settings(**{**STAGING, "STAGING_EMAIL_ALLOWLIST": []})
    def test_an_empty_list_sends_nothing(self):
        mail.outbox = []
        backend = get_connection("topnotch.mail.StagingAllowListBackend")
        with self.assertLogs("topnotch.mail", "WARNING"):
            self.assertEqual(backend.send_messages([EmailMessage("x", "y", "a@ourco.example", ["me@team.example"])]), 0)
        self.assertEqual(mail.outbox, [])


class StagingPagesTests(TestCase):
    def test_production_has_no_banner_and_normal_robots(self):
        page = self.client.get("/", **HTTPS)
        self.assertNotContains(page, "staging-banner")
        self.assertNotIn("X-Robots-Tag", page)
        robots = self.client.get("/robots.txt", **HTTPS).content.decode()
        self.assertNotIn("Disallow: /\n", robots.replace("Disallow: /app/", ""))

    @override_settings(**STAGING)
    def test_staging_shows_a_banner_and_is_never_indexed(self):
        for path in ("/", "/privacy", "/account/login/"):
            with self.subTest(path=path):
                page = self.client.get(path, **HTTPS)
                self.assertContains(page, 'class="staging-banner"')
                self.assertEqual(page["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(self.client.get("/robots.txt", **HTTPS).content, b"User-agent: *\nDisallow: /\n")


class SeedStagingTests(TestCase):
    def test_refuses_on_production(self):
        with self.assertRaisesMessage(CommandError, "only runs on staging"):
            call_command("seed_staging")
        self.assertFalse(User.objects.exists())

    @override_settings(**STAGING)
    def test_adds_fake_data_that_the_pages_can_show_and_reset_replaces_it(self):
        call_command("seed_staging", stdout=StringIO())
        self.assertEqual(Organisation.objects.count(), 3)
        users = User.objects.all()
        self.assertTrue(all(u.email.endswith("@seed.example.com") and not u.has_usable_password() for u in users))
        report = Order.objects.filter(status=Order.Status.PAID).first()
        page = Client().get(f"/audit/r/{report.token}", **HTTPS)
        self.assertContains(page, "Sample report written by seed_staging")
        with self.assertRaisesMessage(CommandError, "already there"):
            call_command("seed_staging", stdout=StringIO())
        call_command("seed_staging", "--reset", stdout=StringIO())
        self.assertEqual((Organisation.objects.count(), Order.objects.count(), Lead.objects.count()), (3, 6, 3))
