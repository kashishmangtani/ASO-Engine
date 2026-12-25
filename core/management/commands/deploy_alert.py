"""Email the owner that a deploy failed and was rolled back (production readiness item 21).

Run by scripts/deploy.sh inside the web container. Logs at ERROR, so the usual throttled alert email
(topnotch/alerts.py) carries it. Every argument is validated: commit ids are hex, the reason is a fixed word.
"""
import logging
import re

from django.core.management.base import BaseCommand, CommandError

logger = logging.getLogger("topnotch.deploy")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
REASONS = {"health": "the new version never became healthy",
           "checks": "the post-deploy checks failed"}


def commit(value: str) -> str:
    if value != "none" and not COMMIT.match(value):
        raise CommandError("expected a 40-character commit id or 'none'")
    return value


class Command(BaseCommand):
    help = "Email the owner that a deploy failed and what is live now."

    def add_arguments(self, parser):
        parser.add_argument("--failed", required=True, type=commit)
        parser.add_argument("--restored", required=True, type=commit)
        parser.add_argument("--reason", required=True, choices=sorted(REASONS))

    def handle(self, failed, restored, reason, **options):
        if restored == "none":
            logger.error("Deploy of %s failed (%s) and the rollback failed too: the site needs attention now",
                         failed[:12], REASONS[reason])
        else:
            logger.error("Deploy of %s failed (%s); rolled back to %s, which is live and passing its checks",
                         failed[:12], REASONS[reason], restored[:12])
