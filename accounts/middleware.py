"""Session rules from doc 12 §6, and 2FA required for staff (CLAUDE.md rule 2).

- Staff: a session lasts at most 12 hours from sign-in, and no page works until 2FA is set up.
- Customers: 30 days, extended while they keep using the site (refreshed at most once a day).
"""
import time

from allauth.mfa.utils import is_mfa_enabled
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode

from .signals import AUTH_AT, record

STAFF_SESSION_SECONDS = 12 * 60 * 60
# Pages a staff member may use before 2FA is on: setting it up, confirming their password, signing out.
STAFF_SETUP_PREFIXES = ("/account/2fa/", "/account/reauthenticate/", "/account/logout/", "/static/")


class AccountSecurityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            if user.is_staff:
                response = self._staff(request, user)
                if response is not None:
                    return response
            else:
                today = time.strftime("%Y-%m-%d")
                if request.session.get("seen") != today:
                    request.session["seen"] = today  # saving the session extends it (sliding expiry)
        return self.get_response(request)

    def _staff(self, request, user):
        signed_in_at = request.session.get(AUTH_AT)
        if not isinstance(signed_in_at, int) or time.time() - signed_in_at > STAFF_SESSION_SECONDS:
            record("staff_session_expired", request, user)
            logout(request)
            login_url = reverse("account_login")
            if request.method == "GET":
                login_url += "?" + urlencode({"next": request.get_full_path()})
            return redirect(login_url)
        if not is_mfa_enabled(user) and not request.path.startswith(STAFF_SETUP_PREFIXES):
            return redirect(reverse("mfa_activate_totp"))
        return None
