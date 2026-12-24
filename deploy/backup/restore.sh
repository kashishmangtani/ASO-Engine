#!/bin/bash
# Restore one backup into the database. DESTRUCTIVE: replaces the current data. Guide: docs/runbooks/restore.md
#   docker compose --profile backup run --rm --entrypoint restore.sh backup hourly/topnotch-YYYYMMDDTHHMMSSZ.dump.enc
# From the second copy instead of R2: add "offsite" after the name. List backups first:
#   docker compose --profile backup run --rm --entrypoint rclone backup lsl r2:$R2_BUCKET/postgres/
set -eu
set -o pipefail

name="${1:-}"
remote="${2:-r2}"
case "$name" in
  hourly/topnotch-[0-9]*T[0-9]*Z.dump.enc|daily/topnotch-[0-9]*T[0-9]*Z.dump.enc|topnotch-[0-9]*T[0-9]*Z.dump.enc) ;;
  *) echo "usage: restore.sh hourly|daily/topnotch-YYYYMMDDTHHMMSSZ.dump.enc [r2|offsite]" >&2; exit 2;;
esac
case "$remote" in
  r2) bucket="${R2_BUCKET:-}" ;;
  offsite) bucket="${OFFSITE_BUCKET:-}" ;;
  *) echo "restore: the copy must be r2 or offsite" >&2; exit 2 ;;
esac
[ -n "$bucket" ] || { echo "restore: no bucket is set for $remote" >&2; exit 1; }
[ -n "${BACKUP_PASSPHRASE:-}" ] || { echo "restore: BACKUP_PASSPHRASE is not set" >&2; exit 1; }

file="/tmp/restore.dump.enc"
trap 'rm -f "$file"' EXIT
rclone copyto "${remote}:${bucket}/postgres/${name}" "$file"
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass env:BACKUP_PASSPHRASE -in "$file" \
  | pg_restore --clean --if-exists --no-owner --role="${DB_OWNER_ROLE:-topnotch_owner}" \
      --single-transaction --dbname "$PGDATABASE"
# --role: restored tables belong to topnotch_owner again, so the website role's grants and the
# row-level security policies (both in the dump) apply exactly as before.
echo "restore: ${name} restored into ${PGDATABASE}"
