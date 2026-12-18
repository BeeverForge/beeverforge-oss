"""#1200 — every forge row answers `pr_head_check` in the contract's words, or honestly not at all.

`head_check_of` is the one door the merge watch asks through. For each shipped forge row:

- GitHub reads the head commit's statuses and check runs, and answers `success` | `failure` |
  `pending` | `absent`; a failed read of any of its three calls is `unreadable`.
- Azure Repos and the local forge keep no per-commit named status this platform reads, so they
  answer `unreadable` — which settles nothing. They must NEVER answer `success`.
- A row whose method raises, or answers a word outside the contract, is `unreadable`.

Each adapter is driven through its real code, against a fake at the one place it touches its
vendor (`gh` for GitHub); the Azure and local rows are the real classes.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from beeverforge.adapters.forge.azure_devops import AzureReposForge
from beeverforge.adapters.forge.base import HEAD_CHECK_STATES, head_check_of
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.forge.local import LocalForge

PR = "https://github.com/acme/app/pull/7"
NAMED = "opus/semantic-review"
HEAD, OLD = "b" * 40, "a" * 40


def _done(out="", code=0, err=""):
    return subprocess.CompletedProcess([], code, stdout=out, stderr=err)


def _github(statuses=None, runs=None, fail=""):
    forge = GitHubForge("acme/app", token="t")

    def gh(args, timeout=120, *, stdin=None):
        joined = " ".join(args)
        if fail and fail in joined:
            return _done(code=1, err="HTTP 502")
        if args[:2] == ["pr", "view"]:
            return _done(HEAD + "\n")
        if "/statuses" in joined:
            return _done(json.dumps((statuses or {}).get(HEAD, [])))
        return _done(json.dumps({"check_runs": (runs or {}).get(HEAD, [])}))

    forge._gh = gh  # type: ignore[method-assign]
    return forge


def _azure():
    return AzureReposForge.__new__(AzureReposForge)


def _local(tmp_path):
    return LocalForge("shop", str(tmp_path / "shop"), db_path=tmp_path / "board.db")


def test_github_answers_each_state_of_the_named_check_on_the_head():
    ok = {HEAD: [{"context": NAMED, "state": "success"}]}
    assert head_check_of(_github(statuses=ok), PR, NAMED) == "success"
    pend = {HEAD: [{"context": NAMED, "state": "pending"}]}
    assert head_check_of(_github(statuses=pend), PR, NAMED) == "pending"
    bad = {HEAD: [{"context": NAMED, "state": "failure"}]}
    assert head_check_of(_github(statuses=bad), PR, NAMED) == "failure"
    assert head_check_of(_github(statuses={OLD: ok[HEAD]}), PR, NAMED) == "absent"
    run = {HEAD: [{"name": NAMED, "status": "completed", "conclusion": "success"}]}
    assert head_check_of(_github(runs=run), PR, NAMED) == "success"


@pytest.mark.parametrize("fail", ["pr view", "/statuses", "/check-runs"])
def test_github_failing_any_of_its_three_reads_is_unreadable(fail):
    ok = {HEAD: [{"context": NAMED, "state": "success"}]}
    assert head_check_of(_github(statuses=ok, fail=fail), PR, NAMED) == "unreadable"


def test_azure_repos_keeps_no_such_read_and_never_says_success():
    assert head_check_of(_azure(), PR, NAMED) == "unreadable"


def test_the_local_forge_keeps_no_such_read_and_never_says_success(tmp_path):
    assert head_check_of(_local(tmp_path), PR, NAMED) == "unreadable"


@pytest.mark.parametrize("make", [
    lambda tmp: _github(statuses={HEAD: [{"context": NAMED, "state": "success"}]}),
    lambda tmp: _azure(),
    lambda tmp: _local(tmp),
], ids=["github", "azure repos", "local"])
def test_every_row_answers_a_word_of_the_contract(make, tmp_path):
    assert head_check_of(make(tmp_path), PR, NAMED) in HEAD_CHECK_STATES


def test_a_row_that_raises_or_answers_outside_the_contract_is_unreadable():
    class Raises:
        def pr_head_check(self, *, pr, check):
            raise RuntimeError("boom")

    class Odd:
        def pr_head_check(self, *, pr, check):
            return "green"

    assert head_check_of(Raises(), PR, NAMED) == "unreadable"
    assert head_check_of(Odd(), PR, NAMED) == "unreadable"
