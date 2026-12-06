"""#958: the suite's own git configuration keeps the runner's `safe.directory` trust in the
checkout it runs from, so git works there when the box runs as another uid. Only that directory
is trusted — never `*`."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests import the_git_bed
from tests.conftest import CHECKOUT_ROOT, the_runners_trust_in_the_checkout

git_bed = the_git_bed.git_bed


def _git(repo: Path, config: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_SYSTEM": os.devnull}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env)


def _entries(config: Path) -> list[str]:
    done = subprocess.run(["git", "config", "--file", str(config), "--get-all", "safe.directory"],
                          capture_output=True, text=True)
    return done.stdout.splitlines()


def test_the_suites_git_config_trusts_the_checkout_root_and_nothing_else(tmp_path):
    suite = Path(os.environ["GIT_CONFIG_GLOBAL"])

    assert _entries(suite) == [str(CHECKOUT_ROOT)]
    assert "*" not in _entries(suite)


def test_the_trust_text_quotes_a_path_git_would_misread(tmp_path):
    root = tmp_path / 'a "odd" dir\\x'
    config = tmp_path / "gitconfig"
    config.write_text(the_runners_trust_in_the_checkout(root))

    assert _entries(config) == [str(root)]


@pytest.mark.skipif(os.geteuid() != 0, reason="needs root to give a repository to another uid")
def test_git_works_in_a_repository_owned_by_another_uid_when_the_runner_trusts_it(git_bed, tmp_path):
    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "checkout")
    other = the_git_bed.a_card_repository(git_bed, tmp_path / "other")
    empty = tmp_path / "empty-gitconfig"
    empty.write_text("")
    for owned in (repo, other):
        subprocess.run(["chown", "-R", "12345:12345", str(owned)], check=True)

    # without the trust: git refuses — the test is real
    refused = _git(repo, empty, "rev-parse", "HEAD")
    assert refused.returncode != 0 and "dubious ownership" in refused.stderr

    trusting = tmp_path / "trusting-gitconfig"
    trusting.write_text(the_runners_trust_in_the_checkout(repo))
    assert _git(repo, trusting, "rev-parse", "HEAD").returncode == 0

    # a sibling the config does not name is still refused
    assert _git(other, trusting, "rev-parse", "--git-dir").returncode != 0
