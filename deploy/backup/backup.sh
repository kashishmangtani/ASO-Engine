#!/bin/bash
# Dump Postgres, encrypt it (AES-256, key derived from BACKUP_PASSPHRASE) and upload it to a private
# Cloudflare R2 bucket, and to the optional second copy (OFFSITE_*) when it is set up.
#   backup.sh hourly   -> postgres/hourly/, kept 48 hours   (at most an hour of data can be lost)
#   backup.sh daily    -> postgres/daily/,  kept BACKUP_RETENTION_DAYS (default 30)
# The scheduler service runs both (deploy/backup/schedule.sh). Old backups are pruned only after a new one has
# uploaded and its size has been checked.
set -eu
set -o pipefail

kind="${1:-daily}"
BACKUP_PASSPHRASE="${BACKUP_PASSPHRASE:-}"
case "$kind" in
  hourly) folder=hourly; keep=48h; HEARTBEAT="${BACKUP_HOURLY_HEARTBEAT_URL:-}" ;;
  daily)  folder=daily;  keep="${BACKUP_RETENTION_DAYS:-30}d"; HEARTBEAT="${BACKUP_HEARTBEAT_URL:-}" ;;
  *) echo "usage: backup.sh hourly|daily" >&2; exit 2 ;;
esac

# Optional heartbeat monitors (Healthchecks.io, Better Stack...): pinged when a backup succeeds and at
# <url>/fail when it fails, so a missed or broken backup emails the owner. https only.
case "$HEARTBEAT" in ""|https://*) ;; *) echo "backup: heartbeat URLs must start with https://" >&2; exit 1;; esac
ping() { [ -z "$HEARTBEAT" ] || curl -fsS -m 10 --retry 3 --proto '=https' -o /dev/null "${HEARTBEAT}$1" || true; }
fail() { echo "backup: $*" >&2; exit 1; }   # the EXIT trap pings /fail
# shellcheck disable=SC2154  # status is set inside the trap itself
trap 'status=$?; [ "$status" -eq 0 ] || ping /fail' EXIT
[ "${#BACKUP_PASSPHRASE}" -ge 24 ] || fail "BACKUP_PASSPHRASE must be at least 24 characters"
[ -n "${R2_BUCKET:-}" ] || fail "R2_BUCKET is not set"
if [ "${RCLONE_CONFIG_R2_TYPE:-s3}" = s3 ]; then
  [ -n "${RCLONE_CONFIG_R2_ACCESS_KEY_ID:-}" ] || fail "R2_ACCESS_KEY_ID is not set"
  [ -n "${RCLONE_CONFIG_R2_SECRET_ACCESS_KEY:-}" ] || fail "R2_SECRET_ACCESS_KEY is not set"
fi
case "${BACKUP_RETENTION_DAYS:-30}" in ''|*[!0-9]*) fail "BACKUP_RETENTION_DAYS must be a number";; esac

stamp=$(date -u +%Y%m%dT%H%M%SZ)
name="topnotch-${stamp}.dump.enc"
out="/tmp/${name}"
# shellcheck disable=SC2154  # status is set inside the trap itself
trap 'status=$?; rm -f "$out"; [ "$status" -eq 0 ] || ping /fail' EXIT

pg_dump --format=custom --no-owner \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass env:BACKUP_PASSPHRASE -out "$out"

size=$(wc -c < "$out")
[ "$size" -gt 1024 ] || fail "dump is suspiciously small (${size} bytes); not uploading"

upload() {       # upload <remote> <bucket>: copy, check the stored size, then prune old ones in that folder
  dest="$1:$2/postgres/${folder}"
  rclone copyto "$out" "${dest}/${name}"
  remote_size=$(rclone size --json "${dest}/${name}" | sed -n 's/.*"bytes":\([0-9]*\).*/\1/p')
  [ "$remote_size" = "$size" ] || fail "$1: uploaded size ${remote_size} does not match local size ${size}"
  rclone delete --min-age "$keep" "${dest}/"
  if [ "$kind" = daily ]; then   # backups from before hourly/daily folders existed
    rclone delete --max-depth 1 --min-age "$keep" "$1:$2/postgres/"
  fi
  echo "backup: uploaded ${folder}/${name} (${size} bytes) to $1"
}

upload r2 "$R2_BUCKET"
if [ -n "${OFFSITE_BUCKET:-}" ]; then
  upload offsite "$OFFSITE_BUCKET"
fi
ping ""
