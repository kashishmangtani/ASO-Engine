#!/bin/bash
# Dump Postgres, encrypt it (AES-256, key derived from BACKUP_PASSPHRASE) and upload it to a private
# Cloudflare R2 bucket. Old backups are pruned only after a new one has uploaded successfully.
set -eu
set -o pipefail

BACKUP_PASSPHRASE="${BACKUP_PASSPHRASE:-}"
HEARTBEAT="${BACKUP_HEARTBEAT_URL:-}"

# Optional heartbeat monitor (Healthchecks.io, Better Stack...): pinged when a backup succeeds and
# at <url>/fail when it fails, so a missed or broken backup emails the owner. https only.
case "$HEARTBEAT" in ""|https://*) ;; *) echo "backup: BACKUP_HEARTBEAT_URL must start with https://" >&2; exit 1;; esac
ping() { [ -z "$HEARTBEAT" ] || curl -fsS -m 10 --retry 3 --proto '=https' -o /dev/null "${HEARTBEAT}$1" || true; }
fail() { echo "backup: $*" >&2; exit 1; }   # the EXIT trap pings /fail
trap 'status=$?; [ "$status" -eq 0 ] || ping /fail' EXIT
[ "${#BACKUP_PASSPHRASE}" -ge 24 ] || fail "BACKUP_PASSPHRASE must be at least 24 characters"
[ -n "${R2_BUCKET:-}" ] || fail "R2_BUCKET is not set"
[ -n "${RCLONE_CONFIG_R2_ACCESS_KEY_ID:-}" ] || fail "R2_ACCESS_KEY_ID is not set"
[ -n "${RCLONE_CONFIG_R2_SECRET_ACCESS_KEY:-}" ] || fail "R2_SECRET_ACCESS_KEY is not set"
case "${BACKUP_RETENTION_DAYS:-30}" in ''|*[!0-9]*) fail "BACKUP_RETENTION_DAYS must be a number";; esac

stamp=$(date -u +%Y%m%dT%H%M%SZ)
name="topnotch-${stamp}.dump.enc"
out="/tmp/${name}"
trap 'status=$?; rm -f "$out"; [ "$status" -eq 0 ] || ping /fail' EXIT

pg_dump --format=custom --no-owner \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass env:BACKUP_PASSPHRASE -out "$out"

size=$(wc -c < "$out")
[ "$size" -gt 1024 ] || fail "dump is suspiciously small (${size} bytes); not uploading"

rclone copyto "$out" "r2:${R2_BUCKET}/postgres/${name}"
remote_size=$(rclone size --json "r2:${R2_BUCKET}/postgres/${name}" | sed -n 's/.*"bytes":\([0-9]*\).*/\1/p')
[ "$remote_size" = "$size" ] || fail "uploaded size ${remote_size} does not match local size ${size}"

rclone delete --min-age "${BACKUP_RETENTION_DAYS:-30}d" "r2:${R2_BUCKET}/postgres/"
echo "backup: uploaded ${name} (${size} bytes)"
ping ""
