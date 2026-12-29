"""Headers Django doesn't set by itself (rule 18), and noindex for private areas (rule 14)."""
from django.conf import settings

PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
PRIVATE_PREFIXES = ("/app/", "/account/", "/portal/", "/audit/pay/", "/audit/r/", "/audit/callback", "/webhooks/")


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        response.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        if settings.IS_STAGING:
            response["X-Robots-Tag"] = "noindex, nofollow"     # staging is never indexed
        if request.path.startswith(PRIVATE_PREFIXES):
            response["X-Robots-Tag"] = "noindex, nofollow"
            response["Cache-Control"] = "no-store"
        if "Server" in response:
            del response["Server"]
        return response

