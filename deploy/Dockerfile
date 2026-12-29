# Production image for the Django site (topnotch/). Build from the repository root:
#   docker compose -f deploy/docker-compose.yml build
# Works on x86_64 and on Oracle Cloud's Ampere (arm64) servers: every dependency ships arm64 wheels.
# Pinned by digest so every build is the same image; Dependabot proposes updates (.github/dependabot.yml).
FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    APP_ENV=production DJANGO_SETTINGS_MODULE=topnotch.settings
WORKDIR /app
# The commit this image was built from (CI passes it); Sentry tags every error with it.
ARG GIT_SHA=
ENV RELEASE=${GIT_SHA}
COPY requirements.txt .
# pip is removed after installing: the site never needs it, and its bundled libraries would only add
# vulnerabilities for the image scan (Trivy) to report.
RUN pip install --no-cache-dir -r requirements.txt && pip uninstall --yes pip
COPY . .
# Run as an unprivileged user (never root). The container's file system is read-only (docker-compose.yml);
# only collectstatic's shared static volume and /tmp are writable.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/staticfiles \
    && chown appuser /app/staticfiles \
    && chmod 0755 /app/deploy/entrypoint.sh /app/deploy/migrate.sh
USER appuser
EXPOSE 8000
ENTRYPOINT ["/app/deploy/entrypoint.sh"]
