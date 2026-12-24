"""Browser tests with Playwright (production readiness items 22-24).

They run only when E2E=1 (they need the browsers from `playwright install`):

    E2E=1 DJANGO_SETTINGS_MODULE=topnotch.settings_test python manage.py test e2e

E2E_BROWSERS picks the engines (default "chromium,firefox,webkit").

How the tests stay close to production and away from outside services:
- The app runs with the production settings (topnotch.settings_test) on Django's live test server, served over real
  HTTPS with a throwaway self-signed certificate made at start-up, so HTTPS redirects, __Host- secure cookies, CSRF
  origin checks and HSTS behave as they do live (WebKit, like Safari, never sends secure cookies over plain HTTP).
- Every request that isn't to the live server is answered by a stand-in or refused: the Turnstile widget is a small
  script that fills in a test token, and the server-side check accepts only that token. Razorpay's payment-link call
  and the website scanner are patched. Nothing is sent to Cloudflare, Razorpay, Anthropic or any website.
- Emails go to Django's in-memory outbox, where the tests read the codes.
"""
import datetime
import os
import re
import ssl
import tempfile
from pathlib import Path
from unittest import mock, skipUnless

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core import mail
from django.core.cache import cache
from django.core.servers.basehttp import ThreadedWSGIServer
from django.test.testcases import LiveServerThread, QuietWSGIRequestHandler
from django.utils.functional import classproperty

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")   # Playwright's sync API runs an event loop

ENABLED = os.environ.get("E2E") == "1"
BROWSERS = [b.strip() for b in os.environ.get("E2E_BROWSERS", "chromium,firefox,webkit").split(",") if b.strip()]
TOKEN = "e2e-turnstile-token"
TURNSTILE_STUB = f"""
(function () {{
  function fill() {{
    document.querySelectorAll('.cf-turnstile').forEach(function (box) {{
      if (box.querySelector('input[name="cf-turnstile-response"]')) return;
      var input = document.createElement('input');
      input.type = 'hidden'; input.name = 'cf-turnstile-response'; input.value = '{TOKEN}';
      box.appendChild(input);
    }});
  }}
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fill); else fill();
}})();
"""
CODE = re.compile(r"\b([A-Z0-9]{4}-[A-Z0-9]{4})\b")   # allauth codes look like ABCD-EFGH


def human(token, ip):
    return token == TOKEN


def _tls_context() -> ssl.SSLContext:
    """A self-signed certificate for localhost, made fresh for this test run and never written outside a temp dir."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(key, hashes.SHA256()))
    folder = Path(tempfile.mkdtemp(prefix="e2e-tls-"))
    (folder / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / "key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2      # no TLS 1.0/1.1, even on a test server
    context.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    return context


class _HttpsHandler(QuietWSGIRequestHandler):
    def get_environ(self):
        environ = super().get_environ()
        environ["HTTPS"] = "on"         # the request arrived over TLS: Django sees https, as behind Caddy
        return environ


class _HttpsServer(ThreadedWSGIServer):
    def handle_error(self, request, client_address):
        import sys
        if isinstance(sys.exc_info()[1], (ssl.SSLError, ConnectionError)):
            return                       # a browser dropped a connection (preconnects, cancelled loads): not a failure
        super().handle_error(request, client_address)


class _HttpsServerThread(LiveServerThread):
    def _create_server(self, connections_override=None):
        server = _HttpsServer((self.host, self.port), _HttpsHandler, allow_reuse_address=False,
                                    connections_override=connections_override)
        # The handshake happens in each request's own thread, so an idle browser connection can't block the server.
        server.socket = _tls_context().wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
        return server


@skipUnless(ENABLED, "browser tests run with E2E=1 (see e2e/base.py)")
class BrowserTestCase(StaticLiveServerTestCase):
    """One Playwright instance per class; a fresh browser context (cookies, storage) per test and browser."""

    host = "localhost"
    server_thread_class = _HttpsServerThread

    @classproperty
    def live_server_url(cls):
        return f"https://{cls.host}:{cls.server_thread.port}"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from playwright.sync_api import sync_playwright
        cls._pw = sync_playwright().start()
        cls.browsers = {name: getattr(cls._pw, name).launch() for name in BROWSERS}

    @classmethod
    def tearDownClass(cls):
        for browser in cls.browsers.values():
            browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        mail.outbox = []
        for target, replacement in (("core.security.verify_turnstile", human),
                                    ("accounts.views.verify_turnstile", human)):
            patcher = mock.patch(target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    def context(self, browser_name, **options):
        context = self.browsers[browser_name].new_context(ignore_https_errors=True, **options)  # throwaway cert
        self.addCleanup(context.close)
        context.route("**/*", self._route)
        context.set_default_timeout(15_000)
        return context

    def page(self, browser_name, **options):
        return self.context(browser_name, **options).new_page()

    def _route(self, route):
        url = route.request.url
        if url.startswith(self.live_server_url):
            return route.continue_()
        if url.startswith("https://challenges.cloudflare.com/turnstile/"):
            return route.fulfill(status=200, content_type="application/javascript", body=TURNSTILE_STUB)
        return route.abort()      # nothing else leaves the machine

    def url(self, path):
        return self.live_server_url + path

    @staticmethod
    def each_browser():
        return list(BROWSERS)      # callers wrap each pass in self.subTest(browser=name)

    @staticmethod
    def last_code():
        """The one-time code in the newest email."""
        body = mail.outbox[-1].body
        match = CODE.search(body)
        assert match, f"no code in email: {body[:200]}"
        return match.group(1)
