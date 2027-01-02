"""The review of a change the factory corrected is as whole as the first one, and says by name what
it leaves to a person (`JobRunner.review_pr(first=…)`, `orchestrator/read_again.py`).

WHY. The reading made after a pass looked at the diff alone: it took the gates and the test count of
the commit before it, did not ask whether the tests the criteria name are collected, and its
comment said so. That was enough for a verdict a person reads beside the change. It is not enough for
a reading that merges: a first build of that let a card a person held go in after any pass.

PINNED HERE, on the real `JobRunner`, the real worktree box and real git:

  * every input of the merge decision is measured by this reading, on the commit it names: the
    table `WHERE` below is compared with what the decision reads, field by field;
  * the same change read by the first walk and by this reading gets the same answer;
  * what the corrections took from the tests and the checks keeps the merge a person's, though the
    change against the base shows none of it;
  * nothing is run for a change that is a person's already;
  * a review that judged nothing, a difference and a list of protected files that could not be read
    are read once more before anybody is called.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCheck,
    AcceptanceCriterion,
    JobState,
    Manifest,
    ReviewResult,
    RunResult,
    Ticket,
    ValidationResult,
)
from beeverforge.contracts.run import A_PASS_AT_THE_MERGE, NamedTest
from beeverforge.orchestrator.merge_policy import plan_of
from beeverforge.policy import presets, protected
from beeverforge.review import left as what_is_left
from beeverforge.review.plan import GATE_NOT_RUN
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import ReReviewSaidInput, ReviewPassInput
from beeverforge.techlead.voice import NARRATION
from tests import test_a_conflict_gets_a_builder_pass_before_anybody_is_called as at_the_merge
from tests import test_the_walk_names_the_commit_its_review_read as walk
from tests import the_git_bed
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    _a_git_that_knows_nobody,
    git_bed,
    world,
)
from tests.test_walking_skeleton import FakeForge, FakeTracker, _runner

PR = "https://forge/pr/9"
BRANCH = "beeverforge/9"
CRITERION = "a rate is rounded"
TEST = "def test_rate():\n    assert 2 == 2\n\n\ndef test_zero():\n    assert 0 == 0\n"
INVENTORY = "grep -rhoE 'def test_[a-z_]+' tests"


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=t", "-c",
         "user.email=t@example.invalid", *args], cwd=cwd, check=True, capture_output=True,
        text=True).stdout.strip()


class Reviewer:
    """Approves by the gate that ran, unless told otherwise, and keeps what it was handed."""

    def __init__(self, *says: ReviewResult, writes: bool = False) -> None:
        self.says, self.handed, self.writes = list(says), [], writes

    def review(self, *, sandbox, workspace, review_input):
        self.handed.append(review_input)
        if self.writes:
            (workspace.path / "by_the_reviewer.py").write_text("X = 1\n")
        return self.says.pop(0) if self.says else ReviewResult(
            decision="approved", score=90, summary="read", acceptance=[AcceptanceCheck(
                criterion=f"1. {CRITERION}", status="passed", evidence="gate:test")])


class Bed:
    """A change on an open pull request, as first read, and what was written to it since."""

    def __init__(self, tmp_path: Path, git_bed) -> None:  # noqa: F811 — a fixture's name
        self.tmp = tmp_path
        self.repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "repo", {
            "rates.py": "R = 1\n", "tests/test_old.py": "def test_old():\n    assert 1\n"})
        origin = tmp_path / "origin.git"
        _git("clone", "-q", "--bare", str(self.repo), str(origin), cwd=tmp_path)
        _git("remote", "add", "origin", str(origin), cwd=self.repo)
        _git("checkout", "-q", "-b", BRANCH, cwd=self.repo)
        self.first = self.write({"rates.py": "R = 2\n", "tests/test_rates.py": TEST})
        self.tracker = FakeTracker(Ticket(
            id="#9", title="Round the rate", objective="round it", repo="o/app",
            acceptance_criteria=[AcceptanceCriterion(text=CRITERION)]))

    def write(self, files: dict[str, str | None]) -> str:
        for name, text in files.items():
            target = self.repo / name
            if text is None:
                target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        _git("add", "-A", cwd=self.repo)
        _git("commit", "-qm", "x", cwd=self.repo)
        return _git("rev-parse", "HEAD", cwd=self.repo)

    def read(self, reviewer=None, *, first: str | None = None, decided=None, card=None,
             **manifest) -> RunResult:
        _git("push", "-q", "-f", "origin", BRANCH, cwd=self.repo)
        _git("checkout", "-q", "main", cwd=self.repo)
        if card is not None:
            self.tracker = FakeTracker(card)
        self.reviewer = reviewer or Reviewer()
        self.box = Recording(root=self.tmp / "wt")
        self.runner = _runner(self.repo, self.tracker, Manifest(**{
            "merge_policy": "auto", "validate": {"test": "true"},
            **manifest}), self.tmp, reviewer=self.reviewer, forge=FakeForge(), sandbox=self.box)
        try:
            return self.runner.review_pr("#9", pr_url=PR, decided_from=decided or self.decided(),
                                         first=self.first if first is None else first)
        finally:
            _git("checkout", "-q", BRANCH, cwd=self.repo)

    def decided(self, **more) -> dict:
        """What the first decision read: gates that passed, on the commit before."""
        return RunResult(ticket_id="#9", state=JobState.PR_OPEN, pr_url=PR, validations=[
            ValidationResult(name="test", command="true", exit_code=0, passed=True)],
            **more).decision_inputs()


class Recording(WorktreeSandbox):
    """The real worktree box, every command of it kept, and whether one is refused."""

    refuses: dict[str, int] = {}

    def __init__(self, *, root: Path) -> None:
        super().__init__(root=root)
        self.ran: list[str] = []

    def run(self, *, workspace, command, timeout, **kw):
        self.ran.append(command)
        for part, times in self.refuses.items():
            if part in command and sum(part in c for c in self.ran) <= times:
                return 128, "fatal: the disk did not answer"
        return super().run(workspace=workspace, command=command, timeout=timeout, **kw)


@pytest.fixture
def bed(tmp_path, monkeypatch, git_bed):  # noqa: F811
    monkeypatch.setattr(Recording, "refuses", {})
    (tmp_path / "bed").mkdir()
    return Bed(tmp_path / "bed", git_bed)


def _left(result: RunResult) -> list[str]:
    return [x.why for x in result.left_to_a_person]


# ── it decides, on the commit it read ───────────────────────────────────────────────────────────

def test_an_approved_correction_is_merged_at_the_commit_that_was_read(bed):
    head = bed.write({"rates.py": "R = 3\n"})
    got = bed.read(test_inventory=INVENTORY)
    assert got.auto_merge is True and got.left_to_a_person == [], got.left_to_a_person
    assert got.read_commit == head
    # …and it is as whole as the first: the gates ran on it, and the reviewer was handed them
    assert "test" in [v.name for v in got.validations]
    assert bed.reviewer.handed[0].validations == got.validations
    assert (got.test_census_before, got.test_census_after) == (1, 3)
    # the factory goes on working on it: nobody is called on the board
    assert [(b.state, b.needs_person) for b in got.handed_back or []][-1:] in (
        [], [(JobState.PR_OPEN, False)])


def test_the_reading_of_a_correction_names_the_head_it_read_for_the_tech_leads_merge(
        bed, monkeypatch):
    """N (0b19ad2): the plain re-review passed `read_at`, this one did not, so the Tech Lead's
    `merge` found `read_at` empty against the head, took the change for unread, and a second
    review and a second wake (7-15 min) followed a reading that had just been made."""
    from beeverforge.orchestrator.machine import JobRunner

    monkeypatch.setattr(JobRunner, "_its_lead_is_a_session", lambda self: True)
    head = bed.write({"rates.py": "R = 3\n"})

    got = bed.read(test_inventory=INVENTORY)

    assert got.read_at == head != "", got.read_at


def test_a_reading_nobody_told_that_the_change_was_corrected_decides_as_it_did(bed):
    """The re-review a person asks for: no gates, nothing counted, nothing left by name. The
    declared list is read, for the tests named for the criteria."""
    bed.write({"rates.py": "R = 3\n"})
    got = bed.read(first="", test_inventory=INVENTORY)
    assert got.left_to_a_person is None and got.validations == []
    assert got.test_census_before is None and got.test_census_after is None
    assert any(INVENTORY in c for c in bed.box.ran) and "true" not in bed.box.ran


def test_the_gates_are_run_on_this_commit_and_not_taken_from_the_one_before(bed):
    """The first decision's passed. These are red here."""
    bed.write({"rates.py": "R = 'broken'\n"})
    got = bed.read(validate={"test": "grep -q 'R = [0-9]' rates.py"})
    assert got.auto_merge is False and _left(got) == ["checks"]
    assert got.left_to_a_person[0].what == ["test"]


@pytest.mark.parametrize("collected", [True, False])
def test_a_named_test_the_project_does_not_collect_is_not_a_proof(bed, collected):
    """The name is all that is taken from the first decision; whether it is there, and collected, is
    read here, with the project's own inventory of this commit."""
    card = Ticket(id="#9", title="Round the rate", objective="round it", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text=CRITERION, verified_by="test")])
    bed.write({"rates.py": "R = 3\n"})
    decided = bed.decided(named_tests=[NamedTest(criterion=1, test="tests/test_rates.py",
                                                 found=True, collected=True)])
    lists = "tests/test_rates.py::test_rate" if collected else "tests/test_old.py::test_old"
    got = bed.read(decided=decided, card=card, test_inventory=f"echo {lists}",
                   validate={"test": "true # pytest"})
    assert [n.collected for n in got.named_tests] == [collected]
    assert got.auto_merge is collected
    assert _left(got) == ([] if collected else ["not-proven"])


WHERE = {
    "ticket_id": "the card",
    "validations": "run by this reading, on the commit it read",
    "validated_head": "the commit this reading ran its gates on",
    "touched_components": "this reading's paths",
    "undeclared_paths": "this reading's paths",
    "undeclared_count": "this reading's paths",
    "protected_hits": "this reading's paths",
    "floor_unreadable": "this installation, now",
    "diff_unreadable": "this reading's paths",
    "added_suppressions": "this reading's diff",
    "checks_loosened": "this reading's diff",
    "test_census_before": "counted by this reading, on the base",
    "test_census_after": "counted by this reading, on the commit it read",
    "knowledge_stance": "judged by this reading, where the project asks for it",
    "knowledge_unreadable": "judged by this reading, where the project asks for it",
    "preview_required": "the project, now",
    "named_tests": "the builder's names, looked for by this reading",
}


def test_every_input_of_the_decision_is_this_readings_own(bed):
    """A field the decision reads and this table does not know fails here: it was carried over from
    the commit before, or is read by nobody."""
    assert set(bed.decided()) == set(WHERE)
    bed.write({"rates.py": "R = 3\n"})
    stale = {"added_suppressions": ["noqa"], "checks_loosened": ["x"], "protected_hits": ["x"],
             "floor_unreadable": True, "diff_unreadable": True, "undeclared_paths": ["x"],
             "undeclared_count": 4, "touched_components": ["gone"], "test_census_before": 9,
             "test_census_after": 1, "knowledge_stance": "dark",
             "knowledge_unreadable": True, "validated_head": "0" * 40,
             "preview_required": True}
    decided = {**bed.decided(), **stale, "validations": [
        {"name": "test", "command": "true", "exit_code": 1, "passed": False}]}
    got = bed.read(decided=decided, test_inventory=INVENTORY)
    assert got.auto_merge is True, f"the commit before was read for this one: {_left(got)}"
    carried = {f: getattr(got, f) for f in stale if getattr(got, f) == stale[f]}
    assert carried == {}


def _walked(bed, change: dict, card: Ticket | None = None, **manifest) -> RunResult:
    """The first walk of a whole change: the builder writes it, the gates run, a review reads it."""
    from beeverforge.contracts import AgentRunResult

    whole = {"rates.py": "R = 2\n", "tests/test_rates.py": TEST, **change}

    class Agent:
        def execute(self, *, sandbox, workspace, context):
            for name, text in whole.items():
                target = workspace.path / name
                if text is None:
                    target.unlink()
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(text)
            return AgentRunResult(ok=True, summary="done", cost_usd=0.0)

        def repair(self, *, sandbox, workspace, context, failure_log):
            return AgentRunResult(ok=True, summary="kept", cost_usd=0.0)

    _git("checkout", "-q", "main", cwd=bed.repo)
    tracker = FakeTracker((card or Ticket(
        id="#9", title="Round the rate", objective="round it", repo="o/app",
        acceptance_criteria=[AcceptanceCriterion(text=CRITERION)])).model_copy(
            update={"id": "#10"}))
    forge = FakeForge()
    forge.complete_named = lambda **kw: None
    forge.merge_gates = lambda base: [{"name": "build", "blocking": True, "kind": "code"}]
    walking = _runner(bed.repo, tracker, Manifest(**{
        "merge_policy": "auto", "validate": {"test": "true"},
        **manifest}), bed.tmp / "walk", agent=Agent(), reviewer=Reviewer(), forge=forge)
    walking.a_watch_follows = True
    walked = walking.run("#10")
    _git("checkout", "-q", BRANCH, cwd=bed.repo)
    return walked


@pytest.mark.parametrize(("change", "more", "merges"), [
    ({"rates.py": "R = 3\n"}, {}, True),
    ({"rates.py": "R = 3\n"}, {"test_inventory": INVENTORY}, True),
    ({"rates.py": "R = 3\n"}, {"review_mode": "blocking"}, True),
    ({"rates.py": "R = 3  # noqa\n"}, {}, False),
    ({".beeverforge/notes.md": "x\n"}, {}, False),
    ({"pyproject.toml": "[tool.ruff.lint]\nignore = [\"E501\"]\n"}, {}, False),
    ({"rates.py": "R = 3\n"}, {"components": {
        "money": {"path": "rates.py", "risk": "high", "stack": "x"}}}, False),
    ({"other.py": "X = 1\n"}, {"components": {
        "app": {"path": "rates.py", "risk": "low", "stack": "x"},
        "t": {"path": "tests/", "risk": "low", "stack": "x"}}}, False),
    ({"rates.py": "R = 3\n"}, {"merge_policy": "human"}, False),
], ids=["plain", "counted", "blocking", "a suppression", "a protected path", "a rule loosened",
        "high risk", "a part nobody described", "a person merges"])
def test_the_first_walk_and_this_reading_answer_the_same_of_the_same_change(
        bed, change, more, merges):
    """The first walk decides with `should_auto_merge`; here the same change is put in front of both,
    written whole by the first or in part by a correction."""
    walked = _walked(bed, change, **more)
    bed.write(change)
    got = bed.read(**more)
    assert walked.state is JobState.PR_OPEN, walked.note
    assert (walked.auto_merge, got.auto_merge) == (merges, merges), (walked.note, _left(got))


@pytest.mark.parametrize("touched", [False, True])
def test_a_gate_the_card_names_is_looked_for_among_the_projects_own_in_both(bed, touched):
    """The project's `e2e` belongs to a component. A change that leaves it alone does not run it,
    and the visual check that did run is not what the card named."""
    parts = {"web": {"path": "web/**", "risk": "low", "stack": "x",
                     "validate": {"e2e": "true # npx playwright test"}},
             "app": {"path": "*.py", "risk": "low", "stack": "x"},
             "t": {"path": "tests/**", "risk": "low", "stack": "x"}}
    more = {"components": parts,
            "validate": {"test": "true", "visual": "true # npx chromatic"}}
    card = Ticket(id="#9", title="Round the rate", objective="round it", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text=CRITERION,
                                                           verified_by="gate:e2e")])
    change = {"rates.py": "R = 3\n", **({"web/a.js": "1\n"} if touched else {})}
    walked = _walked(bed, change, card, **more)
    bed.write(change)
    got = bed.read(card=card, **more)
    for result in (walked, got):
        assert result.state is JobState.PR_OPEN, result.note
        assert "visual" in [v.name for v in result.validations]
        assert ("e2e" in [v.name for v in result.validations]) is touched
        plan = plan_of(result)
        assert (plan.proven, plan.not_proven) == (
            (((0, "gate:e2e"),), ()) if touched else ((), ((0, GATE_NOT_RUN),)))
        assert [c.executed_by for c in result.review.acceptance] == ["e2e" if touched else None]


# ── what a correction did itself ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("change", "why", "what"), [
    ({"tests/test_rates.py": TEST.replace("2 == 2", "2")}, "pass-tests", "tests/test_rates.py"),
    ({"tests/test_rates.py": None}, "pass-tests", "tests/test_rates.py"),
    ({"pyproject.toml": "[tool.ruff.lint]\nignore = [\"E501\"]\n"}, "pass-checks",
     "pyproject.toml"),
    ({".beeverforge/notes.md": "x\n"}, "pass-protected", ".beeverforge/notes.md"),
    ({"rates.py": "R = 3  # pragma: no cover\n"}, "pass-suppression", "pragma: no cover"),
    ({"tests/test_rates.py": "pytestmark = pytest.mark.skip(reason='red')\n" + TEST},
     "pass-switched-off", "tests/test_rates.py::py-pytestmark"),
], ids=["a line of a test", "a whole test", "a rule", "a protected file",
        "a suppression a review may vet on a first change", "a test switched off"])
def test_a_correction_does_not_buy_its_own_approval(bed, change, why, what):
    """The review approves every one of them, and the change against the base shows none of the first
    two: that test came with the change."""
    bed.write(change)
    got = bed.read()
    assert got.auto_merge is False
    assert _left(got) == [why] and what in got.left_to_a_person[0].what[0]
    assert got.review.decision == "approved", "the person is given no verdict to read"


def test_what_is_named_is_cut_counted_and_carries_no_credential(bed):
    """It is said on the card, and it travels in the job's history."""
    token = "ghp_" + "a1B2" * 9
    bed.write({"Makefile": "check:\n\ttrue\n", **{
        f"tests/test_{n}.py": TEST for n in range(20)}})
    bed.first = _git("rev-parse", "HEAD", cwd=bed.repo)
    bed.write({"Makefile": f"check:\n\tcurl -H {token} x || true\n", **{
        f"tests/test_{n}.py": None for n in range(20)}})
    tests, checks = bed.read().left_to_a_person
    assert (tests.why, tests.n, len(tests.what)) == ("pass-tests", 20, 12)
    assert checks.why == "pass-checks" and token not in checks.what[0]
    assert "16" in what_is_left.said([tests], "en")


def test_nothing_is_run_for_a_change_that_is_a_persons_already(bed):
    bed.write({"tests/test_rates.py": None})
    got = bed.read(validate={"test": "true # the project's suite"}, setup=["true # the setup"])
    assert _left(got) == ["pass-tests"] and got.validations == []
    assert not any("the project's suite" in c or "the setup" in c for c in bed.box.ran)


def test_a_correction_that_takes_a_test_out_of_the_suite_is_found_by_counting_it(bed):
    """No line of a test was touched: what the project collects changed."""
    bed.write({"which.txt": "test_old.py\n"})
    got = bed.read(test_inventory="test -f which.txt && grep -hoE 'def test_[a-z_]+' "
                                  "tests/$(cat which.txt) || " + INVENTORY)
    assert got.auto_merge is False and _left(got) == ["pass-tests-gone"]
    assert got.left_to_a_person[0].what == ["def test_rate", "def test_zero"]


def test_tests_that_cannot_be_counted_are_not_tests_that_are_there(bed):
    bed.write({"rates.py": "R = 3\n"})
    got = bed.read(test_inventory="grep -q 'R = 3' rates.py && " + INVENTORY)
    assert got.auto_merge is False and _left(got) == ["tests-uncounted"]


def test_the_checkout_stands_on_the_commit_under_review_again_before_it_is_read(bed):
    head = bed.write({"rates.py": "R = 3\n"})
    seen = []

    class Looks(Reviewer):
        def review(self, *, sandbox, workspace, review_input):
            seen.append(_git("rev-parse", "HEAD", cwd=workspace.path))
            return super().review(sandbox=sandbox, workspace=workspace, review_input=review_input)

    got = bed.read(Looks(), test_inventory=INVENTORY)
    assert seen == [head] == [got.read_commit]


def test_a_checkout_that_could_not_be_stood_there_again_is_read_by_nobody(bed, monkeypatch):
    head = bed.write({"rates.py": "R = 3\n"})
    monkeypatch.setattr(Recording, "refuses", {f"--detach {head}": 1})
    got = bed.read(test_inventory=INVENTORY)
    assert got.review is None and got.auto_merge is False and bed.reviewer.handed == []
    assert "nothing was re-reviewed" in got.note


def test_a_commit_the_reading_cannot_name_is_a_persons(bed, monkeypatch):
    """Git answered for the measuring and not for the review: they are not known to be one."""
    bed.write({"rates.py": "R = 3\n"})
    real = Recording.run

    def once_it_is_reviewed(self, *, workspace, command, timeout, **kw):
        if command == "git rev-parse HEAD" and self.ran.count(command) >= 2:
            self.ran.append(command)
            return 128, "fatal"
        return real(self, workspace=workspace, command=command, timeout=timeout, **kw)
    monkeypatch.setattr(Recording, "run", once_it_is_reviewed)
    got = bed.read()
    assert got.auto_merge is False and _left(got) == ["commit"] and got.read_commit == ""


@pytest.mark.parametrize(("first", "why"), [("f" * 40, "pass-unread")], ids=["a rewritten branch"])
def test_a_correction_that_cannot_be_compared_is_a_persons(bed, first, why):
    bed.write({"rates.py": "R = 3\n"})
    assert _left(bed.read(first=first)) == [why]


# ── what only a person settles ──────────────────────────────────────────────────────────────────

def test_a_rejection_is_no_approval_though_the_projects_reviews_only_advise(bed):
    """On a first change it informs whoever reads the pull request; here nobody would."""
    bed.write({"rates.py": "R = 3\n"})
    got = bed.read(Reviewer(ReviewResult(
        decision="rejected", score=30, summary="no", acceptance=[AcceptanceCheck(
            criterion=f"1. {CRITERION}", status="passed", evidence="gate:test")])))
    assert got.auto_merge is False and _left(got) == ["not-approved"]


def test_a_criterion_not_met_is_named_by_its_number_or_by_the_review(bed):
    bed.write({"rates.py": "R = 3\n"})
    got = bed.read(Reviewer(ReviewResult(
        decision="rejected", score=30, summary="no", acceptance=[AcceptanceCheck(
            criterion=f"1. {CRITERION}", status="failed", evidence="rates.py:1")])))
    assert got.auto_merge is False and _left(got) == ["not-met"]


def test_a_criterion_a_person_verifies_by_hand_is_theirs_whatever_the_review_says(bed):
    """The review approves and calls it passed; the card gave it to a person before it started."""
    card = Ticket(id="#9", title="Round the rate", objective="round it", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text=CRITERION,
                                                           verified_by="manual-verify")])
    bed.write({"rates.py": "R = 3\n"})
    got = bed.read(card=card)
    assert got.auto_merge is False and _left(got) == ["by-hand"]
    assert got.left_to_a_person[0].what == ["1"] and got.review.decision == "approved"


@pytest.mark.parametrize(("gate", "stance", "left"), [
    ("enforce", "dark", ["knowledge"]), ("enforce", "amber", ["knowledge"]),
    ("enforce", "green", []), ("advise", "dark", [])])
def test_what_the_projects_description_covers_is_judged_again_where_it_gates(
        bed, monkeypatch, gate, stance, left):
    from beeverforge.orchestrator import machine

    judged = []

    def judges(self, ticket, ws, base, result):
        judged.append(_git("rev-parse", "HEAD", cwd=ws.path))
        result.knowledge_stance = stance
    monkeypatch.setattr(machine.JobRunner, "_knowledge_gate", judges)
    head = bed.write({"rates.py": "R = 3\n"})
    got = bed.read(okf_gate=gate)
    assert judged == ([head] if gate == "enforce" else [])
    assert _left(got) == left and got.auto_merge is not bool(left)


def test_a_class_whose_rules_cannot_be_read_is_a_persons(bed):
    bed.write({"rates.py": "R = 3\n"})
    got = bed.read(profile="a-class-nobody-wrote")
    assert got.auto_merge is False and _left(got) == ["class-unresolved"]
    assert got.left_to_a_person[0].what == ["a-class-nobody-wrote"]


def test_a_look_somebody_owes_is_theirs(bed, monkeypatch):
    bed.write({"rates.py": "R = 3\n"})
    from beeverforge.orchestrator import machine

    real = machine.JobRunner.review_pr

    def with_a_preview(self, *a, **kw):
        self.project = SimpleNamespace(name="p", preview=SimpleNamespace(required=True),
                                       forge=None, tracker=None, language=None)
        monkeypatch.setattr(type(self), "_lend_the_product", lambda *a, **k: None)
        return real(self, *a, **kw)
    monkeypatch.setattr(machine.JobRunner, "review_pr", with_a_preview)
    got = bed.read()
    assert got.auto_merge is False and _left(got) == ["look"]


def test_a_change_grown_past_what_the_project_allows_is_a_persons(bed):
    bed.write({"rates.py": "".join(f"R{n} = {n}\n" for n in range(60))})
    assert _left(bed.read(max_diff_lines=40)) == ["scope"]


def test_a_project_that_cannot_be_set_up_with_the_change_is_a_persons(bed):
    bed.write({"rates.py": "R = 3\n", "added.py": "A = 1\n"})
    got = bed.read(setup=["test ! -e added.py"])
    assert got.auto_merge is False and _left(got) == ["no-setup"]
    assert got.left_to_a_person[0].what == ["test ! -e added.py"]


def test_a_setup_that_fails_on_the_main_line_alone_is_mains_and_is_told_once(bed, monkeypatch):
    from beeverforge.orchestrator import read_again
    from beeverforge.runtime import broken_setup

    monkeypatch.setattr(read_again, "_project_of", lambda runner: "acme")
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(bed.tmp / "state"))

    bed.write({"rates.py": "R = 3\n"})
    got = bed.read(setup=["echo the feed is down; exit 7"])
    assert "no-setup" not in _left(got)
    broken = broken_setup.current("acme")
    assert broken["command"] == "echo the feed is down; exit 7" and "the feed is down" in broken["tail"]
    first = broken["at"]
    bed.read(setup=["echo the feed is down; exit 7"])
    assert broken_setup.current("acme")["at"] == first, "told once, not for every card"


def test_a_document_of_the_card_the_reading_is_not_given_is_a_persons(bed):
    from beeverforge.contracts.run import DeliveredDocument

    bed.write({"rates.py": "R = 3\n"})
    decided = bed.decided(delivers="both", documents=[DeliveredDocument(path="d.md", text="x")])
    assert decided["delivers"] == "both" and "delivers" not in bed.decided(delivers="code")
    assert _left(bed.read(decided=decided)) == ["documents"]


def test_a_project_whose_merges_are_a_persons_is_told_that_and_nothing_is_run(bed):
    bed.write({"rates.py": "R = 3\n"})
    got = bed.read(merge_policy="human", validate={"test": "true # the project's suite"})
    assert _left(got) == ["policy"] and not any("the project's suite" in c for c in bed.box.ran)


def test_a_correction_whose_merge_stays_a_persons_is_handed_the_checks_that_ran_on_its_commit(bed):
    """BOSS-73: the checks passed on the correction's commit, the merge is a person's, so this
    reading runs none: the reviewer is handed the ones that ran, and none is run a second time."""
    head = bed.write({"rates.py": "R = 3\n"})
    ran = RunResult(ticket_id="#9", state=JobState.PR_OPEN, pr_url=PR, validated_head=head,
                    validations=[ValidationResult(name="test", command="true", exit_code=0,
                                                  passed=True)]).decision_inputs()
    got = bed.read(decided=ran, merge_policy="human", validate={"test": "true # the suite"})
    assert _left(got) == ["policy"] and not any("the suite" in c for c in bed.box.ran)
    assert [v.name for v in bed.reviewer.handed[0].validations] == ["test"]
    assert got.review.read_without_gates is False


def test_checks_that_ran_on_another_commit_are_not_handed_to_the_reading_of_this_one(bed):
    bed.write({"rates.py": "R = 3\n"})
    ran = RunResult(ticket_id="#9", state=JobState.PR_OPEN, pr_url=PR, validated_head=bed.first,
                    validations=[ValidationResult(name="test", command="true", exit_code=0,
                                                  passed=True)]).decision_inputs()
    bed.read(decided=ran, merge_policy="human")
    assert bed.reviewer.handed[0].validations == []


# ── a pass at the merge, from the walk to the new review ────────────────────────────────────────

def test_a_conflict_mended_on_the_walk_is_approved_by_a_new_review_of_that_commit(
        tmp_path, world):  # noqa: F811
    reviewer = walk.Reviewer()
    runner, box, forge, tracker, origin = walk._job(
        tmp_path, world, base_files={"shared.py": at_the_merge.THE_BASES}, reviewer=reviewer,
        builder=at_the_merge.Builder([at_the_merge.resolves]))
    walked = runner.run("#41")
    tip = at_the_merge._branch_tip(origin)
    assert walked.pushed_after_review == A_PASS_AT_THE_MERGE and walked.a_reading_decides is True
    assert walked.read_commit == reviewer.read_at[-1] != tip
    said = [c for c in tracker.comments if "new automatic review" in c]
    assert len(said) == 1 and "does not merge this card by itself" not in said[0]

    got = runner.review_pr("#41", pr_url=walked.pr_url, decided_from=walked.decision_inputs(),
                           first=walked.read_commit)
    assert got.left_to_a_person == [] and got.auto_merge is True and got.read_commit == tip


def test_a_repair_after_a_clean_rebase_is_measured_from_the_rebase(tmp_path, world):  # noqa: F811
    """The commit the review read is not in the branch any more; the same change on the new base is,
    and what the repair wrote is measured from there."""
    runner, box, forge, _, origin = walk._job(
        tmp_path, world, base_files=at_the_merge.POISONED, reviewer=walk.Reviewer(),
        builder=at_the_merge.Builder([at_the_merge.mends_the_gate]),
        validate=at_the_merge.NO_POISON)
    walked = runner.run("#41")
    tip = at_the_merge._branch_tip(origin)
    assert walked.a_reading_decides is True
    assert at_the_merge._git("rev-parse", f"{tip}^", cwd=origin) == walked.read_commit


@pytest.mark.parametrize(("reviewer", "more"), [
    (None, {"review_mode": "off"}), (walk.Reviewer, {"takes": False})],
    ids=["nobody to read it", "a base that requires no build"])
def test_a_pass_at_the_merge_is_a_persons_where_no_new_review_can_decide(
        tmp_path, world, reviewer, more):  # noqa: F811
    runner, _, _, tracker, _ = walk._job(
        tmp_path, world, base_files={"shared.py": at_the_merge.THE_BASES},
        reviewer=reviewer() if reviewer else None,
        builder=at_the_merge.Builder([at_the_merge.resolves]), **more)
    walked = runner.run("#41")
    assert walked.a_reading_decides is False
    assert any("The factory does not merge this card by itself" in c for c in tracker.comments)


# ── read once more before anybody is called ─────────────────────────────────────────────────────

BROKE = ReviewResult(decision="rejected", score=0, did_not_complete=True, cost_usd=0.25,
                     summary="the review did not complete")


def test_a_review_that_judged_nothing_is_asked_once_more_and_both_are_paid_for(bed):
    bed.write({"rates.py": "R = 3\n"})
    got = bed.read(Reviewer(BROKE))
    assert got.auto_merge is True and len(bed.reviewer.handed) == 2
    assert 0.25 in [m.cost_usd for m in got.agent_runs], "what the broken one cost is on nobody"


def test_twice_is_the_most(bed):
    bed.write({"rates.py": "R = 3\n"})
    got = bed.read(Reviewer(BROKE, BROKE))
    assert got.auto_merge is False and _left(got) == ["review-unread"]
    assert len(bed.reviewer.handed) == 2


def test_a_review_the_usage_limit_stopped_is_not_asked_again_at_once(bed):
    bed.write({"rates.py": "R = 3\n"})
    bed.read(Reviewer(ReviewResult(decision="rejected", score=0, pause_reason="rate_limit")))
    assert len(bed.reviewer.handed) == 1


def test_the_first_walk_asks_once_more_before_it_holds(tmp_path, world):  # noqa: F811
    class Breaks(walk.Reviewer):
        def review(self, **kw):
            got = super().review(**kw)
            return BROKE if len(self.read_at) == 1 else got

    reviewer = Breaks()
    runner, *_ = walk._job(tmp_path, world, reviewer=reviewer)
    result = runner.run("#41")
    assert result.state is JobState.PR_OPEN and len(reviewer.read_at) == 2, result.note


@pytest.mark.parametrize("part", ["git diff ", "git diff --name-only "])
@pytest.mark.parametrize(("times", "held"), [(1, False), (9, True)], ids=["once", "every time"])
def test_a_difference_that_could_not_be_read_is_read_once_more(bed, monkeypatch, part, times, held):
    bed.write({"rates.py": "R = 3\n"})
    monkeypatch.setattr(Recording, "refuses", {part: times})
    got = bed.read()
    assert got.auto_merge is not held


def test_a_list_of_changed_files_that_could_not_be_read_is_read_once_more(bed, monkeypatch):
    """`SandboxAdapter.diff_paths`, which the gates are picked by."""
    bed.write({"rates.py": "R = 3\n"})
    real, asked = Recording.diff_paths, []

    def once(self, *, workspace):
        asked.append(1)
        return None if len(asked) == 1 else real(self, workspace=workspace)
    monkeypatch.setattr(Recording, "diff_paths", once)
    assert bed.read().auto_merge is True and len(asked) == 2


def test_a_list_of_protected_files_that_could_not_be_read_is_read_once_more(monkeypatch, tmp_path):
    """The answer is kept for the life of the process: one bad moment held every change after it."""
    real = presets.ORG_FLOOR_FILE
    broken = tmp_path / "floor.yaml"
    broken.write_text("protected_paths: [")
    presets.clear_floor_caches()
    try:
        monkeypatch.setattr(presets, "ORG_FLOOR_FILE", broken)
        assert protected.floor_protected_paths() is None
        assert protected.floor_unreadable(Manifest()) is True
        monkeypatch.setattr(presets, "ORG_FLOOR_FILE", real)
        assert protected.floor_protected_paths() is None, "the bad answer is not the one kept"
        assert protected.violations([".beeverforge/project.yaml"], Manifest())
        assert protected.floor_unreadable(Manifest()) is False
    finally:
        monkeypatch.undo()
        presets.clear_floor_caches()


# ── how it reaches the box, and what a person reads ─────────────────────────────────────────────

def test_the_commit_first_read_reaches_a_local_box_and_a_remote_one(monkeypatch):
    from beeverforge.runtime import boxed_job

    asked, launched = {}, {}
    project = SimpleNamespace(name="p", tracker=SimpleNamespace(kind="github", options={}),
                              forge=None)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: project))
    monkeypatch.setattr(acts, "_ref_repo", lambda p, i: ("o/app", i))
    monkeypatch.setattr(acts, "_runner_view", lambda p, i: (p, ""))
    monkeypatch.setattr(acts, "_resolved_image", lambda p, sandbox: "")
    monkeypatch.setattr(acts, "build_runner", lambda *a, **k: SimpleNamespace(
        review_pr=lambda ref, **kw: asked.update(kw)))
    for remote in (False, True):
        monkeypatch.setattr(acts, "installed_box_traits",
                            lambda kind, remote=remote: SimpleNamespace(remote=remote))
        monkeypatch.setattr(acts, "_remote_launch", lambda p, s, b, **kw: launched.update(kw))
        acts._run_review_pass(ReviewPassInput(project="p", issue="9", pr_url=PR, sandbox="x",
                                              first="a" * 40, asked=["é mais nova primeiro"]))
    assert asked["first"] == "a" * 40 and asked["asked"] == ["é mais nova primeiro"]
    assert launched["extra_env"]["BEEVERFORGE_FIRST_READ"] == "a" * 40
    since = launched["extra_env"]["BEEVERFORGE_ASKED_SINCE"]
    assert launched["timeout"] > 1800, "the project's gates do not fit in a diff's half hour"

    launched.clear()
    monkeypatch.setattr("beeverforge.loader.load_manifest", lambda project, **kw: Manifest())
    acts._run_review_pass(ReviewPassInput(project="p", issue="9", pr_url=PR, sandbox="x"))
    assert "BEEVERFORGE_FIRST_READ" not in launched["extra_env"] and launched["timeout"] == 1800
    assert "BEEVERFORGE_ASKED_SINCE" not in launched["extra_env"]

    seen = {}
    monkeypatch.setattr(boxed_job, "_register", lambda *a: project)
    monkeypatch.setattr("beeverforge.factory.build_runner", lambda *a, **k: SimpleNamespace(
        review_pr=lambda ref, **kw: seen.update(kw)))
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *a, **k: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *a: None)
    monkeypatch.setenv("BEEVERFORGE_FIRST_READ", "b" * 40)
    monkeypatch.setenv("BEEVERFORGE_ASKED_SINCE", since)
    boxed_job.run_review_pass(SimpleNamespace(issue="9", change=0, another_pass=""),
                              workdir=Path("/nowhere"), token=None)
    assert seen["first"] == "b" * 40 and seen["asked"] == ["é mais nova primeiro"]


def _boxes(monkeypatch, *, remote: bool, asked: dict, launched: list) -> SimpleNamespace:
    project = SimpleNamespace(name="p", tracker=SimpleNamespace(kind="github", options={}),
                              forge=None)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: project))
    monkeypatch.setattr(acts, "_ref_repo", lambda p, i: ("o/app", i))
    monkeypatch.setattr(acts, "_runner_view", lambda p, i: (p, ""))
    monkeypatch.setattr(acts, "_resolved_image", lambda p, sandbox: "")
    monkeypatch.setattr(acts, "build_runner", lambda *a, **k: SimpleNamespace(
        review_pr=lambda ref, **kw: asked.update(kw)))
    monkeypatch.setattr(acts, "installed_box_traits",
                        lambda kind: SimpleNamespace(remote=remote))
    monkeypatch.setattr(acts, "_remote_launch", lambda p, s, b, **kw: launched.append(kw))
    return project


@pytest.mark.parametrize("declared, more_than_a_diffs", [
    ("no list", False), ("a list of its tests", True), ("its stack's preset ships one", True),
    ("two stacks each ship one", False), ("cannot be read", True)])
def test_a_re_review_that_runs_the_setup_is_given_the_time_of_a_setup(monkeypatch, declared,
                                                                      more_than_a_diffs):
    """A re-review of a project that has a list of its tests, its own or the one its stack's preset
    ships, prepares the checkout first, so its box is waited for as long as a box that runs the
    setup: the runner and the wait ask the same question. A declaration that cannot be read before
    the box starts takes the longer wait, which cuts nothing short."""
    from beeverforge.contracts.manifest import Component
    from beeverforge.policy import presets

    ships = {"heron": {"test_inventory": "ls spec"}, "wren": {"test_inventory": "ls checks"}}
    monkeypatch.setattr(presets, "load_preset", lambda stack: ships.get(stack, {}))
    stacks = {"its stack's preset ships one": ["heron", "plain"],
              "two stacks each ship one": ["heron", "wren"]}.get(declared, ["plain"])

    def declares(project, **kw):
        if declared == "cannot be read":
            raise FileNotFoundError("no checkout of it here")
        return Manifest(
            test_inventory="ls tests" if declared == "a list of its tests" else None,
            components={f"part{n}": Component(path=f"part{n}", stack=stack)
                        for n, stack in enumerate(stacks)})

    monkeypatch.setattr("beeverforge.loader.load_manifest", declares)
    launched: list = []
    _boxes(monkeypatch, remote=True, asked={}, launched=launched)

    acts._run_review_pass(ReviewPassInput(project="p", issue="9", pr_url=PR, sandbox="x"))

    [box] = launched
    assert (box["timeout"] > 1800) is more_than_a_diffs


def test_the_review_that_stands_reaches_a_local_box_and_a_remote_one(monkeypatch):
    """A merge decided again is decided on the review that stands, and no reviewer is called: the
    review and the commit it read are handed to the runner where it runs, here or in a box."""
    from beeverforge.runtime import boxed_job

    stands = ReviewResult(decision="approved", score=90, summary="lido às três")
    handed = ReviewPassInput(project="p", issue="9", pr_url=PR, sandbox="x", kept=stands,
                             kept_commit="c" * 40)
    asked, launched = {}, []
    _boxes(monkeypatch, remote=False, asked=asked, launched=launched)
    acts._run_review_pass(handed)
    assert (asked["kept"], asked["kept_commit"]) == (stands, "c" * 40) and launched == []

    project = _boxes(monkeypatch, remote=True, asked=asked, launched=launched)
    acts._run_review_pass(handed)
    [box] = launched
    carried = box["extra_env"]["BEEVERFORGE_KEPT_REVIEW"]
    assert box["timeout"] > 1800, "the project's setup does not fit in a diff's half hour"
    acts._run_review_pass(ReviewPassInput(project="p", issue="9", pr_url=PR, sandbox="x"))
    assert "BEEVERFORGE_KEPT_REVIEW" not in launched[-1]["extra_env"]

    seen = {}
    monkeypatch.setattr(boxed_job, "_register", lambda *a: project)
    monkeypatch.setattr("beeverforge.factory.build_runner", lambda *a, **k: SimpleNamespace(
        review_pr=lambda ref, **kw: seen.update(kw)))
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *a, **k: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *a: None)
    monkeypatch.setenv("BEEVERFORGE_KEPT_REVIEW", carried)
    boxed_job.run_review_pass(SimpleNamespace(issue="9", change=0, another_pass=""),
                              workdir=Path("/nowhere"), token=None)
    assert (seen["kept"], seen["kept_commit"]) == (stands, "c" * 40)

    seen.clear()
    monkeypatch.delenv("BEEVERFORGE_KEPT_REVIEW")
    boxed_job.run_review_pass(SimpleNamespace(issue="9", change=0, another_pass=""),
                              workdir=Path("/nowhere"), token=None)
    assert "kept" not in seen, "a review a person asks for is read by the reviewer"


def test_a_review_longer_than_a_box_is_handed_starts_no_box(monkeypatch):
    """A box handed no review would call the reviewer: none is started, and the answer says
    nothing of a decision, so the job believes nothing of it."""
    asked, launched = {}, []
    _boxes(monkeypatch, remote=True, asked=asked, launched=launched)
    long = ReviewResult(decision="approved", score=90, summary="x" * (acts.DECIDED_ENV_MAX + 1))

    got = acts._run_review_pass(ReviewPassInput(project="p", issue="9", pr_url=PR, sandbox="x",
                                                kept=long, kept_commit="c" * 40))

    assert launched == [] and asked == {}
    assert not got.auto_merge and not got.decided_with and got.review is None


LANGUAGES = pytest.mark.parametrize("language", ["en", "pt-BR"])


@LANGUAGES
def test_every_reason_has_its_words_in_both_languages_and_names_what_it_is_about(language):
    for key in what_is_left.KEYS:
        assert NARRATION[f"left.{key}"][language].strip()
        words = what_is_left.said([what_is_left.LeftToAPerson(why=key, what=["7"])], language)
        assert words.startswith(NARRATION[f"left.{key}"][language]) and "7" in words
    many = what_is_left.said([what_is_left.LeftToAPerson(
        why="pass-tests", what=[f"t{n}.py" for n in range(6)])], language)
    assert "`t3.py`" in many and "t4.py" not in many and "2" in many
    assert what_is_left.said([what_is_left.LeftToAPerson(why=k) for k in
                              ("risk", "look", "scope", "rules")], language).count(";") == 2


class _Card:
    def __init__(self) -> None:
        self.said: list[str] = []

    def comment(self, issue, text):
        self.said.append(text)


async def _on_the_card(monkeypatch, language, **more) -> str:
    card = _Card()
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(
        get=lambda n: SimpleNamespace(name="p", language=language)))
    monkeypatch.setattr(acts, "_queued", lambda p, t: card)
    monkeypatch.setattr(acts, "_tracker_for", lambda p: None)
    await acts.say_the_re_review(ReReviewSaidInput(
        project="p", issue="9", pr_url=PR, commit="c" * 40, after_a_pass="repair",
        review=ReviewResult(decision="approved", score=90, summary="read"), **more))
    [said] = card.said
    return said


@LANGUAGES
async def test_the_card_says_who_decides_and_why(monkeypatch, language):
    def words(key, **kw):
        return NARRATION[key][language].format(commit="c" * 10, **kw)
    old = [NARRATION[k][language] for k in ("job.re-reviewed.after-a-pass",
                                            "job.re-reviewed.merges", "job.re-reviewed.holds")]

    merges = await _on_the_card(monkeypatch, language, merges=True, left=[])
    assert words("job.corrected.merges") in merges

    left = [what_is_left.LeftToAPerson(why="by-hand", what=["2"])]
    yours = await _on_the_card(monkeypatch, language, left=left)
    assert words("job.corrected.yours", why=what_is_left.said(left, language)) in yours

    back = await _on_the_card(monkeypatch, language, left=left, sent_back=True)
    assert words("job.corrected.sent-back") in back
    # what a whole reading says is never that it did not look, nor the same thing twice
    assert not any(x in said for x in old for said in (merges, yours, back))
    assert json.dumps(merges) != json.dumps(yours)


@LANGUAGES
async def test_a_merge_decided_again_says_that_and_not_that_it_was_read_again(monkeypatch,
                                                                             language):
    said = await _on_the_card(monkeypatch, language, decided_again=True, merges=True)

    assert NARRATION["job.decided-again"][language].format(pr=PR) in said
    assert not any(NARRATION[key][language].split("{")[0] in said
                   for key in ("job.re-reviewed", "job.re-reviewed.after-a-pass",
                               "job.re-reviewed.merges", "job.corrected.merges"))


@LANGUAGES
async def test_a_reading_that_is_not_of_a_correction_says_what_it_always_did(monkeypatch, language):
    said = await _on_the_card(monkeypatch, language)
    assert NARRATION["job.re-reviewed.after-a-pass"][language] in said
    assert "job.corrected" not in said
