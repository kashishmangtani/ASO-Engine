#!/bin/sh
# Deploy one commit to this server. Run by the GitHub "deploy" workflow through a forced SSH command, one key each:
#   ~deploy/.ssh/authorized_keys:
#   command="/home/deploy/topnotch/scripts/deploy.sh",no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-pty ssh-ed25519 AAAA... github-deploy
#   command="DEPLOY_TARGET=staging /home/deploy/topnotch-staging/scripts/deploy.sh",no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-pty ssh-ed25519 AAAA... github-staging
# Each key can do nothing except run this script for its own target. The only input is the commit id, which must be
# on origin/main (production) or origin/dev (staging). Staging has its own checkout, compose file and env file.
# By hand: scripts/deploy.sh <40-character commit id>     (staging: DEPLOY_TARGET=staging scripts/deploy.sh <id>)
#
# If the new version never becomes healthy or fails scripts/post_deploy_check.py, the previous version is put back
# and the owner is emailed (item 21). Only the code is rolled back: migrations stay applied, so every migration must
# keep working with the previous release's code (docs/18-deployment.md, "Rollback").
# Exit codes: 2-3 refused, 5 rolled back (previous version live), 6 rollback failed too.
set -eu

SHA="${SSH_ORIGINAL_COMMAND:-${1:-}}"
case "$SHA" in
    *[!0-9a-f]*|"") echo "deploy: expected a 40-character commit id" >&2; exit 2 ;;
esac
[ "${#SHA}" -eq 40 ] || { echo "deploy: expected a 40-character commit id" >&2; exit 2; }

case "${DEPLOY_TARGET:-production}" in
    production) BRANCH=main; ENV_FILE=.env;         COMPOSE_FILE=docker-compose.yml;         WEB=web ;;
    staging)    BRANCH=dev;  ENV_FILE=staging.env;  COMPOSE_FILE=docker-compose.staging.yml; WEB=staging-web ;;
    *) echo "deploy: unknown DEPLOY_TARGET" >&2; exit 2 ;;
esac

REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
git fetch --quiet origin "$BRANCH"
if ! git merge-base --is-ancestor "$SHA" "origin/$BRANCH"; then
    echo "deploy: $SHA is not on origin/$BRANCH; refusing" >&2
    exit 3
fi
PREVIOUS="$(git rev-parse --verify --quiet HEAD || echo none)"
DOMAIN="$(grep -E '^DOMAIN=' "deploy/$ENV_FILE" | cut -d= -f2-)"

compose() {      # docker compose for this target, run from the deploy folder
    (cd "$REPO/deploy" && docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" "$@")
}

start() {        # build and start the checked-out commit
    compose up -d --build --remove-orphans
}

healthy() {      # the web container's health check (it refuses to start on any insecure setting)
    i=0
    until [ "$(compose ps --format '{{.Health}}' "$WEB")" = "healthy" ]; do
        i=$((i + 1))
        if [ "$i" -gt 60 ]; then
            echo "deploy: web did not become healthy; recent logs:" >&2
            compose logs --tail 50 "$WEB" >&2
            return 1
        fi
        sleep 5
    done
}

checks_pass() {  # rule 17: security and working-site checks, run inside the web image, through Cloudflare
    compose exec -T "$WEB" python scripts/post_deploy_check.py "https://$DOMAIN"
}

alert() {        # alert <restored commit or none> <health|checks>; an alert failure never hides the real exit code
    compose exec -T "$WEB" python manage.py deploy_alert --failed "$SHA" --restored "$1" --reason "$2" \
        || echo "deploy: could not send the alert email" >&2
}

roll_back() {    # roll_back <health|checks>
    if [ "$PREVIOUS" = none ] || [ "$PREVIOUS" = "$SHA" ]; then
        echo "deploy: $SHA failed ($1) and there is no earlier version to go back to" >&2
        alert none "$1"
        exit 6
    fi
    echo "deploy: $SHA failed ($1); rolling back to $PREVIOUS" >&2
    git checkout --quiet --detach "$PREVIOUS"
    if start && healthy && checks_pass; then
        alert "$PREVIOUS" "$1"
        echo "deploy: rolled back; $PREVIOUS is live on https://$DOMAIN" >&2
        exit 5
    fi
    alert none "$1"
    echo "deploy: the rollback failed too; the site needs attention" >&2
    exit 6
}

git checkout --quiet --detach "$SHA"
start || roll_back health
healthy || roll_back health
checks_pass || roll_back checks
echo "deploy: $SHA is live on https://$DOMAIN"
