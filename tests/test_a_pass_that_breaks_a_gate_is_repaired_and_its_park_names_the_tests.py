"""A repair pass that breaks a gate gets one pass from what the gate printed, and a job that parks on
a red gate says which gate and which tests failed (#1222, #1250).

WHAT A DEPLOYMENT SAW, 2026-12-15. A review-repair pass changed tests and code, the `test` gate
failed forty minutes later, and the card parked on the words "review-repair 1 broke a gate". A
suppression-repair's park said "broke a gate (coverage?)", a guess written into the string. Neither
named the gate or a test, the job's events kept only the command and `exit_code: 1`, and no pass was
given the failing output, though a gate that fails after the first pass gets one. The only way to
learn which test had failed was to resume the job and pay for the whole gate again.

Git, the worktree and the gate are real here: the gate is this interpreter's own pytest over a test
the card's change wrote. Only the forge, the tracker and the two models are faked.
"""

from __future__ import annotations

import sys

import pytest
import test_walking_skeleton as spine

from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    Finding,
    JobState,
    Manifest,
    ReviewResult,
    RunResult,
    Ticket,
)
from beeverforge.observability import InMemoryEventSink
from beeverforge.product.model import WITHHELD_CREDENTIAL
from beeverforge.techlead.classify import CODE

# each compares a red gate with the base, in a checkout two workers would share (tests/conftest.py)
pytestmark = pytest.mark.usefixtures("a_temp_directory_of_its_own")

repo = spine.repo

#: The project's own gate, really run: no coverage, no cache, no plugin of this suite's
PYTEST = f"{sys.executable} -m pytest -q -p no:cacheprovider -p no:randomly tests"

#: Of two lengths: python trusts a compiled file by its source's size and second, and these are
#: written within one
RIGHT, WRONG = "VALUE = 42\n", "VALUE = 41  # rewritten\n"
TESTS = ("from feature import VALUE\n\n\n"
         "def test_the_value():\n    assert VALUE == 42\n")


def _token() -> str:
    """A synthetic token, built at run time so no credential-shaped literal sits in the tree."""
    return "ghp_" + "Z9" * 18


class _BreaksIt:
    """Writes a change whose gate passes, breaks it in the pass under test, and answers each gate
    repair with the next of `mends`: True puts it right, False leaves it broken."""

    def __init__(self, *, mends=(True,), first="VALUE = 42\n", tests=TESTS) -> None:
        self.mends, self.first, self.tests = list(mends), first, tests
        self.gate_briefs: list[str] = []

    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "conftest.py").write_text("")
        (workspace.path / "tests").mkdir(exist_ok=True)
        (workspace.path / "tests" / "test_feature.py").write_text(self.tests)
        (workspace.path / "feature.py").write_text(self.first)
        return AgentRunResult(ok=True, summary="wrote it", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log):
        if "validation gates FAILED" in failure_log:
            self.gate_briefs.append(failure_log)
            mended = self.mends.pop(0) if self.mends else False
            if mended:
                (workspace.path / "feature.py").write_text(RIGHT)
            return AgentRunResult(ok=True, summary="read the gate", cost_usd=0.02)
        (workspace.path / "feature.py").write_text(WRONG)
        return AgentRunResult(ok=True, summary="rewrote it", cost_usd=0.02)


class _RejectsOnce:
    def __init__(self) -> None:
        self.asked = 0

    def review(self, *, sandbox, workspace, review_input):
        self.asked += 1
        if self.asked == 1:
            return ReviewResult(decision="rejected", score=40, summary="no", findings=[
                Finding(severity="high", description="say why 42", file="feature.py")])
        return ReviewResult(decision="approved", score=90, summary="fixed")


def _suppressed(**agent):
    """The diff adds a suppression, so a suppression repair runs after green gates."""
    return _BreaksIt(first="VALUE = 42  # type: ignore\n", **agent), None, {}


def _reviewed(**agent):
    return _BreaksIt(**agent), _RejectsOnce(), {"review_mode": "blocking"}


PASSES = [("suppression-repair 1", _suppressed), ("review-repair 1", _reviewed)]
both = pytest.mark.parametrize(("broke", "job"), PASSES, ids=[p[0].split()[0] for p in PASSES])


def _ticket() -> Ticket:
    return Ticket(id="#9", title="feature", objective="add a feature", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text="VALUE exists")])


def _run(repo, tmp_path, made, *, gate: str = PYTEST, handed=None, **manifest):
    agent, reviewer, more = made
    tracker = spine.FakeTracker(_ticket(), assignees=["someone"])
    events = InMemoryEventSink()
    runner = spine._runner(
        repo, tracker, Manifest(validate={"test": gate, "security": "true"}, **more, **manifest),
        tmp_path, agent=agent, reviewer=reviewer, events=events)
    return runner.run("#9", **(handed or {})), runner, events, agent


def _red(events) -> list[dict]:
    return [e.data for e in events.events if e.kind == "validation" and e.data.get("exit_code")]


# ── one repair pass, from what the gate printed, inside the build's own bound ────────────────────

@both
def test_the_pass_that_broke_the_gate_is_mended_and_the_job_goes_on(repo, tmp_path, broke, job):
    result, runner, _, agent = _run(repo, tmp_path, job())

    assert result.state is JobState.PR_OPEN, result.note
    (brief,) = agent.gate_briefs
    assert "test_the_value" in brief and "assert 41 == 42" in brief, (
        "the pass was not given what the gate printed")
    assert result.repair_attempts == 1, "the pass is counted where the build's own are"
    assert "gate repair 1" in [p.kind for p in result.agent_passes]
    assert runner.forge.opened


@both
def test_one_pass_and_no_more_then_the_job_parks(repo, tmp_path, broke, job):
    result, runner, _, agent = _run(repo, tmp_path, job(mends=()), repair_max_attempts=5)

    assert len(agent.gate_briefs) == 1, "one pass, never a loop"
    assert result.state is JobState.ON_HOLD and runner.forge.opened is None
    assert "repair pass was made" in result.note, result.note


@both
def test_a_job_whose_repair_attempts_are_spent_gets_no_pass_and_says_so(repo, tmp_path, broke, job):
    made = job(mends=(True,))
    result, _, _, agent = _run(repo, tmp_path, made, repair_max_attempts=0)

    assert agent.gate_briefs == []
    assert result.state is JobState.ON_HOLD
    assert "No repair pass was made" in result.note, result.note


@both
def test_a_job_past_its_cost_ceiling_gets_no_pass(repo, tmp_path, broke, job):
    # the first pass costs 0.01 and the one that breaks the gate 0.02
    result, _, _, agent = _run(repo, tmp_path, job(), max_cost_usd=0.025)

    assert agent.gate_briefs == [] and result.state is JobState.ON_HOLD
    assert "No repair pass was made" in result.note and "cost ceiling" in result.note, result.note


# ── the park names the gate and the tests, and guesses nothing ───────────────────────────────────

@both
def test_the_note_and_the_card_name_the_gate_and_the_failing_test(repo, tmp_path, broke, job):
    result, runner, _, _ = _run(repo, tmp_path, job(mends=()))

    said = [c for c in runner.tracker.comments if "On hold" in c][-1]
    for surface in (result.note, said):
        assert "`test`" in surface.split("\n\n")[0], surface
        assert "tests/test_feature.py::test_the_value" in surface, surface
        assert "coverage?" not in surface, surface
    assert result.note.startswith(f"{broke} broke a gate"), result.note
    assert result.hold_cause == CODE, "what the project printed must not steer the verdict"


def test_past_the_first_few_tests_the_note_counts_the_rest(repo, tmp_path):
    many = ("import pytest\nfrom feature import VALUE\n\n\n"
            "@pytest.mark.parametrize('n', range(9))\n"
            "def test_the_value(n):\n    assert VALUE == 42\n")
    result, _, events, _ = _run(repo, tmp_path, _suppressed(mends=(), tests=many))

    assert "9 failing tests" in result.note and "and 6 more" in result.note, result.note
    assert result.note.count("tests/test_feature.py::test_the_value[") <= 3 + 5, result.note
    assert len(_red(events)[-1]["failing_tests"]) == 9


# ── the journal keeps what the gate said, bounded, with credentials withheld ─────────────────────

def test_the_event_of_a_red_gate_keeps_its_tests_and_a_bounded_tail(repo, tmp_path):
    from beeverforge.orchestrator.machine import GATE_EVENT_TAIL_CHARS

    loud = TESTS.replace("    assert", "    for n in range(60):\n"
                                       "        print(f'line-{n} ' + 'x' * 300)\n    assert")
    _, _, events, _ = _run(repo, tmp_path, _suppressed(mends=(), tests=loud))

    for red in _red(events):
        assert red["failing_tests"] == ["tests/test_feature.py::test_the_value"], red
        assert 0 < len(red["output_tail"]) <= GATE_EVENT_TAIL_CHARS
        assert "1 failed" in red["output_tail"], "the end is what says why"
    green = [e.data for e in events.events
             if e.kind == "validation" and e.data.get("exit_code") == 0]
    assert green and all("output_tail" not in g for g in green), "a gate that passed keeps no more"


@both
def test_a_secret_the_gate_printed_reaches_no_surface(repo, tmp_path, broke, job):
    leaks = TESTS.replace("VALUE == 42", "VALUE == 42, 'ghp_' + 'Z9' * 18")
    result, runner, events, _ = _run(repo, tmp_path, job(mends=(), tests=leaks))

    assert any(WITHHELD_CREDENTIAL in r["output_tail"] for r in _red(events)), "nothing leaked?"
    assert _token() not in result.note
    assert not [c for c in runner.tracker.comments if _token() in c]
    assert not [e for e in events.events if _token() in e.message or _token() in repr(e.data)]


def test_a_secret_under_a_name_nothing_reads_is_withheld_from_the_event(repo, tmp_path, monkeypatch):
    """The value of a variable the box hands its commands, which no shape gives away (#11)."""
    plain = "plain-words-nobody-would-guess"
    monkeypatch.setattr(spine.JobRunner, "_in_the_gates_reach", lambda self: (plain,))
    leaks = TESTS.replace("VALUE == 42", f"VALUE == 42, '{plain}'")
    _, _, events, _ = _run(repo, tmp_path, _suppressed(mends=(), tests=leaks))

    assert _red(events) and not [r for r in _red(events) if plain in repr(r)]


# ── the other parks a red gate makes ─────────────────────────────────────────────────────────────

def test_the_proof_repairs_park_names_its_gate_too(repo, tmp_path):
    from test_the_plan_is_verified_not_judged import _Answers, _card, _Writes

    ticket = _card(("A refund posts an entry", "test"))
    agent = _Writes({"refunds.py": "X = 1\n"},
                    repaired={"tests/test_refunds.py": "def test_posts():\n    assert False\n"})
    runner = spine._runner(
        repo, spine.FakeTracker(ticket),
        Manifest(validate={"test": f"test ! -d tests || {PYTEST}", "security": "true"}), tmp_path,
        agent=agent, reviewer=_Answers({1: "passed"}))
    result = runner.run(ticket.id, names_tests=False)

    assert result.state is JobState.ON_HOLD, result.note
    assert result.note.startswith("proof repair broke a gate: `test`"), result.note
    assert "tests/test_refunds.py::test_posts" in result.note


def test_an_adjust_pass_held_on_a_red_gate_names_the_test(repo, tmp_path):
    from test_a_pass_that_changed_nothing import _pr_branch

    class _Breaks(_BreaksIt):
        def repair(self, *, sandbox, workspace, context, failure_log):
            self.execute(sandbox=sandbox, workspace=workspace, context=context)
            return AgentRunResult(ok=True, summary="adjusted", cost_usd=0.02)

    _pr_branch(repo, "beeverforge/9")
    runner = spine._runner(repo, spine.FakeTracker(_ticket()),
                           Manifest(validate={"test": PYTEST, "security": "true"}), tmp_path,
                           agent=_Breaks(first=WRONG))
    result = runner.repair_ci("#9", "please change it", "https://forge/pr/1", human=True)

    assert result.state is JobState.ON_HOLD and "Nothing was pushed" in result.note.split("\n")[0]
    assert "tests/test_feature.py::test_the_value" in result.note, result.note


# ── the upgrade ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("note", ["review-repair 1 broke a gate",
                                  "suppression-repair 1 broke a gate (coverage?) — needs a human"])
def test_a_job_the_previous_version_parked_is_resumed_as_before(repo, tmp_path, note):
    """Its recorded result has the old words, no declared cause and no handle: it reads, and the
    resume it asks for runs the job to its pull request."""
    parked = RunResult.model_validate_json(RunResult(
        ticket_id="#9", state=JobState.ON_HOLD, note=note).model_dump_json(
            exclude={"hold_cause", "resume_handle"}))

    result, runner, _, _ = _run(repo, tmp_path, _reviewed(), handed={
        "resume_handle": parked.resume_handle, "spent_turns": parked.spent_turns})

    assert result.state is JobState.PR_OPEN and runner.forge.opened, result.note
