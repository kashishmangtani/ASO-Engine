# Production image for the Django site (topnotch/). Build from the repository root:
#   docker compose -f deploy/docker-compose.yml build
# Works on x86_64 and on Oracle Cloud's Ampere (arm64) servers: every dependency ships arm64 wheels.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    APP_ENV=production DJANGO_SETTINGS_MODULE=topnotch.settings
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Run as an unprivileged user (never root). collectstatic writes to the shared static volume.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/staticfiles \
    && chown appuser /app/staticfiles \
    && chmod 0755 /app/deploy/entrypoint.sh
USER appuser
EXPOSE 8000
ENTRYPOINT ["/app/deploy/entrypoint.sh"]
