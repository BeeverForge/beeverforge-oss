"""#1200 — what the forge says about ONE named check on the pull request's HEAD commit.

The platform actions this reads, and what each failure means (the PR lists the same):

    read the head commit of the pull request      `gh pr view --json headRefOid`
    read that commit's statuses                   `gh api repos/<repo>/commits/<sha>/statuses`
    read that commit's check runs                 `gh api repos/<repo>/commits/<sha>/check-runs`

Any of them failing is `unreadable`, never `absent` and never `success`: a failed lookup is
unknown, and unknown is not passed.
"""

from __future__ import annotations

import json
import subprocess

from beeverforge.adapters.forge.base import head_check_of
from beeverforge.adapters.forge.github import GitHubForge

PR = "https://github.com/acme/app/pull/7"
HEAD, OLD = "a" * 40, "b" * 40


def _done(out="", code=0, err=""):
    return subprocess.CompletedProcess([], code, stdout=out, stderr=err)


class _Gh(GitHubForge):
    """GitHub as the CLI would answer it: statuses and check runs by commit."""

    def __init__(self, *, statuses=None, runs=None, head=HEAD, fail=()):
        super().__init__("acme/app", token="t")
        self.statuses, self.runs, self.head, self.fail = statuses or {}, runs or {}, head, fail
        self.asked: list[list[str]] = []

    def _gh(self, args, timeout=120, *, stdin=None):
        self.asked.append(args)
        joined = " ".join(args)
        if any(f in joined for f in self.fail):
            return _done(code=1, err="HTTP 502")
        if args[:2] == ["pr", "view"]:
            return _done(self.head + "\n")
        sha = next(a for a in args if "/commits/" in a).split("/commits/")[1].split("/")[0]
        if joined.endswith("/statuses?per_page=100") or "/statuses" in joined:
            return _done(json.dumps(self.statuses.get(sha, [])))
        return _done(json.dumps({"check_runs": self.runs.get(sha, [])}))


def _status(context, state):
    return {"context": context, "state": state}


def test_a_status_on_the_head_that_succeeded_is_success():
    forge = _Gh(statuses={HEAD: [_status("opus/semantic-review", "success")]})
    assert forge.pr_head_check(pr=PR, check="opus/semantic-review") == "success"


def test_a_pass_on_an_older_commit_does_not_count():
    forge = _Gh(statuses={OLD: [_status("opus/semantic-review", "success")]})
    assert forge.pr_head_check(pr=PR, check="opus/semantic-review") == "absent"


def test_the_newest_status_of_a_context_is_the_one_that_counts():
    forge = _Gh(statuses={HEAD: [_status("opus/semantic-review", "failure"),
                                 _status("opus/semantic-review", "success")]})
    assert forge.pr_head_check(pr=PR, check="opus/semantic-review") == "failure"


def test_pending_and_error_read_as_they_are():
    assert _Gh(statuses={HEAD: [_status("c", "pending")]}).pr_head_check(
        pr=PR, check="c") == "pending"
    assert _Gh(statuses={HEAD: [_status("c", "error")]}).pr_head_check(
        pr=PR, check="c") == "failure"


def test_a_check_run_of_that_name_is_read_too():
    runs = {HEAD: [{"name": "c", "status": "completed", "conclusion": "success"}]}
    assert _Gh(runs=runs).pr_head_check(pr=PR, check="c") == "success"
    runs = {HEAD: [{"name": "c", "status": "in_progress", "conclusion": None}]}
    assert _Gh(runs=runs).pr_head_check(pr=PR, check="c") == "pending"
    runs = {HEAD: [{"name": "c", "status": "completed", "conclusion": "cancelled"}]}
    assert _Gh(runs=runs).pr_head_check(pr=PR, check="c") == "failure"


def test_a_check_nobody_reported_is_absent():
    assert _Gh(statuses={HEAD: [_status("other", "success")]}).pr_head_check(
        pr=PR, check="c") == "absent"


def test_a_failed_read_is_unreadable_not_absent():
    for failing in ("headRefOid", "/statuses", "/check-runs"):
        forge = _Gh(statuses={HEAD: [_status("c", "success")]}, fail=(failing,))
        assert forge.pr_head_check(pr=PR, check="c") == "unreadable", failing


def test_the_core_reads_a_forge_that_has_no_such_read_as_unreadable():
    assert head_check_of(object(), PR, "c") == "unreadable"


def test_the_core_reads_a_forge_that_raises_as_unreadable():
    class Boom:
        def pr_head_check(self, *, pr, check):
            raise RuntimeError("nope")

    assert head_check_of(Boom(), PR, "c") == "unreadable"


def test_the_core_keeps_only_the_five_words():
    class Odd:
        def pr_head_check(self, *, pr, check):
            return "green"

    assert head_check_of(Odd(), PR, "c") == "unreadable"
