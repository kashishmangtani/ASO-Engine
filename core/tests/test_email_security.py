"""Email security (docs/email-security.md): email is always encrypted, and the DNS checker catches missing or
unsafe SPF, DKIM and DMARC records. (Production refusing to start without SMTP is tested in test_settings.)"""
import importlib.util
import io
import json
from contextlib import redirect_stdout

import httpx2 as httpx
from django.conf import settings
from django.test import SimpleTestCase

spec = importlib.util.spec_from_file_location("check_email_dns", settings.BASE_DIR / "scripts" / "check_email_dns.py")
dns = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dns)

GOOD = {
    ("send.example.com", "TXT"): [(16, '"v=spf1 include:amazonses.com ~all"')],
    ("resend._domainkey.example.com", "TXT"): [(16, '"p=MIGfMA0GCSqGSIb3" "DQEBAQUAA4GNADCBiQKBgQ"')],
    ("_dmarc.example.com", "TXT"): [(16, '"v=DMARC1; p=quarantine; rua=mailto:dmarc@example.com"')],
}


def resolver(records):
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.scheme == "https"
        key = (request.url.params["name"], request.url.params["type"])
        answers = [{"name": key[0], "type": t, "data": d} for t, d in records.get(key, [])]
        return httpx.Response(200, content=json.dumps({"Status": 0, "Answer": answers}).encode())
    return httpx.Client(transport=httpx.MockTransport(handle))


def run(records, *extra):
    out = io.StringIO()
    with redirect_stdout(out):
        code = dns.main(["example.com", "--dkim-selector", "resend", "--spf-domain", "send.example.com",
                         "--spf-include", "amazonses.com", *extra], client=resolver(records))
    return code, out.getvalue()


class EmailEncryptionTests(SimpleTestCase):
    def test_email_is_always_encrypted(self):
        self.assertTrue(settings.EMAIL_USE_TLS or settings.EMAIL_USE_SSL)
        self.assertFalse(settings.EMAIL_USE_TLS and settings.EMAIL_USE_SSL)


class EmailDnsCheckerTests(SimpleTestCase):
    def test_good_records_pass(self):
        code, out = run(GOOD)
        self.assertEqual(code, 0, out)
        self.assertIn("All email DNS checks passed", out)

    def test_missing_records_fail(self):
        code, out = run({})
        self.assertEqual(code, 1)
        self.assertEqual(out.count("FAIL"), 3, out)

    def test_unsafe_or_duplicate_spf_fails(self):
        for record in ('"v=spf1 include:amazonses.com +all"', '"v=spf1 include:other.example -all"'):
            code, out = run({**GOOD, ("send.example.com", "TXT"): [(16, record)]})
            self.assertEqual(code, 1, record)
        code, out = run({**GOOD, ("send.example.com", "TXT"): [(16, '"v=spf1 -all"'), (16, '"v=spf1 ~all"')]})
        self.assertIn("need exactly one", out)

    def test_revoked_dkim_key_fails(self):
        code, out = run({**GOOD, ("resend._domainkey.example.com", "TXT"): [(16, '"v=DKIM1; p="')]})
        self.assertEqual(code, 1)
        self.assertIn("empty", out)

    def test_dmarc_without_reports_fails_and_monitor_only_is_flagged(self):
        code, out = run({**GOOD, ("_dmarc.example.com", "TXT"): [(16, '"v=DMARC1; p=none"')]})
        self.assertEqual(code, 1)
        self.assertIn("no rua=", out)
        self.assertIn("monitor-only", out)

    def test_refuses_anything_but_a_domain(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(dns.main(["https://evil.example/x", "--dkim-selector", "s"], client=resolver({})), 2)
            self.assertEqual(dns.main(["example.com"], client=resolver({})), 2)
