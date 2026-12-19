# Backup and restore tools: pg_dump/pg_restore 16 (same major version as the database), rclone (R2), openssl.
FROM ubuntu:24.04
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 rclone openssl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY backup.sh restore.sh /usr/local/bin/
RUN chmod 0755 /usr/local/bin/backup.sh /usr/local/bin/restore.sh
# Unprivileged user that ships with the base image.
USER ubuntu
WORKDIR /tmp
ENTRYPOINT ["/usr/local/bin/backup.sh"]
