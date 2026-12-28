"""scripts/deploy.sh rolls back to the previous version when a deploy fails (production readiness item 21).

The real script runs under sh with stand-in `git` and `docker` commands that record what they were asked to do,
so each path (success, never healthy, checks fail, rollback fails, no earlier version) is exercised."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import SkipTest

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
NEW = "a" * 40
OLD = "b" * 40
SH = shutil.which("sh")

GIT = """#!/bin/sh
case "$1" in
  fetch) echo "fetch $4" >> "$STATE/log" ;;
  merge-base) [ "$4" = "origin/$ALLOWED_BRANCH" ] || exit 1 ;;
  rev-parse) echo "$PREVIOUS_SHA" ;;
  checkout) echo "$4" > "$STATE/current"; echo "checkout $4" >> "$STATE/log" ;;
esac
"""
DOCKER = """#!/bin/sh
current="$(cat "$STATE/image")"          # the release the local tag points at
case "$1" in
  pull) sha="${3##*:sha-}"
        case " $NO_IMAGE " in *" $sha "*) exit 1 ;; esac
        echo "pull $sha" >> "$STATE/log"; exit 0 ;;
  tag)  sha="${2##*:sha-}"; echo "$sha" > "$STATE/image"; echo "tag $sha $3" >> "$STATE/log"; exit 0 ;;
esac
case "$*" in
  *" up "*) case "$*" in *--build*) how=build; echo "$(cat "$STATE/current")" > "$STATE/image" ;; *) how=release ;; esac
            echo "up $(cat "$STATE/image") $how $3 $5" >> "$STATE/log" ;;
  *" ps "*) case " $UNHEALTHY " in *" $current "*) echo starting ;; *) echo healthy ;; esac ;;
  *"logs"*) : ;;
  *"post_deploy_check.py"*) echo "check $current" >> "$STATE/log"
                          case " $FAILING " in *" $current "*) exit 1 ;; esac ;;
  *"deploy_alert"*) args="$*"; echo "alert ${args#*deploy_alert }" >> "$STATE/log" ;;
esac
"""


class DeployScriptTests(SimpleTestCase):
    def setUp(self):
        if SH is None:
            raise SkipTest("needs a POSIX sh")
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.tmp_path = tmp_path
        repo, bin_dir, state = tmp_path / "repo", tmp_path / "bin", tmp_path / "state"
        self.repo, self.bin_dir, self.state = repo, bin_dir, state
        (repo / "scripts").mkdir(parents=True)
        (repo / "deploy").mkdir()
        bin_dir.mkdir()
        state.mkdir()
        shutil.copy(ROOT / "scripts" / "deploy.sh", repo / "scripts" / "deploy.sh")
        (repo / "deploy" / ".env").write_text("DOMAIN=site.example\n")
        (repo / "deploy" / "staging.env").write_text("DOMAIN=staging.site.example\n")
        (state / "current").write_text(OLD)
        (state / "image").write_text(OLD)
        for name, body in (("git", GIT), ("docker", DOCKER)):
            (bin_dir / name).write_text(body, newline="\n")
            (bin_dir / name).chmod(0o755)

    def go(self, previous=OLD, unhealthy="", failing="", target=None, allowed_branch=None, no_image=""):
        env = {**os.environ, "PATH": f"{self.bin_dir}{os.pathsep}{os.environ['PATH']}", "STATE": str(self.state),
               "PREVIOUS_SHA": previous, "UNHEALTHY": unhealthy, "FAILING": failing, "SSH_ORIGINAL_COMMAND": NEW,
               "ALLOWED_BRANCH": allowed_branch or ("dev" if target == "staging" else "main"),
               "NO_IMAGE": no_image}
        env.pop("DEPLOY_TARGET", None)
        if target:
            env["DEPLOY_TARGET"] = target
        # The health wait sleeps 5 s between tries; a stand-in sleep keeps the test fast.
        (self.bin_dir / "sleep").write_text("#!/bin/sh\nexit 0\n", newline="\n")
        (self.bin_dir / "sleep").chmod(0o755)
        done = subprocess.run([SH, str(self.repo / "scripts" / "deploy.sh")], env=env, capture_output=True, text=True,
                              timeout=60)
        log = (self.state / "log").read_text().splitlines() if (self.state / "log").exists() else []
        return done.returncode, log, (self.state / "image").read_text().strip()

    def test_a_good_deploy_stays_live(self):
        code, log, live = self.go()
        assert (code, live) == (0, NEW)
        assert log == ["fetch main", f"pull {NEW}", f"tag {NEW} topnotch-web", f"checkout {NEW}",
                       f"up {NEW} release docker-compose.yml .env", f"check {NEW}"]

    def test_failed_checks_roll_back_and_alert(self):
        code, log, live = self.go(failing=NEW)
        assert (code, live) == (5, OLD)
        assert log[-6:] == [f"checkout {OLD}", f"pull {OLD}", f"tag {OLD} topnotch-web",
                            f"up {OLD} release docker-compose.yml .env", f"check {OLD}",
                            f"alert --failed {NEW} --restored {OLD} --reason checks"]

    def test_never_healthy_rolls_back_without_running_checks_on_the_bad_version(self):
        code, log, live = self.go(unhealthy=NEW)
        assert (code, live) == (5, OLD)
        assert f"check {NEW}" not in log
        assert log[-1] == f"alert --failed {NEW} --restored {OLD} --reason health"

    def test_a_failed_rollback_says_so(self):
        code, log, _ = self.go(failing=f"{NEW} {OLD}")
        assert code == 6
        assert log[-1] == f"alert --failed {NEW} --restored none --reason checks"

    def test_no_earlier_version_means_no_rollback(self):
        code, log, _ = self.go(previous=NEW, failing=NEW)
        assert code == 6
        assert log[-1] == f"alert --failed {NEW} --restored none --reason checks"

    def test_refuses_anything_but_a_commit_id(self):
        env = {**os.environ, "SSH_ORIGINAL_COMMAND": "main; rm -rf /"}
        done = subprocess.run([SH, str(self.repo / "scripts" / "deploy.sh")], env=env, capture_output=True,
                              text=True, timeout=60)
        assert done.returncode == 2

    def test_staging_deploys_dev_with_its_own_compose_and_env_files(self):
        code, log, live = self.go(target="staging")
        assert (code, live) == (0, NEW)
        assert log == ["fetch dev", f"pull {NEW}", f"tag {NEW} topnotch-web-staging", f"checkout {NEW}",
                       f"up {NEW} release docker-compose.staging.yml staging.env", f"check {NEW}"]

    def test_production_refuses_a_commit_that_is_only_on_dev(self):
        code, log, live = self.go(allowed_branch="dev")
        assert (code, live) == (3, OLD)
        assert not any(line.startswith("up ") for line in log)

    def test_an_unknown_target_is_refused(self):
        code, log, _ = self.go(target="prod; rm -rf /")
        assert code == 2 and log == []

    def test_a_missing_ci_image_changes_nothing(self):
        code, log, live = self.go(no_image=NEW)
        assert (code, live) == (4, OLD)
        assert log == ["fetch main"]

    def test_rollback_rebuilds_an_old_release_that_has_no_ci_image(self):
        code, log, live = self.go(failing=NEW, no_image=OLD)
        assert (code, live) == (5, OLD)
        assert f"up {OLD} build docker-compose.yml .env" in log
        assert log[-1] == f"alert --failed {NEW} --restored {OLD} --reason checks"
