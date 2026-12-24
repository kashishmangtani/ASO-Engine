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
# The server never builds a new release: it runs the image CI built and pushed for that exact commit
# (ghcr.io/<owner>/aso-engine:sha-<commit>), tagged locally as topnotch-web (staging: topnotch-web-staging), so a
# manual `docker compose up -d` keeps running the live release. Rolling back re-tags the previous commit's image.
# Exit codes: 2-3 refused, 4 this commit's image couldn't be pulled (nothing changed), 5 rolled back (previous
# version live), 6 rollback failed too.
set -eu

SHA="${SSH_ORIGINAL_COMMAND:-${1:-}}"
case "$SHA" in
    *[!0-9a-f]*|"") echo "deploy: expected a 40-character commit id" >&2; exit 2 ;;
esac
[ "${#SHA}" -eq 40 ] || { echo "deploy: expected a 40-character commit id" >&2; exit 2; }

case "${DEPLOY_TARGET:-production}" in
    production) BRANCH=main; ENV_FILE=.env;        COMPOSE_FILE=docker-compose.yml;         WEB=web;         TAG=topnotch-web ;;
    staging)    BRANCH=dev;  ENV_FILE=staging.env; COMPOSE_FILE=docker-compose.staging.yml; WEB=staging-web; TAG=topnotch-web-staging ;;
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
IMAGE_REPO="ghcr.io/kashishmangtani/aso-engine"

compose() {      # docker compose for this target, run from the deploy folder
    (cd "$REPO/deploy" && docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" "$@")
}

use_release() {  # use_release <commit>: point the local tag at the image CI built for that commit
    docker pull --quiet "$IMAGE_REPO:sha-$1" >/dev/null && docker tag "$IMAGE_REPO:sha-$1" "$TAG"
}

start() {        # start the checked-out commit's release (the tag already points at it)
    compose up -d --no-build --remove-orphans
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
    if use_release "$PREVIOUS"; then
        restarted() { start; }
    else
        # Releases deployed before CI published images have none: rebuild that commit from source instead.
        echo "deploy: no CI image for $PREVIOUS; rebuilding it from source" >&2
        restarted() { compose up -d --build --remove-orphans; }
    fi
    if restarted && healthy && checks_pass; then
        alert "$PREVIOUS" "$1"
        echo "deploy: rolled back; $PREVIOUS is live on https://$DOMAIN" >&2
        exit 5
    fi
    alert none "$1"
    echo "deploy: the rollback failed too; the site needs attention" >&2
    exit 6
}

if ! use_release "$SHA"; then
    echo "deploy: no CI-built image $IMAGE_REPO:sha-$SHA (did the build job finish?); nothing changed" >&2
    exit 4
fi
git checkout --quiet --detach "$SHA"
start || roll_back health
healthy || roll_back health
checks_pass || roll_back checks
echo "deploy: $SHA is live on https://$DOMAIN"
