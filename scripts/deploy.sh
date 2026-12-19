#!/bin/sh
# Deploy one commit of `main` to this server. Run by the GitHub "deploy" workflow through a forced SSH command:
#   ~deploy/.ssh/authorized_keys:
#   command="/home/deploy/topnotch/scripts/deploy.sh",no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-pty ssh-ed25519 AAAA... github-deploy
# The key can do nothing except run this script. The only input is the commit id, which must be on origin/main.
# By hand: scripts/deploy.sh <40-character commit id>
set -eu

SHA="${SSH_ORIGINAL_COMMAND:-${1:-}}"
case "$SHA" in
    *[!0-9a-f]*|"") echo "deploy: expected a 40-character commit id" >&2; exit 2 ;;
esac
[ "${#SHA}" -eq 40 ] || { echo "deploy: expected a 40-character commit id" >&2; exit 2; }

REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
git fetch --quiet origin main
if ! git merge-base --is-ancestor "$SHA" origin/main; then
    echo "deploy: $SHA is not on origin/main; refusing" >&2
    exit 3
fi
git checkout --quiet --detach "$SHA"

cd deploy
docker compose up -d --build --remove-orphans

# Wait for the web container's health check (it refuses to start on any insecure setting).
i=0
until [ "$(docker compose ps --format '{{.Health}}' web)" = "healthy" ]; do
    i=$((i + 1))
    if [ "$i" -gt 60 ]; then
        echo "deploy: web did not become healthy; recent logs:" >&2
        docker compose logs --tail 50 web >&2
        exit 4
    fi
    sleep 5
done

# Rule 17: security check after every deploy.
DOMAIN="$(grep -E '^DOMAIN=' .env | cut -d= -f2-)"
# Runs inside the web image, which has its Python dependencies; it reaches the site through Cloudflare.
docker compose exec -T web python scripts/post_deploy_check.py "https://$DOMAIN"
echo "deploy: $SHA is live on https://$DOMAIN"
