"""Cloudflare Web Analytics on public pages only (item 36; docs/analytics.md).

The beacon reports the page address, so it is left off every page whose address carries a secret token
(free-check results, report and payment links) and off signed-in and staff pages.
"""
from django.conf import settings

from .middleware import PRIVATE_PREFIXES

NO_ANALYTICS = (*PRIVATE_PREFIXES, "/check/", "/staff/")


def web_analytics_token(request) -> str:
    token = settings.CLOUDFLARE_WEB_ANALYTICS_TOKEN
    if not token or settings.IS_STAGING or request is None or request.path.startswith(NO_ANALYTICS):
        return ""
    return token
