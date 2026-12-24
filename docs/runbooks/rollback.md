# Runbook: rolling back a release

Every commit merged to `dev` or `main` gets one image, built and scanned once in CI and published as
`ghcr.io/kashishmangtani/aso-engine:sha-<commit>`. Staging and production run that exact image; the server never
rebuilds a release. Rolling back means pointing the site at the previous commit's image again: seconds, not a
rebuild.

## 1. Automatic rollback (nothing to do)
`scripts/deploy.sh` waits for the new release to be healthy, then runs `scripts/post_deploy_check.py`. If either
fails it switches back to the previous release, checks that one too, and emails `ALERT_EMAILS`:
- "Deploy failed, rolled back": the old release is live. Read the failed run's log in GitHub Actions, fix on `dev`,
  and promote again.
- "Deploy failed, rollback failed": the site needs attention now. Go to section 2.

The workflow's exit code says the same: 4 the new image wasn't found (nothing changed), 5 rolled back, 6 rollback
failed.

## 2. Rolling back by hand
Use this when a release passed its checks but turns out to be wrong (a bug customers found, a bad price).

1. Find the commit to go back to: the last good merge on `main` (GitHub → Commits), or on the server
   `docker images ghcr.io/kashishmangtani/aso-engine` (newest first).
2. The normal way, which keeps the audit trail: revert the bad PR on GitHub (it makes a new commit on `dev`),
   promote `dev` → `main`, and approve the deploy. A revert is a new commit, so it has its own image.
3. The fast way, while the revert is going through (production, as the `deploy` user):
   ```
   cd ~/topnotch
   git checkout --detach <good commit>
   docker pull ghcr.io/kashishmangtani/aso-engine:sha-<good commit>
   docker tag ghcr.io/kashishmangtani/aso-engine:sha-<good commit> topnotch-web
   cd deploy && docker compose up -d --no-build --remove-orphans
   docker compose exec -T web python scripts/post_deploy_check.py https://<site>
   ```
   (Staging: `~/topnotch-staging`, tag `topnotch-web-staging`, and add
   `-f docker-compose.staging.yml --env-file staging.env` to each `docker compose`.)
4. The next normal deploy moves the server forward again, so make sure the revert lands first.

## 3. When a migration is involved
Rolling back changes the code, never the database. That is safe only because every migration keeps the previous
release working (the "expand, then contract" rule in `docs/18-deployment.md`, enforced by
`core/tests/test_migration_safety.py`):
- **Expand** release: add columns as nullable (or with `db_default`), add tables. The old code ignores them.
- **Contract** release, at least one deploy later: remove what the code no longer uses, or make a column required.
A migration that can't follow the rule must say why in `ROLLBACK_SAFE = "..."`, and its PR must say what to do if
that release has to be rolled back.

**Never** undo a migration on production by hand (`migrate <app> <earlier>`) without a fresh backup and a restore
drill first (`docs/runbooks/restore.md`). Reversing a migration that dropped data doesn't bring the data back.

## 4. Releases from before images existed
Commits deployed before CI published images have none. `deploy.sh` rebuilds such a commit from source on the
server if it has to roll back to it, and says so in the log.
