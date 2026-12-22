#!/bin/bash
# Restore one backup into the database. DESTRUCTIVE: replaces the current data.
#   docker compose --profile backup run --rm --entrypoint restore.sh backup topnotch-YYYYMMDDTHHMMSSZ.dump.enc
# List backups first:
#   docker compose --profile backup run --rm --entrypoint rclone backup lsl r2:$R2_BUCKET/postgres/
set -eu
set -o pipefail

name="${1:-}"
case "$name" in
  topnotch-[0-9]*T[0-9]*Z.dump.enc) ;;
  *) echo "usage: restore.sh topnotch-YYYYMMDDTHHMMSSZ.dump.enc" >&2; exit 2;;
esac
[ -n "${BACKUP_PASSPHRASE:-}" ] || { echo "restore: BACKUP_PASSPHRASE is not set" >&2; exit 1; }

file="/tmp/${name}"
trap 'rm -f "$file"' EXIT
rclone copyto "r2:${R2_BUCKET}/postgres/${name}" "$file"
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass env:BACKUP_PASSPHRASE -in "$file" \
  | pg_restore --clean --if-exists --no-owner --role="${DB_OWNER_ROLE:-topnotch_owner}" \
      --single-transaction --dbname "$PGDATABASE"
# --role: restored tables belong to topnotch_owner again, so the website role's grants and the
# row-level security policies (both in the dump) apply exactly as before.
echo "restore: ${name} restored into ${PGDATABASE}"
