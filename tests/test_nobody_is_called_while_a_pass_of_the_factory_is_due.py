"""The first review rejects (a criterion not met) and the factory sends its own pass: the card says
what is true and nobody is asked to do anything; they hear if it ends with them.

The job's side (nobody is told while the pass is due; told when it ends with them; told at the
opening where the project allows no pass; a pass cut by a restart is a correction) is held on the real
workflow in `test_the_tech_lead_sends_one_pass_before_a_person_is_asked` and
`test_a_corrected_change_goes_in_when_a_new_review_approves_it`. Here, the walk that opens the pull
request, on the real runner, the real worktree box and real git.
"""
# ruff: noqa: F811
from __future__ import annotations

from beeverforge.contracts import AcceptanceCheck, JobState, ReviewResult
from tests.test_the_walk_names_the_commit_its_review_read import (  # noqa: F401
    Reviewer,
    _a_git_that_knows_nobody,
    _job,
    git_bed,
    world,
)


class Rejects(Reviewer):
    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        super().review(sandbox=sandbox, workspace=workspace, review_input=review_input)
        return ReviewResult(
            decision="rejected", score=40, summary="read", evidence_checked=True,
            acceptance=[AcceptanceCheck(criterion="1. it works", status="failed",
                                        evidence="shared.py:1", settled_by="pass")])


def _walk(tmp_path, world, *, watched=True, **more):
    runner, _box, forge, tracker, _origin = _job(tmp_path, world, reviewer=Rejects(),
                                                 watched=watched, review_mode="blocking", reviewers=["ana"], **more)
    result = runner.run("#41")
    return result, forge, tracker, runner


def test_the_card_says_the_factory_is_correcting_it_and_nobody_is_asked(tmp_path, world):
    result, forge, tracker, runner = _walk(tmp_path, world)

    assert result.state is JobState.PR_OPEN and result.auto_merge is False
    said = [c for c in tracker.comments if "the factory is correcting it" in c]
    assert len(said) == 1 and "A person completes it" not in said[0], tracker.comments
    assert all("A person completes it" not in c for c in tracker.comments)
    assert getattr(forge, "requested", []) == [], "reviewers were asked for what is being settled"
    assert [h.needs_person for h in result.handed_back or []][-1:] == [False]


def test_where_no_pass_follows_it_is_a_persons_as_it_always_was(tmp_path, world):
    result, forge, tracker, runner = _walk(tmp_path, world, watched=False)

    assert any("A person completes it" in c for c in tracker.comments), tracker.comments
    assert [h.needs_person for h in result.handed_back or []][-1:] == [True]
