"""Checklist item 5: fetching a customer's site can't reach our own network, and can't be made to hang or hog memory.

No real network: DNS answers come from a fake getaddrinfo, and the connection layer below our transport is replaced,
so each test controls exactly what the "internet" returns.
"""
import socket
from unittest import mock

import httpx2 as httpx
from django.test import SimpleTestCase

from core import auditor

PUBLIC_IP = "93.184.216.34"
DNS = {
    "public.example": [PUBLIC_IP],
    "internal.example": ["10.0.0.5"],
    "mixed.example": [PUBLIC_IP, "127.0.0.1"],           # one public answer must not hide a private one
    "v6internal.example": ["fd00::1"],
}


def fake_getaddrinfo(host, port, *args, **kwargs):
    if host not in DNS:
        try:
            socket.inet_pton(socket.AF_INET6 if ":" in host else socket.AF_INET, host)
            answers = [host]                              # a literal IP "resolves" to itself
        except OSError:
            raise socket.gaierror("unknown host") from None
    else:
        answers = DNS[host]
    return [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in answers]


class FakeNetwork:
    """Stands in for the real connection layer (httpx.HTTPTransport.handle_request) and records what it was asked."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        return response(request) if callable(response) else response


def page(body=b"<html><h1>Hi</h1></html>", status=200, **headers):
    return httpx.Response(status, headers={"content-type": "text/html", **headers}, content=body)


def redirect(location):
    return httpx.Response(302, headers={"location": location})


@mock.patch("core.auditor.socket.getaddrinfo", side_effect=fake_getaddrinfo)
class CrawlerSafetyTests(SimpleTestCase):
    def get(self, url, network):
        with mock.patch.object(httpx.HTTPTransport, "handle_request", network), auditor._client(public=True) as c:
            return auditor.fetch(c, url)

    def test_private_and_special_addresses_are_refused(self, _dns):
        blocked = ["127.0.0.1", "10.1.2.3", "172.16.0.1", "172.31.255.255", "192.168.1.1", "169.254.169.254",
                   "100.64.0.1", "0.0.0.0", "224.0.0.1", "255.255.255.255", "::1", "fd00::1", "fe80::1",
                   "::ffff:127.0.0.1", "::ffff:169.254.169.254", "64:ff9b::7f00:1", "2002:7f00:1::1",
                   "2001:db8::1"]
        for address in blocked:
            with self.assertRaises(auditor.UnsafeURL, msg=address):
                auditor.resolve_public(address)
        self.assertEqual(auditor.resolve_public("public.example"), PUBLIC_IP)

    def test_names_that_resolve_to_private_addresses_are_refused(self, _dns):
        for host in ("internal.example", "mixed.example", "v6internal.example", "no-such-host.example"):
            network = FakeNetwork(page())
            self.assertIsNone(self.get(f"https://{host}/", network), host)
            self.assertEqual(network.requests, [], f"{host}: nothing may be sent")

    def test_connection_goes_to_the_checked_address_with_the_real_name(self, dns):
        network = FakeNetwork(page())
        response = self.get("https://public.example/about", network)
        self.assertEqual(response.status_code, 200)
        sent = network.requests[0]
        self.assertEqual(sent.url.host, PUBLIC_IP, "connects to the IP that was checked (no second DNS lookup)")
        self.assertEqual(sent.headers["host"], "public.example")
        self.assertEqual(sent.extensions["sni_hostname"], "public.example", "TLS checks the real name")
        self.assertEqual(dns.call_count, 1)
        self.assertEqual(str(response.url), "https://public.example/about", "the audit still sees the real URL")

    def test_every_redirect_is_checked_again(self, _dns):
        network = FakeNetwork(redirect("http://internal.example/admin"), page())
        self.assertIsNone(self.get("https://public.example/", network))
        self.assertEqual(len(network.requests), 1, "the redirect to an internal name is never followed")
        network = FakeNetwork(redirect("http://169.254.169.254/latest/meta-data/"), page())
        self.assertIsNone(self.get("https://public.example/", network))
        self.assertEqual(len(network.requests), 1)

    def test_safe_redirects_are_followed_a_limited_number_of_times(self, _dns):
        ok = FakeNetwork(redirect("/a"), redirect("https://public.example/b"), page(b"<h1>final</h1>"))
        self.assertEqual(self.get("https://public.example/", ok).text, "<h1>final</h1>")
        loop = FakeNetwork(*[redirect("/again")] * (auditor.MAX_REDIRECTS + 2))
        self.assertIsNone(self.get("https://public.example/", loop))
        self.assertEqual(len(loop.requests), auditor.MAX_REDIRECTS + 1)

    def test_only_ordinary_web_ports_and_schemes(self, _dns):
        for url in ("http://public.example:8080/", "https://public.example:22/", "ftp://public.example/",
                    "http://public.example:443/"):
            network = FakeNetwork(page())
            self.assertIsNone(self.get(url, network), url)
            self.assertEqual(network.requests, [], url)

    def test_huge_responses_are_cut_off_without_reading_them_whole(self, _dns):
        chunks_read = []

        def endless():
            for _ in range(10_000):                       # 640 MB if read to the end
                chunks_read.append(1)
                yield b"x" * 65536

        network = FakeNetwork(lambda request: httpx.Response(200, content=endless()))
        response = self.get("https://public.example/", network)
        self.assertEqual(len(response.content), auditor.MAX_BYTES)
        self.assertLess(len(chunks_read), auditor.MAX_BYTES // 65536 + 3)

    def test_compressed_bodies_are_decoded_once(self, _dns):
        import gzip
        network = FakeNetwork(page(gzip.compress(b"<h1>zipped</h1>"), **{"content-encoding": "gzip"}))
        self.assertEqual(self.get("https://public.example/", network).text, "<h1>zipped</h1>")

    def test_every_fetch_says_who_we_are(self, _dns):
        network = FakeNetwork(page())
        self.get("https://public.example/", network)
        self.assertEqual(network.requests[0].headers["user-agent"], auditor.UA)
        self.assertIn("Bot/", auditor.UA)

    def test_an_audit_makes_a_fixed_number_of_fetches_and_refuses_internal_sites(self, _dns):
        network = FakeNetwork(*[page()] * auditor.MAX_FETCHES)
        with mock.patch.object(httpx.HTTPTransport, "handle_request", network):
            self.assertFalse(auditor.audit("https://public.example/", public=True).get("error"))
            self.assertEqual(len(network.requests), auditor.MAX_FETCHES)
            for url in ("http://internal.example/", "http://127.0.0.1/", "http://[::1]/", "http://mixed.example/"):
                self.assertTrue(auditor.audit(url, public=True).get("error"), url)
        self.assertEqual(len(network.requests), auditor.MAX_FETCHES, "nothing was sent for the internal sites")
