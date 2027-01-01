"""Guards for the Vercel hosting files (docs/18-deployment.md, "Vercel"; rules 1, 4, 9, 10, 17, 18)."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "vercel_build.sh"


class VercelEntryTests(SimpleTestCase):
    def call(self, headers):
        from api.index import app
        seen = {}

        def fake_django(environ, start_response):
            seen["ip"] = environ["REMOTE_ADDR"]
            return []

        import api.index as entry
        original, entry.django_app = entry.django_app, fake_django
        try:
            app({"REMOTE_ADDR": "10.0.0.1", **headers}, lambda *a: None)
        finally:
            entry.django_app = original
        return seen["ip"]

    def test_client_ip_comes_from_vercels_x_real_ip(self):
        self.assertEqual(self.call({"HTTP_X_REAL_IP": "203.0.113.7"}), "203.0.113.7")
        self.assertEqual(self.call({"HTTP_X_REAL_IP": "2001:db8::1"}), "2001:db8::1")

    def test_anything_that_is_not_an_ip_is_not_trusted(self):
        self.assertEqual(self.call({}), "unknown")
        self.assertEqual(self.call({"HTTP_X_REAL_IP": "1.2.3.4, 5.6.7.8"}), "unknown")
        self.assertEqual(self.call({"HTTP_X_REAL_IP": "<script>"}), "unknown")


class VercelConfigTests(SimpleTestCase):
    def test_every_request_goes_to_django_except_static_files_with_security_headers(self):
        cfg = json.loads((ROOT / "vercel.json").read_text())
        routes = cfg["routes"]
        self.assertEqual(routes[-1], {"src": "/(.*)", "dest": "api/index.py"})
        static = routes[0]
        self.assertEqual(static["src"], "/static/(.*)")
        for header in ("Strict-Transport-Security", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy"):
            self.assertIn(header, static["headers"])
        self.assertIn("preload", static["headers"]["Strict-Transport-Security"])

    def test_the_build_script_is_at_the_top_so_styles_are_published_at_static(self):
        # Vercel runs a build script from its own folder and publishes the output under that folder's path.
        cfg = json.loads((ROOT / "vercel.json").read_text())
        build = next(b for b in cfg["builds"] if b["use"] == "@vercel/static-build")
        self.assertEqual(build["src"], "vercel_build.sh")
        self.assertTrue((ROOT / build["src"]).is_file())
        self.assertEqual(build["config"]["distDir"], "vercel_static")

    def test_vercel_uses_the_python_version_ci_tests(self):
        pinned = (ROOT / ".python-version").read_text().strip()
        ci = (ROOT / ".github" / "workflows" / "security.yml").read_text()
        self.assertEqual(set(re.findall(r'python-version: "([\d.]+)"', ci)), {pinned})

    def test_only_main_deploys(self):     # previews would share the production database
        cfg = json.loads((ROOT / "vercel.json").read_text())
        self.assertEqual(cfg["git"]["deploymentEnabled"], {"main": True, "**": False})

    def test_secrets_and_working_files_are_never_uploaded(self):
        ignore = (ROOT / ".vercelignore").read_text()
        for entry in ("exports/", "reports/", "research_notes/", "data/"):
            self.assertIn(entry, ignore)


@unittest.skipIf(os.name == "nt", "the build script runs on Vercel's Linux image")
class VercelBuildGuardTests(SimpleTestCase):
    def run_build(self, **env):
        base = {"PATH": os.environ.get("PATH", "")}
        return subprocess.run(["sh", str(BUILD)], env={**base, **env}, cwd=ROOT,
                              capture_output=True, text=True, timeout=30)

    def test_only_production_builds_run(self):
        for vercel_env in ("", "preview", "development"):
            r = self.run_build(VERCEL_ENV=vercel_env, MIGRATION_DATABASE_URL="postgres://x")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Only the production branch", r.stderr)

    def test_needs_the_owner_connection_for_migrations(self):
        r = self.run_build(VERCEL_ENV="production")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("MIGRATION_DATABASE_URL", r.stderr)

    def test_refuses_pooled_connections_which_would_mix_rls_sessions(self):
        r = self.run_build(VERCEL_ENV="production", MIGRATION_DATABASE_URL="postgres://o@db.neon.tech/x",
                           DATABASE_URL="postgres://a@ep-1-pooler.neon.tech/x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("-pooler", r.stderr)
