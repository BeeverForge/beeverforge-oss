"""A re-review at the merge gate is said on the card, and decides the merge again (K8, live).

WHAT HAPPENED. A job waited at its merge gate on a pull request of two prose documents: its review,
by the build before K8, said every criterion was checked only by reading. An operator asked for a
fresh review (`beeverforge act review`). The job showed "repairing" for under a minute and went
back to "waiting for your merge": no new comment anywhere, the verdict on the card unchanged, no
line in the worker's log. Read from the code: the re-review rewrote only the pull request's own
review section and the gate's verdict; a re-review that came back without one said why only in the
gate's note, which the watch rebuilds on its next round; and nothing ever asked the merge policy
again — the job kept the `auto_merge` decided once, when the pull request opened.

THE RULE PINNED HERE (the box's and the worker's halves; the workflow's are
`test_a_re_review_at_the_gate_ends_in_a_written_outcome.py`):

  1. the re-review hands back K8's inputs — `document`, `prose_only`, `reading_criteria` — read
     from the card and the pull request's paths, as the first run records them;
  2. handed what the first decision read (`RunResult.decision_inputs`: the gates, the risk, the
     protected paths, the census, the knowledge stance, the look), it asks THE SAME
     `should_auto_merge`, with the project's manifest and profile, on the new verdict — so a
     prose-only change whose criteria were read as met merges, and a failed gate, a rejected
     review, an unread diff, a change of code or a project that merges by hand still hold;
  3. the worker says the outcome on the card: the new verdict and whether it merges, or the
     reason nothing was read again.
"""
# ruff: noqa: F811 — `repo` is a fixture, imported by name

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from beeverforge.contracts import (
    AcceptanceCriterion,
    JobState,
    Manifest,
    ReviewResult,
    RunResult,
    Ticket,
)
from beeverforge.contracts.review import AcceptanceCheck
from beeverforge.contracts.run import ValidationResult
from tests.test_a_re_review_reads_a_branch_checked_out_elsewhere import repo  # noqa: F401
from tests.test_walking_skeleton import FakeForge, FakeTracker, _runner

PR = "https://forge/pr/9"
BRANCH = "beeverforge/9"
DOC = "docs/rules/assessment-rules.md"
CRITERIA = [f"`{DOC}` lists every rule with its identifier",
            "every rule names the input it reads"]


def _git(args: list[str], cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _pull_request(repo: Path, *, path: str = DOC, text: str = "# Rules\n\n1. R-1 reads A\n"):
    _git(["checkout", "-b", BRANCH], repo)
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "the document"], repo)
    _git(["push", "-u", "origin", BRANCH], repo)
    _git(["checkout", "main"], repo)


def _card() -> Ticket:
    return Ticket(id="#9", title="Write the assessment rules document",
                  objective=f"Write {DOC}", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text=c) for c in CRITERIA])


class _Reader:
    """The independent reviewer, as it reads a document: every criterion judged by reading."""

    def __init__(self, decision: str = "approved", status: str = "passed") -> None:
        self.decision, self.status = decision, status

    def review(self, *, sandbox, workspace, review_input):
        return ReviewResult(
            decision=self.decision, score=90 if self.decision != "rejected" else 30,
            summary="read against the card",
            acceptance=[AcceptanceCheck(criterion=c, status=self.status,
                                        evidence=f"read in {DOC}") for c in CRITERIA])


def _first(*, passed: bool = True, **more) -> dict:
    """What the first decision read, as the workflow hands it to the re-review."""
    return RunResult(ticket_id="#9", state=JobState.PR_OPEN, pr_url=PR, validations=[
        ValidationResult(name="test", command="true", exit_code=0 if passed else 1,
                         passed=passed)], **more).decision_inputs()


def _machine(repo: Path, tmp_path: Path, *, reviewer=None, policy: str = "auto"):
    tracker = FakeTracker(_card())
    runner = _runner(repo, tracker, Manifest(merge_policy=policy, validate={"test": "true"}),
                     tmp_path, forge=FakeForge(), reviewer=reviewer or _Reader())
    return runner, tracker


# ── 1. K8's inputs ─────────────────────────────────────────────────────────────────────────────

def test_the_re_review_hands_back_what_the_change_is(repo, tmp_path):
    _pull_request(repo)
    runner, _ = _machine(repo, tmp_path)

    got = runner.review_pr("#9", pr_url=PR, decided_from=_first())

    assert got.review is not None and got.state is JobState.PR_OPEN
    assert got.document and got.prose_only is True
    assert got.reading_criteria == CRITERIA


# ── 2. the same decision, asked again ──────────────────────────────────────────────────────────

def test_a_prose_change_whose_criteria_were_read_as_met_merges(repo, tmp_path):
    _pull_request(repo)
    runner, _ = _machine(repo, tmp_path)

    assert runner.review_pr("#9", pr_url=PR, decided_from=_first()).auto_merge is True


def test_a_failed_gate_still_holds(repo, tmp_path):
    _pull_request(repo)
    runner, _ = _machine(repo, tmp_path)

    assert runner.review_pr("#9", pr_url=PR, decided_from=_first(passed=False)).auto_merge is False


def test_a_rejected_review_still_holds(repo, tmp_path):
    _pull_request(repo)
    runner, _ = _machine(repo, tmp_path, reviewer=_Reader(decision="rejected"))

    assert runner.review_pr("#9", pr_url=PR, decided_from=_first()).auto_merge is False


def test_a_criterion_left_unknown_still_holds(repo, tmp_path):
    _pull_request(repo)
    runner, _ = _machine(repo, tmp_path, reviewer=_Reader(status="unknown"))

    assert runner.review_pr("#9", pr_url=PR, decided_from=_first()).auto_merge is False


def test_an_unread_diff_still_holds(repo, tmp_path, monkeypatch):
    from beeverforge.orchestrator.machine import DiffPathsUnread

    _pull_request(repo)
    runner, _ = _machine(repo, tmp_path)

    def _unread(*_a, **_k):
        raise DiffPathsUnread(128, "fatal: bad revision")

    monkeypatch.setattr(runner, "_pr_diff_paths", _unread)
    got = runner.review_pr("#9", pr_url=PR, decided_from=_first())

    assert got.auto_merge is False and got.prose_only is None


def test_a_hold_the_first_decision_read_still_holds(repo, tmp_path):
    """A hold no head can say anything about — here, a suite that stopped collecting — is the
    first decision's, and it holds."""
    _pull_request(repo)
    runner, _ = _machine(repo, tmp_path)

    got = runner.review_pr("#9", pr_url=PR, decided_from=_first(test_census_before=10,
                                                                 test_census_after=8))

    assert got.auto_merge is False


# ── the decision is about THE CURRENT HEAD (root cause 1 of the stop of 2026-12-12) ───────────

def test_a_protected_path_the_head_touches_holds(repo, tmp_path):
    _pull_request(repo)
    _git(["checkout", BRANCH], repo)
    (repo / ".beeverforge").mkdir(exist_ok=True)
    (repo / ".beeverforge" / "project.yaml").write_text("validate: {}\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "the gates, rewritten"], repo)
    _git(["push", "origin", BRANCH], repo)
    _git(["checkout", "main"], repo)
    runner, _ = _machine(repo, tmp_path)

    got = runner.review_pr("#9", pr_url=PR, decided_from=_first())

    assert got.protected_hits == [".beeverforge/project.yaml"] and got.auto_merge is False


def test_what_an_older_head_touched_does_not_hold_the_current_one(repo, tmp_path):
    """The first decision's protected path was the OLD head's: a pass took it out, and the head
    read now touches only the document."""
    _pull_request(repo)
    runner, _ = _machine(repo, tmp_path)

    got = runner.review_pr("#9", pr_url=PR, decided_from=_first(
        protected_hits=[".beeverforge/project.yaml"], touched_components=["gone"],
        added_suppressions=["noqa"]))

    assert got.protected_hits == [] and got.added_suppressions == []
    assert got.auto_merge is True


def test_a_suppression_the_head_adds_holds(repo, tmp_path):
    _pull_request(repo, text="# Rules\n\n```python\nx = 1  # noqa: E501\n```\n")
    runner, _ = _machine(repo, tmp_path)

    got = runner.review_pr("#9", pr_url=PR, decided_from=_first())

    assert got.added_suppressions and got.auto_merge is False


def test_a_change_of_code_is_verified_by_being_run_not_read(repo, tmp_path):
    _pull_request(repo, path="rules.py", text="RULES = ['R-1']\n")
    runner, _ = _machine(repo, tmp_path)

    got = runner.review_pr("#9", pr_url=PR, decided_from=_first())

    assert got.prose_only is False and got.auto_merge is False


def test_a_project_that_merges_by_hand_still_holds(repo, tmp_path):
    _pull_request(repo)
    runner, _ = _machine(repo, tmp_path, policy="human")

    assert runner.review_pr("#9", pr_url=PR, decided_from=_first()).auto_merge is False


def test_without_what_the_first_decision_read_nothing_is_decided(repo, tmp_path):
    _pull_request(repo)
    runner, _ = _machine(repo, tmp_path)

    assert runner.review_pr("#9", pr_url=PR).auto_merge is False


def test_the_decision_inputs_are_what_the_policy_reads_and_no_verdict():
    first = RunResult(ticket_id="#9", state=JobState.PR_OPEN, pr_url=PR,
                      review=ReviewResult(decision="approved", score=90, summary="old"),
                      validations=[ValidationResult(name="test", command="true", exit_code=0,
                                                    passed=True, output_tail="x" * 5000)],
                      protected_hits=["ci.yml"], preview_required=True)

    inputs = first.decision_inputs()

    assert "review" not in inputs and "auto_merge" not in inputs
    assert inputs["protected_hits"] == ["ci.yml"] and inputs["preview_required"] is True
    assert inputs["validations"][0]["passed"] is True
    assert "output_tail" not in inputs["validations"][0], "the gate's log is not the decision's"
    back = RunResult.model_validate({**inputs, "state": JobState.PR_OPEN})
    assert back.all_passed is True


# ── how the inputs reach the box ───────────────────────────────────────────────────────────────

def test_a_local_box_hands_the_inputs_to_the_runner(monkeypatch):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import ReviewPassInput

    asked = {}

    class _Runner:
        def review_pr(self, issue, pr_url="", decided_from=None):
            asked.update(issue=issue, pr_url=pr_url, decided_from=decided_from)
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)

    project = SimpleNamespace(name="acme")
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: project))
    monkeypatch.setattr(acts, "_ref_repo", lambda p, i: ("o/app", None))
    monkeypatch.setattr(acts, "installed_box_traits", lambda s: SimpleNamespace(remote=False))
    monkeypatch.setattr(acts, "_runner_view", lambda p, i: (p, "o/app"))
    monkeypatch.setattr(acts, "_resolved_image", lambda p, sandbox: "")
    monkeypatch.setattr(acts, "build_runner", lambda *a, **k: _Runner())

    acts._run_review_pass(ReviewPassInput(project="acme", issue="9", pr_url=PR,  # noqa: SLF001
                                          sandbox="worktree", decided_from=_first()))

    assert asked["decided_from"] == _first()


def test_a_remote_box_is_handed_the_inputs_in_its_environment(monkeypatch):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import ReviewPassInput

    launched = {}
    project = SimpleNamespace(name="acme", tracker=SimpleNamespace(options={}, kind="github"),
                              forge=None)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: project))
    monkeypatch.setattr(acts, "_ref_repo", lambda p, i: ("o/app", None))
    monkeypatch.setattr(acts, "installed_box_traits", lambda s: SimpleNamespace(remote=True))
    monkeypatch.setattr(acts, "_remote_launch", lambda *a, **k: launched.update(k) or RunResult(
        ticket_id="9", state=JobState.PR_OPEN))
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *a, **k: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *a, **k: "events")

    acts._run_review_pass(ReviewPassInput(project="acme", issue="9", pr_url=PR,  # noqa: SLF001
                                          sandbox="aca", decided_from=_first()))

    assert json.loads(launched["extra_env"]["BEEVERFORGE_DECIDED_FROM"]) == _first()


def test_the_box_reads_the_inputs_it_was_handed():
    from beeverforge.runtime import boxed_job

    assert boxed_job._decided_from(json.dumps(_first())) == _first()  # noqa: SLF001
    assert boxed_job._decided_from("") is None  # noqa: SLF001
    assert boxed_job._decided_from("not json") is None  # noqa: SLF001


# ── 3. said on the card ────────────────────────────────────────────────────────────────────────

def _said_on_the_card(monkeypatch, **inp) -> list[tuple[str, str]]:
    import asyncio

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import ReReviewSaidInput

    comments: list[tuple[str, str]] = []
    project = SimpleNamespace(name="acme", language="en")
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: project))
    monkeypatch.setattr(acts, "_tracker_for", lambda p: None)
    monkeypatch.setattr(acts, "_queued", lambda p, t: SimpleNamespace(
        comment=lambda ref, body: comments.append((ref, body))))
    told = asyncio.run(acts.say_the_re_review(ReReviewSaidInput(project="acme", issue="9",
                                                                pr_url=PR, **inp)))
    assert told is True
    return comments


def test_a_new_verdict_is_said_on_the_card_with_whether_it_merges(monkeypatch):
    verdict = ReviewResult(decision="approved", score=90, summary="read against the card")

    [(card, merges)] = _said_on_the_card(monkeypatch, review=verdict, merges=True)
    [(_, holds)] = _said_on_the_card(monkeypatch, review=verdict, merges=False)

    assert card == "9" and PR in merges and "merge" in merges.lower()
    assert merges != holds and PR in holds


def test_the_reason_nothing_was_read_again_is_said_on_the_card(monkeypatch):
    why = "the pull request's diff could not be read — nothing was re-reviewed"

    [(card, said)] = _said_on_the_card(monkeypatch, review=None, merges=False, reason=why)

    assert card == "9" and why in said and PR in said


def test_a_card_that_cannot_be_told_never_fails_the_watch(monkeypatch, caplog):
    import asyncio

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import ReReviewSaidInput

    project = SimpleNamespace(name="acme", language="en")
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: project))
    monkeypatch.setattr(acts, "_tracker_for", lambda p: None)

    def _down(*_a, **_k):
        raise OSError("the tracker is down")

    monkeypatch.setattr(acts, "_queued", lambda p, t: SimpleNamespace(comment=_down))

    told = asyncio.run(acts.say_the_re_review(ReReviewSaidInput(
        project="acme", issue="9", pr_url=PR, review=None, merges=False, reason="why")))

    assert told is False
    assert any("BEEVERFORGE_TICKET_COMMENT_LOST" in r.getMessage() for r in caplog.records)


def test_an_unread_diff_holds_even_where_every_criterion_is_declared_a_reading(repo, tmp_path,
                                                                             monkeypatch):
    """A criterion declared a reading is one whatever the paths, so an unread diff is the only
    hold left here — and it holds."""
    from beeverforge.orchestrator.machine import DiffPathsUnread

    _pull_request(repo)
    # declared READINGS (a `manual` declaration is a person's verification since proof at the
    # source, which holds the merge for that person whatever the paths)
    card = _card().model_copy(update={"acceptance_criteria": [
        AcceptanceCriterion(text=c, verified_by="reading") for c in CRITERIA]})
    runner, _ = _machine(repo, tmp_path)
    runner.tracker = FakeTracker(card)
    assert runner.review_pr("#9", pr_url=PR, decided_from=_first()).auto_merge is True

    def _unread(*_a, **_k):
        raise DiffPathsUnread(128, "fatal: bad revision")

    monkeypatch.setattr(runner, "_pr_diff_paths", _unread)
    assert runner.review_pr("#9", pr_url=PR, decided_from=_first()).auto_merge is False


def test_the_box_hands_what_it_was_handed_to_its_runner(monkeypatch):
    from beeverforge.runtime import boxed_job

    asked = {}

    class _Runner:
        def review_pr(self, issue, pr_url="", decided_from=None):
            asked.update(issue=issue, pr_url=pr_url, decided_from=decided_from)
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)

    monkeypatch.setenv("BEEVERFORGE_PR", PR)
    monkeypatch.setenv("BEEVERFORGE_DECIDED_FROM", json.dumps(_first()))
    monkeypatch.setattr(boxed_job, "_register", lambda cfg, workdir, token: SimpleNamespace())
    monkeypatch.setattr(boxed_job, "_of_the_change", lambda cfg: {})
    monkeypatch.setattr("beeverforge.factory.build_runner", lambda *a, **k: _Runner())
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *a, **k: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *a, **k: "events")

    boxed_job.run_review_pass(SimpleNamespace(issue="9"), workdir=Path("."), token=None)

    assert asked["decided_from"] == _first() and asked["pr_url"] == PR
