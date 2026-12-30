"""Vercel entry point: the Django site as one Python function (docs/18-deployment.md, "Vercel").

Only Vercel loads this file; the Docker deploy keeps using topnotch/asgi.py behind Caddy.
Vercel sets x-real-ip to the visitor's address and overwrites any value the visitor sent, so it
is the trusted client IP here (rate limits and audit logs read REMOTE_ADDR, core/security.py).
"""
import ipaddress
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "topnotch.settings")

from topnotch.wsgi import application as django_app  # noqa: E402


def _client_ip(environ) -> str:
    raw = (environ.get("HTTP_X_REAL_IP") or "").strip()
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        return "unknown"


def app(environ, start_response):
    environ["REMOTE_ADDR"] = _client_ip(environ)
    return django_app(environ, start_response)
