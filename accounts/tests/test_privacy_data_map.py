"""docs/privacy-data-map.md must match the code: retention periods, data-download sections, closure logging."""
import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from accounts import personal_data

DOC = (Path(settings.BASE_DIR) / "docs" / "privacy-data-map.md").read_text(encoding="utf-8")
DEFAULT_DAYS = {"leads": 365, "unpaid_orders": 90, "audit_log": 365, "webhook_events": 400, "ai_spend": 800,
                "discovery_calls": 365}


class RetentionTests(SimpleTestCase):
    def test_every_retention_period_is_in_the_map_with_its_default(self):
        self.assertEqual(set(settings.RETENTION_DAYS), set(DEFAULT_DAYS), "update the map and DEFAULT_DAYS")
        for key, days in DEFAULT_DAYS.items():
            pattern = rf"{days:,} days[^|]*\(`{key}`\)"
            self.assertRegex(DOC, pattern, f"{key}: the map should say {days:,} days (`{key}`)")

    def test_purge_covers_every_retention_period(self):
        source = (Path(settings.BASE_DIR) / "core/management/commands/purge_old_data.py").read_text(encoding="utf-8")
        for key in settings.RETENTION_DAYS:
            self.assertIn(f'before("{key}")', source, key)


class DataDownloadTests(TestCase):
    def test_every_download_section_is_described(self):
        user = get_user_model().objects.create_user("map@example.com", "pw-map-123456789")  # gitleaks:allow
        sections = set(personal_data.export(user, [])) - {"exported_at"}
        described = set(re.findall(r"^\| `([a-z_]+)` \|", DOC.split("## What the data download contains")[1], re.M))
        self.assertEqual(sections, described)

    def test_closing_an_account_leaves_a_log_line_for_restores(self):
        user = get_user_model().objects.create_user("gone@example.com", "pw-map-123456789")  # gitleaks:allow
        with self.assertLogs("accounts.personal_data", "INFO") as logs, self.captureOnCommitCallbacks(execute=True):
            personal_data.close_account(user)
        line = next(line for line in logs.output if "account closed" in line)
        self.assertIn(f"user_id={user.pk}", line)
        self.assertNotIn("gone@example.com", line)
