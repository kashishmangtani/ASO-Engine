"""scripts/deploy.sh rolls back to the previous version when a deploy fails (production readiness item 21).

The real script runs under sh with stand-in `git` and `docker` commands that record what they were asked to do,
so each path (success, never healthy, checks fail, rollback fails, no earlier version) is exercised."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NEW = "a" * 40
OLD = "b" * 40
SH = shutil.which("sh")

GIT = """#!/bin/sh
case "$1" in
  fetch) exit 0 ;;
  merge-base) exit 0 ;;
  rev-parse) echo "$PREVIOUS_SHA" ;;
  checkout) echo "$4" > "$STATE/current"; echo "checkout $4" >> "$STATE/log" ;;
esac
"""
DOCKER = """#!/bin/sh
current="$(cat "$STATE/current")"
case "$*" in
  *" up "*) echo "up $current" >> "$STATE/log" ;;
  *" ps "*) case " $UNHEALTHY " in *" $current "*) echo starting ;; *) echo healthy ;; esac ;;
  *"logs"*) : ;;
  *"post_deploy_check.py"*) echo "check $current" >> "$STATE/log"
                          case " $FAILING " in *" $current "*) exit 1 ;; esac ;;
  *"deploy_alert"*) shift 7; echo "alert $*" >> "$STATE/log" ;;
esac
"""


@pytest.fixture
def run(tmp_path):
    if SH is None:
        pytest.skip("needs a POSIX sh")
    repo, bin_dir, state = tmp_path / "repo", tmp_path / "bin", tmp_path / "state"
    (repo / "scripts").mkdir(parents=True)
    (repo / "deploy").mkdir()
    bin_dir.mkdir()
    state.mkdir()
    shutil.copy(ROOT / "scripts" / "deploy.sh", repo / "scripts" / "deploy.sh")
    (repo / "deploy" / ".env").write_text("DOMAIN=site.example\n")
    (state / "current").write_text(OLD)
    for name, body in (("git", GIT), ("docker", DOCKER)):
        (bin_dir / name).write_text(body, newline="\n")
        (bin_dir / name).chmod(0o755)

    def go(previous=OLD, unhealthy="", failing=""):
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "STATE": str(state),
               "PREVIOUS_SHA": previous, "UNHEALTHY": unhealthy, "FAILING": failing, "SSH_ORIGINAL_COMMAND": NEW}
        # The health wait sleeps 5 s between tries; a stand-in sleep keeps the test fast.
        (bin_dir / "sleep").write_text("#!/bin/sh\nexit 0\n", newline="\n")
        (bin_dir / "sleep").chmod(0o755)
        done = subprocess.run([SH, str(repo / "scripts" / "deploy.sh")], env=env, capture_output=True, text=True,
                              timeout=60)
        log = (state / "log").read_text().splitlines() if (state / "log").exists() else []
        return done.returncode, log, (state / "current").read_text().strip()
    return go


def test_a_good_deploy_stays_live(run):
    code, log, live = run()
    assert (code, live) == (0, NEW)
    assert log == [f"checkout {NEW}", f"up {NEW}", f"check {NEW}"]


def test_failed_checks_roll_back_and_alert(run):
    code, log, live = run(failing=NEW)
    assert (code, live) == (5, OLD)
    assert log[-4:] == [f"checkout {OLD}", f"up {OLD}", f"check {OLD}",
                        f"alert --failed {NEW} --restored {OLD} --reason checks"]


def test_never_healthy_rolls_back_without_running_checks_on_the_bad_version(run):
    code, log, live = run(unhealthy=NEW)
    assert (code, live) == (5, OLD)
    assert f"check {NEW}" not in log
    assert log[-1] == f"alert --failed {NEW} --restored {OLD} --reason health"


def test_a_failed_rollback_says_so(run):
    code, log, _ = run(failing=f"{NEW} {OLD}")
    assert code == 6
    assert log[-1] == f"alert --failed {NEW} --restored none --reason checks"


def test_no_earlier_version_means_no_rollback(run):
    code, log, _ = run(previous=NEW, failing=NEW)
    assert code == 6
    assert log[-1] == f"alert --failed {NEW} --restored none --reason checks"


def test_refuses_anything_but_a_commit_id(run, tmp_path):
    env = {**os.environ, "SSH_ORIGINAL_COMMAND": "main; rm -rf /"}
    done = subprocess.run([SH, str(tmp_path / "repo" / "scripts" / "deploy.sh")], env=env, capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 2
