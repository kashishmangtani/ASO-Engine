# Backup and restore tools: pg_dump/pg_restore 16 (same major version as the database), rclone (R2), openssl,
# curl (pings the heartbeat monitors and emails the restore drill result over SMTP).
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 rclone openssl ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
COPY backup.sh restore.sh drill.sh schedule.sh /usr/local/bin/
RUN chmod 0755 /usr/local/bin/backup.sh /usr/local/bin/restore.sh /usr/local/bin/drill.sh /usr/local/bin/schedule.sh
# Remotes come from RCLONE_CONFIG_* environment variables only (docker-compose.yml); no config file is read.
ENV RCLONE_CONFIG=/dev/null
# Unprivileged user that ships with the base image.
USER ubuntu
WORKDIR /tmp
ENTRYPOINT ["/usr/local/bin/backup.sh"]
