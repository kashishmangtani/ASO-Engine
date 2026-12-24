#!/bin/bash
# Proves the real backup scripts work end to end (production readiness item 29), in CI on every PR:
# a database with the real schema and fake data -> backup.sh daily (encrypted) -> drill.sh (restores the newest
# backup into a throwaway database and checks it) -> restore.sh into a fresh database -> same row counts.
# Storage is a local folder standing in for R2 (rclone "local" remote); the backup image is built from
# deploy/backup, exactly as on the server.
#
# Needs: docker, a Postgres 16 superuser reachable from containers, and this repository's Python environment.
#   PGHOST / PGPORT / PGUSER / PGPASSWORD   superuser connection, as seen from inside a container
#   HOST_PG                                 the same server as seen from this machine (default localhost:$PGPORT)
#   DOCKER_NETWORK                          e.g. host on Linux CI (default: bridge)
#   PYTHON                                  default python
set -eu
set -o pipefail

PGPORT="${PGPORT:-5432}"; PGUSER="${PGUSER:-postgres}"
HOST_PG="${HOST_PG:-localhost:${PGPORT}}"
PYTHON="${PYTHON:-python}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
store="${work}/store"
mkdir -p "$store" && chmod 777 "$store"
passphrase="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(32))')"
src=roundtrip_src; dst=roundtrip_dst
super="postgres://${PGUSER}:${PGPASSWORD}@${HOST_PG}"

# Paths handed to docker: Windows paths under Git Bash (cygpath), unchanged on Linux.
host_path() { if command -v cygpath >/dev/null 2>&1; then cygpath -w "$1"; else printf '%s' "$1"; fi; }

psql_host() { psql -X -qtA "${super}/$1" -c "$2"; }
cleanup() {
  psql_host postgres "DROP DATABASE IF EXISTS ${src}" >/dev/null 2>&1 || true
  psql_host postgres "DROP DATABASE IF EXISTS ${dst}" >/dev/null 2>&1 || true
  # The backup container wrote the store as its own user, so empty it from a container first.
  docker run --rm -v "$(host_path "$store"):/store" --entrypoint /bin/sh topnotch-backup-roundtrip \
    -c 'rm -rf /store/r2 /store/offsite' >/dev/null 2>&1 || true
  rm -rf "$work" 2>/dev/null || true
}
# shellcheck disable=SC2154  # status is set inside the trap itself
trap 'status=$?; cleanup; exit $status' EXIT

echo "== source database: real migrations and fake data"
psql_host postgres "DROP DATABASE IF EXISTS ${src}" >/dev/null
psql_host postgres "CREATE DATABASE ${src}" >/dev/null
( cd "$REPO" && DJANGO_SETTINGS_MODULE=topnotch.settings_test SITE_ENVIRONMENT=staging \
    TEST_DATABASE_URL="${super}/${src}" "$PYTHON" manage.py migrate --noinput -v 0 \
  && DJANGO_SETTINGS_MODULE=topnotch.settings_test SITE_ENVIRONMENT=staging \
    TEST_DATABASE_URL="${super}/${src}" "$PYTHON" manage.py seed_staging )

echo "== backup image"
docker build -q -t topnotch-backup-roundtrip "$(host_path "$REPO/deploy/backup")" >/dev/null

run() {          # run <entrypoint> [args...] inside the backup image, against the local store
  docker run --rm --network "${DOCKER_NETWORK:-bridge}" --read-only --tmpfs /tmp:size=512m --cap-drop ALL \
    --security-opt no-new-privileges:true -v "$(host_path "$store"):/store" \
    -e PGHOST="${PGHOST}" -e PGPORT="${PGPORT}" -e PGUSER="${PGUSER}" -e PGPASSWORD -e PGDATABASE="$src" \
    -e BACKUP_PASSPHRASE="$passphrase" -e R2_BUCKET=/store/r2 -e RCLONE_CONFIG_R2_TYPE=local \
    -e DB_OWNER_ROLE="${PGUSER}" -e OFFSITE_BUCKET="${OFFSITE:-}" -e RCLONE_CONFIG_OFFSITE_TYPE=local \
    --entrypoint "$1" topnotch-backup-roundtrip "${@:2}"
}

echo "== backup.sh daily"
run /usr/local/bin/backup.sh daily
name=$(cd "${store}/r2/postgres/daily" && ls topnotch-*.dump.enc)
if head -c 16 "${store}/r2/postgres/daily/${name}" | grep -q PGDMP; then
  echo "backup is not encrypted" >&2; exit 1
fi

echo "== backup.sh hourly, with the second copy turned on"
OFFSITE=/store/offsite run /usr/local/bin/backup.sh hourly
ls "${store}/r2/postgres/hourly/"topnotch-*.dump.enc "${store}/offsite/postgres/hourly/"topnotch-*.dump.enc >/dev/null

echo "== drill.sh with the wrong passphrase must fail, and say so once"
if passphrase="wrong-passphrase-wrong-passphrase" run /usr/local/bin/drill.sh > "${work}/bad.txt" 2>&1; then
  echo "the drill passed with the wrong passphrase" >&2; exit 1
fi
[ "$(grep -c 'result=FAIL' "${work}/bad.txt")" = 1 ] || { cat "${work}/bad.txt" >&2; exit 1; }

echo "== drill.sh"
run /usr/local/bin/drill.sh | tee "${work}/drill.txt"
grep -q "result=PASS" "${work}/drill.txt"
ls "${store}/r2/drills/"*.txt >/dev/null

echo "== restore.sh into a fresh database"
psql_host postgres "CREATE DATABASE ${dst}" >/dev/null
docker run --rm --network "${DOCKER_NETWORK:-bridge}" --read-only --tmpfs /tmp:size=512m --cap-drop ALL \
  -v "$(host_path "$store"):/store" -e PGHOST="${PGHOST}" -e PGPORT="${PGPORT}" -e PGUSER="${PGUSER}" -e PGPASSWORD \
  -e PGDATABASE="$dst" -e BACKUP_PASSPHRASE="$passphrase" -e R2_BUCKET=/store/r2 -e RCLONE_CONFIG_R2_TYPE=local \
  -e DB_OWNER_ROLE="${PGUSER}" --entrypoint /usr/local/bin/restore.sh topnotch-backup-roundtrip "daily/${name}"

for table in accounts_user accounts_organisation core_order core_lead; do
  a=$(psql_host "$src" "SELECT count(*) FROM ${table}"); b=$(psql_host "$dst" "SELECT count(*) FROM ${table}")
  echo "${table}: ${a} -> ${b}"
  [ "$a" = "$b" ] && [ "$a" -gt 0 ] || { echo "row counts differ for ${table}" >&2; exit 1; }
done
echo "backup round trip: OK"
