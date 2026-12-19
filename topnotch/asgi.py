import os

from django.conf import settings
from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "topnotch.settings")
application = get_asgi_application()

if settings.DEBUG:
    # Development only. Production serves /static/ separately (pending approval: whitenoise or the host's CDN).
    from django.contrib.staticfiles.handlers import ASGIStaticFilesHandler

    application = ASGIStaticFilesHandler(application)
