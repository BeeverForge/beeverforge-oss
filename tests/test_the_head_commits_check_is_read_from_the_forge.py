"""#1200 — what the forge says about ONE named check on the pull request's HEAD commit, and the
merge pinned to that commit.

The platform actions the GitHub row makes here, and what each failure means:

    read the head commit of the pull request      `gh pr view --json headRefOid`
    read that commit's statuses                   `gh api repos/<repo>/commits/<sha>/statuses`
    read that commit's check runs                 `gh api repos/<repo>/commits/<sha>/check-runs`
    merge the pull request at that head           `gh pr merge --squash --admin
                                                   --match-head-commit <sha>`

Any read failing is `unreadable`, never `absent` and never `success`: a failed lookup is unknown,
and unknown is not passed. A head that could not be read is no head, and a merge with no head, or
on a forge that cannot pin one, is refused. A refused merge raises, and the job stays where it was.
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
        if args[:2] == ["pr", "merge"]:
            return _done()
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


# ── the head the check was read on is the head that merges (#1200) ──────────────────────────────

def test_the_head_is_read_on_its_own():
    assert _Gh(head=HEAD).pr_head_sha(pr=PR) == HEAD
    assert _Gh(fail=("headRefOid",)).pr_head_sha(pr=PR) == ""
    assert _Gh(head="not a sha").pr_head_sha(pr=PR) == ""


def test_a_check_asked_of_a_given_head_is_read_on_that_commit_and_the_pull_request_is_not_read():
    forge = _Gh(statuses={OLD: [_status("c", "success")]}, head=HEAD)
    assert forge.pr_head_check(pr=PR, check="c", head=OLD) == "success"
    assert not any(a[:2] == ["pr", "view"] for a in forge.asked), forge.asked
    assert all(f"/commits/{OLD}/" in " ".join(a) for a in forge.asked), forge.asked


def test_the_core_reads_the_head_and_a_forge_that_cannot_as_no_head():
    from beeverforge.adapters.forge.base import head_sha_of

    assert head_sha_of(_Gh(head=HEAD), PR) == HEAD
    assert head_sha_of(object(), PR) == ""

    class Boom:
        def pr_head_sha(self, *, pr):
            raise RuntimeError("nope")

    assert head_sha_of(Boom(), PR) == ""


def test_a_pinned_merge_tells_github_the_head_it_must_still_be():
    forge = _Gh()
    forge.force_merge_pinned(pr=PR, head=HEAD)
    [merge] = [a for a in forge.asked if a[:2] == ["pr", "merge"]]
    assert merge[merge.index("--match-head-commit") + 1] == HEAD, merge
    assert "--admin" in merge and "--squash" in merge, merge


def test_a_pinned_merge_github_refused_raises():
    forge = _Gh(fail=("--match-head-commit",))
    try:
        forge.force_merge_pinned(pr=PR, head=HEAD)
    except Exception as exc:  # noqa: BLE001 — any refusal: the job stays where it was
        assert "merge" in str(exc)
    else:
        raise AssertionError("a refused pinned merge was taken as merged")


def test_the_core_refuses_to_merge_on_a_forge_that_cannot_pin_the_head():
    """A forge with no pinned merge is not merged unpinned: a push that lands between the read of
    the check and the merge would go in unchecked."""
    import pytest

    from beeverforge.adapters.forge.base import force_merge_at

    class Unpinned:
        merged = False

        def force_merge(self, *, pr):
            self.merged = True

    forge = Unpinned()
    with pytest.raises(RuntimeError, match="head"):
        force_merge_at(forge, PR, HEAD)
    assert not forge.merged
    with pytest.raises(RuntimeError, match="head"):
        force_merge_at(_Gh(), PR, "")


def test_the_core_asks_the_check_of_the_head_it_was_given():
    forge = _Gh(statuses={OLD: [_status("c", "success")]}, head=HEAD)
    assert head_check_of(forge, PR, "c") == "absent"
    assert head_check_of(forge, PR, "c", head=OLD) == "success"


def test_the_core_keeps_only_a_sha_for_a_head():
    from beeverforge.adapters.forge.base import head_sha_of

    class Odd:
        def pr_head_sha(self, *, pr):
            return "green"

    assert head_sha_of(Odd(), PR) == ""
