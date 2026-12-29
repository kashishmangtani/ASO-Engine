# Backup and restore tools: pg_dump/pg_restore 16 (same major version as the database), rclone (R2), openssl,
# curl (pings the backup heartbeat monitor).
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 rclone openssl ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
COPY backup.sh restore.sh /usr/local/bin/
RUN chmod 0755 /usr/local/bin/backup.sh /usr/local/bin/restore.sh
# Unprivileged user that ships with the base image.
USER ubuntu
WORKDIR /tmp
ENTRYPOINT ["/usr/local/bin/backup.sh"]
