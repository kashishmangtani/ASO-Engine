"""Staging's email guard: a test can never email a real customer.

On staging (SITE_ENVIRONMENT=staging) every email, from any sender (sign-up codes, reports, alerts), goes through
StagingAllowListBackend. Recipients not on STAGING_EMAIL_ALLOWLIST are dropped and logged (the address is not
logged, only how many were dropped). An empty allow-list sends nothing at all.
"""
import copy
import logging

from django.conf import settings
from django.core.mail import get_connection
from django.core.mail.backends.base import BaseEmailBackend

log = logging.getLogger("topnotch.mail")


def allowed(address: str, allow_list: list[str]) -> bool:
    """True if `address` is on the list: an exact address, or "@domain" for a whole domain."""
    address = address.strip().lower()
    if "<" in address and address.endswith(">"):            # "Name <a@b.c>"
        address = address.rsplit("<", 1)[1][:-1].strip()
    if address.count("@") != 1:
        return False
    domain = "@" + address.split("@", 1)[1]
    return any(address == entry or domain == entry for entry in allow_list)


class StagingAllowListBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently)
        self.inner = get_connection(settings.STAGING_REAL_EMAIL_BACKEND, fail_silently=fail_silently, **kwargs)

    def send_messages(self, email_messages):
        allow_list = settings.STAGING_EMAIL_ALLOWLIST
        keep = []
        for message in email_messages:
            kept = copy.copy(message)
            kept.to = [a for a in message.to if allowed(a, allow_list)]
            kept.cc = [a for a in message.cc if allowed(a, allow_list)]
            kept.bcc = [a for a in message.bcc if allowed(a, allow_list)]
            dropped = len(message.to) + len(message.cc) + len(message.bcc) - len(kept.to) - len(kept.cc) - len(kept.bcc)
            if dropped:
                log.warning("staging: dropped %d recipient(s) not on STAGING_EMAIL_ALLOWLIST", dropped)
            if kept.to or kept.cc or kept.bcc:
                kept.subject = f"[STAGING] {message.subject}"
                keep.append(kept)
        return self.inner.send_messages(keep) if keep else 0
