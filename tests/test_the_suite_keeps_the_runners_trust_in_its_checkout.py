"""#958: the suite's own git configuration keeps the runner's `safe.directory` trust in the
checkout it runs from, so git works there when the box runs as another uid. Only that directory
is trusted — never `*`.

The ownership check is simulated with git's own `GIT_TEST_ASSUME_DIFFERENT_OWNER=1`, which makes
git treat every repository as owned by someone else — so it runs as root or not, with no chown and
no waiting. The git configuration under test is the one `tests/conftest.py` builds (the
`GIT_CONFIG_GLOBAL` every test gets), never one this file writes."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from tests import the_git_bed
from tests.the_runners_trust import CHECKOUT_ROOT, the_runners_trust_in_the_checkout

git_bed = the_git_bed.git_bed

OTHER_OWNER = {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}


def _git(repo: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    # the process environment as the suite's conftest left it: its GIT_CONFIG_GLOBAL and all
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, **(env or {})})


def _entries(config: Path) -> list[str]:
    done = subprocess.run(["git", "config", "--file", str(config), "--get-all", "safe.directory"],
                          capture_output=True, text=True)
    return done.stdout.splitlines()


def test_the_suites_git_config_trusts_the_checkout_root_and_nothing_else():
    suite = Path(os.environ["GIT_CONFIG_GLOBAL"])

    assert _entries(suite) == [str(CHECKOUT_ROOT)]
    assert "*" not in _entries(suite)


def test_the_trust_text_quotes_a_path_git_would_misread(tmp_path):
    root = tmp_path / 'a "odd" dir\\x'
    config = tmp_path / "gitconfig"
    config.write_text(the_runners_trust_in_the_checkout(root))

    assert _entries(config) == [str(root)]


def test_git_works_in_the_checkout_when_another_owner_has_it_under_the_suites_own_config():
    done = _git(CHECKOUT_ROOT, "rev-parse", "--git-dir", env=OTHER_OWNER)

    assert done.returncode == 0, done.stderr


def test_a_repository_owned_by_another_is_still_refused_under_the_suites_own_config(git_bed, tmp_path):
    other = the_git_bed.a_card_repository(git_bed, tmp_path / "other")

    assert _git(other, "rev-parse", "--git-dir").returncode == 0  # ours: no refusal
    refused = _git(other, "rev-parse", "--git-dir", env=OTHER_OWNER)

    assert refused.returncode != 0 and "dubious ownership" in refused.stderr
