"""Guards for the production deployment files in deploy/ (rules 9, 10, 13, 17, 18)."""
import re
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"


def service_block(compose: str, name: str) -> str:
    """Text of one top-level service in docker-compose.yml (two-space indented key)."""
    match = re.search(rf"^  {name}:\n(.*?)(?=^  \S|^\S)", compose, re.S | re.M)
    assert match, f"service {name} missing"
    return match.group(1)


class ComposeTests(SimpleTestCase):
    compose = (DEPLOY / "docker-compose.yml").read_text()

    def test_only_caddy_publishes_ports(self):
        for name in ("web", "db", "redis", "backup"):
            self.assertNotIn("ports:", service_block(self.compose, name), name)
        self.assertIn('"443:443"', service_block(self.compose, "caddy"))

    def test_database_and_cache_are_internal_only(self):
        self.assertRegex(self.compose, r"backend:\n\s+internal: true")
        for name in ("db", "redis"):
            self.assertIn("networks: [backend]", service_block(self.compose, name), name)

    def test_secrets_are_required_not_defaulted(self):
        for var in ("POSTGRES_PASSWORD", "REDIS_PASSWORD"):
            self.assertIn(f"${{{var}:?", self.compose)
        self.assertIn("--requirepass", service_block(self.compose, "redis"))
        self.assertIn("APP_ENV: production", service_block(self.compose, "web"))


class ImageTests(SimpleTestCase):
    def test_web_image_runs_unprivileged_and_checks_deploy_settings(self):
        dockerfile = (DEPLOY / "Dockerfile").read_text()
        self.assertIn("USER appuser", dockerfile)
        entry = (DEPLOY / "entrypoint.sh").read_text()
        self.assertIn("check --deploy --database default --fail-level WARNING", entry)
        self.assertIn("--no-server-header", entry)
        self.assertNotIn("manage.py migrate", entry, "the website never migrates: it may not change tables")
        self.assertIn("pip uninstall --yes pip", dockerfile)
        self.assertIn("@sha256:", dockerfile.split("FROM ", 1)[1].split()[0], "base image pinned by digest")

    def test_database_roles_and_hardened_containers(self):
        compose = (DEPLOY / "docker-compose.yml").read_text()
        web, migrate = service_block(compose, "web"), service_block(compose, "migrate")
        self.assertIn("postgres://topnotch_app:", web)
        self.assertNotIn("DB_OWNER_PASSWORD", web)
        self.assertIn("postgres://topnotch_owner:", migrate)
        self.assertIn("service_completed_successfully", web)
        for name in ("web", "migrate", "redis", "caddy"):
            block = service_block(compose, name)
            self.assertIn("read_only: true", block + compose.split("x-app:")[1].split("services:")[0], name)
        for image in ("postgres:", "redis:", "caddy:"):
            line = next(l for l in compose.splitlines() if f"image: {image}" in l)
            self.assertIn("@sha256:", line, image)
        roles = (DEPLOY / "db" / "init-roles.sh").read_text()
        self.assertIn("NOSUPERUSER NOBYPASSRLS", roles)

    def test_report_worker_runs_hardened_with_the_restricted_role(self):
        for file, name in (("docker-compose.yml", "worker"), ("docker-compose.staging.yml", "staging-worker")):
            compose = (DEPLOY / file).read_text()
            worker = service_block(compose, name)
            self.assertIn("<<: *app", worker, name)                       # read-only, no capabilities, no-new-privileges
            self.assertIn("celery\", \"-A\", \"topnotch\", \"worker", worker)
            self.assertIn("postgres://topnotch_app:", worker)
            self.assertNotIn("DB_OWNER_PASSWORD", worker)
            self.assertNotIn("ports:", worker)
            self.assertIn("service_completed_successfully", worker)

    def test_secrets_and_certs_stay_out_of_images_and_git(self):
        dockerignore = (ROOT / ".dockerignore").read_text().split()
        for entry in (".env", "**/.env", "deploy/certs/"):
            self.assertIn(entry, dockerignore)
        gitignore = (ROOT / ".gitignore").read_text().split()
        self.assertIn(".env", gitignore)
        self.assertIn("deploy/certs/", gitignore)

    def test_example_env_has_no_real_secrets(self):
        for line in (DEPLOY / ".env.example").read_text().splitlines():
            key, _, value = line.partition("=")
            if any(s in key for s in ("SECRET", "PASSWORD", "PASSPHRASE", "ACCESS_KEY")):
                self.assertEqual(value, "", key)


class CaddyTests(SimpleTestCase):
    caddy = (DEPLOY / "Caddyfile").read_text()

    def test_https_and_headers(self):
        self.assertIn("tls /certs/origin.pem /certs/origin.key", self.caddy)
        for header in ("-Server", "-Via", "Strict-Transport-Security", "X-Content-Type-Options", "frame-ancestors 'none'"):
            self.assertIn(header, self.caddy)
        self.assertIn("admin off", self.caddy)

    def test_client_ip_cannot_be_spoofed(self):
        # The visitor IP header is trusted only from Cloudflare, and the forwarded header is overwritten.
        self.assertIn("client_ip_headers CF-Connecting-IP", self.caddy)
        self.assertIn("trusted_proxies static 173.245.48.0/20", self.caddy)
        self.assertNotRegex(self.caddy, r"trusted_proxies static[^\n]*(0\.0\.0\.0/0|private_ranges|10\.0\.0\.0/8)")
        self.assertIn("header_up X-Forwarded-For {client_ip}", self.caddy)

    def test_unknown_hosts_refused_and_no_wildcard_cors(self):
        self.assertIn('respond "Misdirected request" 421', self.caddy)
        self.assertNotIn("Access-Control-Allow-Origin", self.caddy)


class BackupTests(SimpleTestCase):
    def test_backups_are_encrypted_and_restore_validates_input(self):
        backup = (DEPLOY / "backup" / "backup.sh").read_text()
        self.assertIn("openssl enc -aes-256-cbc -pbkdf2", backup)
        self.assertIn("set -o pipefail", backup)
        restore = (DEPLOY / "backup" / "restore.sh").read_text()
        self.assertIn("topnotch-[0-9]*T[0-9]*Z.dump.enc", restore)
        self.assertIn("--single-transaction", restore)
