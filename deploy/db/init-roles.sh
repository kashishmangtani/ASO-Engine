#!/bin/sh
# Database roles for row-level security (rule 1). Postgres runs this once, when the data volume is
# first created (docker-entrypoint-initdb.d). For a database that already exists, run it by hand:
#   docker compose exec db sh /docker-entrypoint-initdb.d/10-roles.sh
# It is safe to run again: it only creates what is missing and resets the two passwords.
#
#   topnotch        superuser from POSTGRES_USER. Bootstrap and backups only (pg_dump must see every row).
#   topnotch_owner  owns the tables and runs migrations. Not a superuser, so the FORCED policies apply to it.
#   topnotch_app    what the website connects as: read and write rows only, no table changes,
#                   and every query is limited by the row-level security policies.
set -eu
: "${DB_OWNER_PASSWORD:?set DB_OWNER_PASSWORD in deploy/.env}"
: "${DB_APP_PASSWORD:?set DB_APP_PASSWORD in deploy/.env}"
DB="${POSTGRES_DB:-topnotch}"

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER:-topnotch}" --dbname "$DB" \
     -v owner_pw="$DB_OWNER_PASSWORD" -v app_pw="$DB_APP_PASSWORD" -v db="$DB" <<'SQL'
SELECT 'CREATE ROLE topnotch_owner LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'topnotch_owner')\gexec
SELECT 'CREATE ROLE topnotch_app LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'topnotch_app')\gexec
ALTER ROLE topnotch_owner LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD :'owner_pw';
ALTER ROLE topnotch_app   LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD :'app_pw';

ALTER DATABASE :"db" OWNER TO topnotch_owner;
ALTER SCHEMA public OWNER TO topnotch_owner;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"db" TO topnotch_app;
GRANT USAGE ON SCHEMA public TO topnotch_app;

-- Tables and sequences the owner creates later (every migration) are usable by the app automatically.
ALTER DEFAULT PRIVILEGES FOR ROLE topnotch_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO topnotch_app;
ALTER DEFAULT PRIVILEGES FOR ROLE topnotch_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO topnotch_app;
-- And the ones that already exist (when run by hand on an existing database).
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO topnotch_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO topnotch_app;
SQL
echo "init-roles: topnotch_owner and topnotch_app are ready"
