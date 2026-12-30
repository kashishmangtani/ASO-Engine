"""Every setting the app reads is documented in the example env files, with no values (checklist item 1)."""
import re
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"

# Code that runs in production: the Django project, its apps and the two shared modules it imports.
SOURCES = [ROOT / "topnotch", ROOT / "core", ROOT / "accounts", ROOT / "billing"]
READ = re.compile(r"""(?:getenv|environ\.get|_dollars|_seconds)\(\s*["']([A-Z][A-Z0-9_]+)["']|environ\[\s*["']([A-Z][A-Z0-9_]+)["']\]""")

# Read by the code but deliberately not in deploy/.env.example, each for a stated reason.
NOT_IN_EXAMPLE = {
    "DATABASE_URL": "built by docker-compose.yml from the DB_*_PASSWORD values",
    "REDIS_URL": "built by docker-compose.yml from REDIS_PASSWORD",
    "DJANGO_SETTINGS_MODULE": "set by manage.py, asgi.py and the test command",
    "TEST_DATABASE_URL": "tests only",
    "ANTHROPIC_AUTH_TOKEN": "Anthropic SDK sign-in for local development; production uses ANTHROPIC_API_KEY",
    "RELEASE": "set inside the image from the commit it was built from (deploy/Dockerfile)",
    "VERCEL": "set to 1 by Vercel itself on its servers (docs/18-deployment.md, \"Vercel\"); never set by hand",
}

# Staging runs the same production settings, so it needs every value production refuses to start without.
REQUIRED_EVERYWHERE = {
    "APP_ENV", "ALLOWED_HOSTS", "DJANGO_SECRET_KEY", "ALERT_EMAILS", "POSTGRES_PASSWORD", "DB_OWNER_PASSWORD",
    "DB_APP_PASSWORD", "REDIS_PASSWORD", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET_KEY", "EMAIL_HOST",
    "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD", "DEFAULT_FROM_EMAIL", "RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET",
    "RAZORPAY_WEBHOOK_SECRET", "ANTHROPIC_API_KEY",
}

SECRET_NAMES = re.compile(r"(SECRET|PASSWORD|PASSPHRASE|_KEY$|_KEY_ID$|TOKEN)")


def variables_read() -> set[str]:
    names = set()
    for source in SOURCES:
        files = [source] if source.is_file() else source.rglob("*.py")
        for path in files:
            if "tests" in path.parts or "migrations" in path.parts:
                continue
            for a, b in READ.findall(path.read_text(encoding="utf-8")):
                names.add(a or b)
    return names


def example(path: Path) -> list[tuple[str, str, list[str]]]:
    """(name, value, comment lines of its block) for each KEY=value line."""
    entries, comments = [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            comments = []
        elif stripped.startswith("#"):
            comments.append(stripped)
        elif "=" in stripped:
            name, value = stripped.split("=", 1)
            entries.append((name, value, list(comments)))
    return entries


class EnvDocsTests(SimpleTestCase):
    production = example(DEPLOY / ".env.example")
    staging = example(DEPLOY / "staging.env.example")

    def test_the_scan_finds_the_settings(self):
        self.assertTrue({"DJANGO_SECRET_KEY", "AI_DAILY_BUDGET_USD", "RAZORPAY_WEBHOOK_SECRET"} <= variables_read())

    def test_every_variable_the_app_reads_is_in_the_production_example(self):
        documented = {name for name, _, _ in self.production}
        missing = variables_read() - documented - set(NOT_IN_EXAMPLE)
        self.assertEqual(missing, set(), "add these to deploy/.env.example with a comment saying what they do")

    def test_every_variable_in_the_production_example_is_described(self):
        undescribed = [name for name, _, comments in self.production if not comments]
        self.assertEqual(undescribed, [], "give each block in deploy/.env.example a comment line")

    def test_staging_example_has_every_required_value(self):
        self.assertEqual(REQUIRED_EVERYWHERE - {name for name, _, _ in self.staging}, set())

    def test_examples_hold_no_secret_values(self):
        for path in (DEPLOY / ".env.example", DEPLOY / "staging.env.example", ROOT / ".env.example"):
            for name, value, _ in example(path):
                if SECRET_NAMES.search(name) and name != "TURNSTILE_SITE_KEY":
                    self.assertEqual(value, "", f"{path.name}: {name} must be empty in an example file")

    def test_real_env_files_are_ignored_by_git(self):
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        for pattern in (".env", ".env.*", "*.env", "!.env.example"):
            self.assertIn(pattern, ignore)
