#!/bin/bash
# Restore drill: proves the newest backup can be restored, without touching the live data.
# Downloads the newest backup, restores it into a throwaway database on the same server, checks it, times it,
# drops the throwaway database, stores the result in R2 (drills/) and emails it to ALERT_EMAILS.
# The scheduler runs it on the 1st of each month; run it by hand any time:
#   docker compose --profile backup run --rm --entrypoint drill.sh backup
set -eu
set -o pipefail

fail() { echo "drill: $*" >&2; exit 1; }
[ -n "${BACKUP_PASSPHRASE:-}" ] || fail "BACKUP_PASSPHRASE is not set"
[ -n "${R2_BUCKET:-}" ] || fail "R2_BUCKET is not set"
HEARTBEAT="${DRILL_HEARTBEAT_URL:-}"
case "$HEARTBEAT" in ""|https://*) ;; *) fail "DRILL_HEARTBEAT_URL must start with https://";; esac

started=$(date -u +%s)
stamp=$(date -u +%Y%m%dT%H%M%SZ)
db="topnotch_drill_$(date -u +%Y%m%d%H%M%S)"
file=/tmp/drill.dump.enc
result=FAIL
detail="did not finish"

latest=$( { rclone lsf --files-only "r2:${R2_BUCKET}/postgres/hourly/" 2>/dev/null | sed 's|^|hourly/|'
            rclone lsf --files-only "r2:${R2_BUCKET}/postgres/daily/" 2>/dev/null | sed 's|^|daily/|'; } \
          | grep -E '^(hourly|daily)/topnotch-[0-9]{8}T[0-9]{6}Z\.dump\.enc$' \
          | awk -F/ '{print $2 " " $0}' | sort | tail -1 | cut -d' ' -f2) || true

reported=""
report() {       # the one line kept in R2, emailed and printed
  reported=yes
  seconds=$(( $(date -u +%s) - started ))
  line="drill ${stamp} result=${result} backup=${latest:-none} seconds=${seconds} ${detail}"
  echo "$line"
  printf '%s\n' "$line" | rclone rcat "r2:${R2_BUCKET}/drills/${stamp}.txt" || echo "drill: could not store the result" >&2
  notify "$line"
  if [ -n "$HEARTBEAT" ]; then
    if [ "$result" = PASS ]; then suffix=""; else suffix=/fail; fi
    curl -fsS -m 10 --retry 3 --proto '=https' -o /dev/null "${HEARTBEAT}${suffix}" || true
  fi
}

notify() {       # email the result over the same SMTP account the site uses (TLS required)
  host="${EMAIL_HOST:-}"; port="${EMAIL_PORT:-587}"; to="${ALERT_EMAILS:-}"
  [ -n "$host" ] && [ -n "$to" ] || { echo "drill: EMAIL_HOST or ALERT_EMAILS not set; result not emailed" >&2; return 0; }
  printf '%s' "$host" | grep -Eq '^[A-Za-z0-9.-]+$' || { echo "drill: EMAIL_HOST is not a host name" >&2; return 0; }
  case "$port" in 465) url="smtps://${host}:465" ;; *[!0-9]*|"") echo "drill: bad EMAIL_PORT" >&2; return 0 ;;
                  *) url="smtp://${host}:${port}" ;; esac
  from=$(printf '%s' "${DEFAULT_FROM_EMAIL:-}" | sed -n 's/.*<\([^>]*\)>.*/\1/p; t; p')
  umask 077
  printf 'machine %s login %s password %s\n' "$host" "${EMAIL_HOST_USER:-}" "${EMAIL_HOST_PASSWORD:-}" > /tmp/netrc
  rcpts=()
  for a in $(printf '%s' "$to" | tr ',' ' '); do
    printf '%s' "$a" | grep -Eq '^[^@[:space:]<>]+@[A-Za-z0-9.-]+$' && rcpts+=(--mail-rcpt "$a")
  done
  { printf 'From: %s\r\nTo: %s\r\nSubject: Restore drill %s\r\nDate: %s\r\n\r\n' \
      "${DEFAULT_FROM_EMAIL:-$from}" "$to" "$result" "$(date -uR)"
    printf '%s\r\n\r\nGuide: docs/runbooks/restore.md\r\n' "$1"; } > /tmp/drill-mail.txt
  curl -sS -m 30 --ssl-reqd --netrc-file /tmp/netrc --url "$url" --mail-from "$from" "${rcpts[@]}" \
       -T /tmp/drill-mail.txt || echo "drill: could not email the result" >&2
  rm -f /tmp/netrc /tmp/drill-mail.txt
}

cleanup() {
  rm -f "$file"
  dropdb --if-exists "$db" 2>/dev/null || true
}
# shellcheck disable=SC2154  # status is set inside the trap itself
trap 'status=$?; cleanup; if [ "$status" -ne 0 ] && [ -z "$reported" ]; then report; fi' EXIT

[ -n "$latest" ] || { detail="no backup found in r2:${R2_BUCKET}/postgres/"; exit 1; }
taken=$(printf '%s' "$latest" | sed -E 's|.*topnotch-([0-9]{8})T([0-9]{2})([0-9]{2})([0-9]{2})Z.*|\1 \2:\3:\4|')
age_hours=$(( (started - $(date -u -d "$taken" +%s)) / 3600 ))

rclone copyto "r2:${R2_BUCKET}/postgres/${latest}" "$file"
createdb "$db"
if ! openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass env:BACKUP_PASSPHRASE -in "$file" \
     | pg_restore --no-owner --single-transaction --exit-on-error --dbname "$db"; then
  detail="restore failed"; exit 1
fi

count() { psql -X -qtA --dbname "$1" -c "$2"; }
tables=$(count "$db" "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
users=$(count "$db" "SELECT count(*) FROM accounts_user")
orders=$(count "$db" "SELECT count(*) FROM core_order")
live_tables=$(count "${PGDATABASE}" "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
detail="age_hours=${age_hours} tables=${tables}/${live_tables} users=${users} orders=${orders}"
if [ "$tables" -ge 10 ] && [ "$tables" -eq "$live_tables" ] && [ "$age_hours" -le 26 ]; then
  result=PASS
else
  detail="${detail} (expected every live table and a backup under 26 hours old)"
fi
report
[ "$result" = PASS ]
