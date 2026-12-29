"""Jinja2 environment for Django: autoescape stays on; only safe helpers are exposed."""
import json
import time

from django.conf import settings
from django.contrib.messages import get_messages
from django.templatetags.static import static
from django.urls import reverse
from jinja2 import Environment
from markdown_it import MarkdownIt

from .analytics import web_analytics_token

_md = MarkdownIt("commonmark", {"html": False}).enable("table")  # rule 5: never render raw HTML


def _fromjson(value):
    try:
        return json.loads(value) if isinstance(value, str) else (value or {})
    except ValueError:
        return {}


def _when(value) -> str:
    """A date and time for staff pages, in the site's time zone (UTC), e.g. "Tue 29 Dec 2026, 14:30 UTC"."""
    from django.utils import timezone
    return timezone.localtime(value).strftime("%a %d %b %Y, %H:%M %Z") if value else ""


def environment(**options) -> Environment:
    # Autoescape is always on (rule 5), whatever the backend passes: every value is HTML-escaped unless marked safe.
    options.pop("autoescape", None)
    env = Environment(autoescape=True, **options)
    env.globals.update(
        static=static,
        get_messages=get_messages,
        url=reverse,
        agency=settings.AGENCY_NAME,
        agency_email=settings.AGENCY_EMAIL,
        turnstile_site_key=settings.TURNSTILE_SITE_KEY,
        is_staging=lambda: settings.IS_STAGING,     # read per page, so tests can switch it
        payments_enabled=lambda: settings.PAYMENTS_ENABLED,     # per page too
        web_analytics_token=web_analytics_token,
        year=time.strftime("%Y"),
    )
    env.filters["fromjson"] = _fromjson
    env.filters["markdown"] = _md.render
    env.filters["localtime_format"] = _when
    return env
