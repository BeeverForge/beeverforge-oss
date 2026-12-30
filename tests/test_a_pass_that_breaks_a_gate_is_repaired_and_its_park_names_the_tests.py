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

import ast
import sys

import pytest
import test_walking_skeleton as spine

from beeverforge.adapters.sandbox.timeouts import timeout_result
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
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
from beeverforge.techlead.classify import CODE, PROJECT, REQUIREMENT, classify
from tests.the_tree_read_once import parsed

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


def _run(repo, tmp_path, made, *, gate: str = PYTEST, handed=None, security: str = "true",
         **manifest):
    agent, reviewer, more = made
    tracker = spine.FakeTracker(_ticket(), assignees=["someone"])
    events = InMemoryEventSink()
    runner = spine._runner(
        repo, tracker,
        Manifest(validate={"test": gate, "security": security}, **more, **manifest),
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
    assert "One repair pass was made from what the gate printed, and it still fails." in (
        result.note), result.note


@both
def test_a_job_whose_repair_attempts_are_spent_gets_no_pass_and_says_so(repo, tmp_path, broke, job):
    made = job(mends=(True,))
    result, _, _, agent = _run(repo, tmp_path, made, repair_max_attempts=0)

    assert agent.gate_briefs == []
    assert result.state is JobState.ON_HOLD
    assert "No repair pass was made" in result.note, result.note
    assert result.hold_cause == CODE and _read_by_the_job(result) == CODE


@both
@pytest.mark.parametrize("passes", [0, 1])
def test_a_gate_that_only_ran_out_of_time_after_a_pass_gets_none_and_is_not_called_broken(
        repo, tmp_path, monkeypatch, broke, job, passes):
    """At once, or after the pass that a failure it did name was given."""
    made = job(mends=(False,))
    run = WorktreeSandbox.run

    def out_of_time(self, *, command, timeout, **asked):
        got = run(self, command=command, timeout=timeout, **asked)
        return (timeout_result(command, timeout, "") if command == PYTEST and got[0]
                and len(made[0].gate_briefs) == passes else got)

    monkeypatch.setattr(WorktreeSandbox, "run", out_of_time)
    result, _, _, agent = _run(repo, tmp_path, made)

    assert result.state is JobState.ON_HOLD and len(agent.gate_briefs) == passes, result.note
    assert result.stop.code == "gate-out-of-time" and result.hold_cause == PROJECT
    assert f"It was run after {broke}." in result.note and "broke a gate" not in result.note
    assert "`timeouts.gate_minutes`" in result.note


@both
def test_a_job_past_its_cost_ceiling_gets_no_pass(repo, tmp_path, broke, job):
    # the first pass costs 0.01 and the one that breaks the gate 0.02
    result, _, _, agent = _run(repo, tmp_path, job(), max_cost_usd=0.025)

    assert agent.gate_briefs == [] and result.state is JobState.ON_HOLD
    assert "No repair pass was made" in result.note and "cost ceiling" in result.note, result.note
    assert result.hold_cause == REQUIREMENT and _read_by_the_job(result) == REQUIREMENT


@both
def test_a_job_past_its_effort_budget_gets_no_pass_and_says_so(repo, tmp_path, broke, job):
    result, _, _, agent = _run(repo, tmp_path, job(), effort_budget_turns=50,
                               handed={"spent_turns": 50})

    assert agent.gate_briefs == [] and result.state is JobState.ON_HOLD
    assert "No repair pass was made" in result.note and "effort budget" in result.note, result.note
    assert result.hold_cause == REQUIREMENT and _read_by_the_job(result) == REQUIREMENT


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

def test_the_event_names_so_many_tests_and_counts_them_all(repo, tmp_path):
    from beeverforge.orchestrator.machine import GATE_EVENT_TESTS

    failing = GATE_EVENT_TESTS + 7
    many = ("import pytest\nfrom feature import VALUE\n\n\n"
            f"@pytest.mark.parametrize('n', range({failing}))\n"
            "def test_the_value(n):\n    assert VALUE == 42\n")
    _, _, events, _ = _run(repo, tmp_path, _suppressed(mends=(), tests=many))

    for red in _red(events):
        assert red["failing_tests"] == [f"tests/test_feature.py::test_the_value[{n}]"
                                        for n in range(GATE_EVENT_TESTS)], red["failing_tests"]
        assert red["failing_count"] == failing, red["failing_count"]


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


def test_the_event_and_the_note_name_a_test_whose_module_failed_to_load(repo, tmp_path):
    """A pytest collection error is an `ERROR` line with no `::test`; the event and the note both
    keep the module's id and count it once (#1250)."""
    class _BreaksTheImport(_BreaksIt):
        def repair(self, *, sandbox, workspace, context, failure_log):
            if "validation gates FAILED" in failure_log:
                self.gate_briefs.append(failure_log)
                return AgentRunResult(ok=True, summary="left it red", cost_usd=0.02)
            (workspace.path / "tests" / "test_feature.py").write_text(
                "raise RuntimeError('cannot import the feature')\n")
            return AgentRunResult(ok=True, summary="broke the import", cost_usd=0.02)

    agent = _BreaksTheImport(first="VALUE = 42  # type: ignore\n")
    result, runner, events, _ = _run(repo, tmp_path, (agent, None, {}))

    assert result.state is JobState.ON_HOLD, result.note
    assert len(agent.gate_briefs) == 1 and result.repair_attempts == 1
    assert "`test` exited 2, 1 failing test" in result.note, result.note
    assert "tests/test_feature.py" in result.note, result.note
    assert "and 1 more" not in result.note, result.note
    red = _red(events)[-1]
    assert red["failing_tests"] == ["tests/test_feature.py"], red["failing_tests"]
    assert red["failing_count"] == 1, red["failing_count"]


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


def test_a_proof_repair_that_leaves_a_test_red_on_the_base_too_does_not_park(repo, tmp_path):
    """The proof repair runs the same comparison with the base as the other repairs (#1143): its
    failed test is red on the base too, so the card opens its pull request with the red named."""
    from test_the_plan_is_verified_not_judged import _Answers, _card, _Writes

    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "test_refunds.py").write_text(
        "from refunds import post\n\n\ndef test_posts():\n    assert post() == 1\n")
    (repo / "refunds.py").write_text("def post():\n    return 0\n")
    spine._git(["add", "-A"], repo)
    spine._git(["-c", "user.email=t@t.dev", "-c", "user.name=t", "commit", "-qm",
                "a red test on main"], repo)
    spine._git(["push", "-q", "origin", "main"], repo)
    ticket = _card(("A refund posts an entry", "test"))
    agent = _Writes({"refunds.py": "def post():\n    return 1\n"},
                    repaired={"tests/test_refunds.py": "def test_posts():\n    assert False\n"})
    runner = spine._runner(
        repo, spine.FakeTracker(ticket),
        Manifest(validate={"test": f"test ! -d tests || {PYTEST}", "security": "true"}), tmp_path,
        agent=agent, reviewer=_Answers({1: "passed"}))
    result = runner.run(ticket.id, names_tests=False)

    assert result.state is JobState.PR_OPEN and not runner.forge.merged, result.note
    assert result.base_red == ["tests/test_refunds.py::test_posts"]
    assert "`tests/test_refunds.py::test_posts`" in runner.forge.opened["body"]


#: A gate whose last line is a service's. A park that read it as its own cause would wait for that
#: service to answer, and run again with nobody called.
OUTAGE = f"{PYTEST} || {{ echo '503 Service Unavailable'; exit 1; }}"


def _adjusted(repo, tmp_path, *, security="true", **manifest):
    """An adjust pass a person asked for, whose work leaves the gate red."""
    from test_a_pass_that_changed_nothing import _pr_branch

    class _Breaks(_BreaksIt):
        def repair(self, *, sandbox, workspace, context, failure_log):
            self.execute(sandbox=sandbox, workspace=workspace, context=context)
            return AgentRunResult(ok=True, summary="adjusted", cost_usd=0.02)

    _pr_branch(repo, "beeverforge/9")
    runner = spine._runner(
        repo, spine.FakeTracker(_ticket()),
        Manifest(validate={"test": OUTAGE, "security": security}, **manifest), tmp_path,
        agent=_Breaks(first=WRONG))
    return runner.repair_ci("#9", "please change it", "https://forge/pr/1", human=True)


def _read_by_the_job(result) -> str:
    """The cause the job acts on, read from the park as the workflow reads it."""
    return classify(result.note, state=result.state.value, cause=result.hold_cause).cause


def test_an_adjust_pass_held_on_a_red_gate_names_the_test_and_its_own_cause(repo, tmp_path):
    result = _adjusted(repo, tmp_path)

    assert result.state is JobState.ON_HOLD and "Nothing was pushed" in result.note.split("\n")[0]
    assert "tests/test_feature.py::test_the_value" in result.note, result.note
    assert "503 Service Unavailable" in result.note, "the gate did not print it?"
    assert _read_by_the_job(result) == CODE, "what the project printed steered the verdict"


@pytest.mark.parametrize(("more", "opens", "cause"), [
    ({"max_cost_usd": 0.01}, "cost ceiling reached", REQUIREMENT),
    ({"security": "no-such-scanner"}, "a gate could not run", PROJECT),
    # what `dash` says of a missing command, which names no rule of `classify`, on any machine
    ({"security": "echo 'sh: 1: scan: not found'; exit 127"}, "a gate could not run", PROJECT),
], ids=["the cost ceiling", "a gate that could not run", "a shell that says only `not found`"])
def test_an_adjust_pass_held_for_something_else_keeps_that_cause(repo, tmp_path, more, opens,
                                                                 cause):
    """Beside a gate that failed and printed: the sentence the park opens with says what it is."""
    result = _adjusted(repo, tmp_path, **more)

    assert result.note.startswith(opens) and "503 Service Unavailable" in result.note, result.note
    assert _read_by_the_job(result) == cause, result.hold_cause


def test_the_park_at_the_cost_ceiling_names_its_gate_too(repo, tmp_path):
    """The build's own repairs ran out of money with the gate still red: the park said the price and
    not the gate."""
    agent = _BreaksIt(first=WRONG, mends=())
    # the first pass costs 0.01 and its one gate repair 0.02
    result, runner, _, _ = _run(repo, tmp_path, (agent, None, {}), gate=OUTAGE, max_cost_usd=0.025)

    said = [c for c in runner.tracker.comments if "cost ceiling" in c][-1]
    for surface in (result.note, said):
        assert "`test` exited 1" in surface, surface
        assert "tests/test_feature.py::test_the_value" in surface, surface
    assert result.note.startswith("cost ceiling reached"), result.note
    assert _read_by_the_job(result) == REQUIREMENT, "what the project printed steered the verdict"


def test_a_gate_that_could_not_run_on_the_first_gates_is_the_projects_cause(repo, tmp_path):
    result, _, _, _ = _run(repo, tmp_path, _suppressed(),
                           gate="beeverforge-not-a-real-tool-1354 check .")

    assert result.state is JobState.ON_HOLD and "a gate could not run" in result.note, result.note
    assert result.hold_cause == PROJECT and _read_by_the_job(result) == PROJECT


def test_the_first_gate_park_names_a_failing_gate_beside_one_that_could_not_run(
        repo, tmp_path):
    """A gate that failed with tests beside one that could not run (Q3): the note still says
    which test failed, under the project's cause."""
    result, runner, _, _ = _run(
        repo, tmp_path, (_BreaksIt(first=WRONG), None, {}),
        security="beeverforge-not-a-real-tool-1354 scan .")

    said = [c for c in runner.tracker.comments if "On hold" in c][-1]
    for surface in (result.note, said):
        assert "a gate could not run" in surface, surface
        assert "`test` exited 1" in surface, surface
        assert "tests/test_feature.py::test_the_value" in surface, surface
    assert result.hold_cause == PROJECT and _read_by_the_job(result) == PROJECT


def test_a_gate_that_could_not_run_after_a_later_repair_is_the_projects_cause(repo, tmp_path):
    class _DeletesTheTool(_BreaksIt):
        def execute(self, *, sandbox, workspace, context):
            out = super().execute(sandbox=sandbox, workspace=workspace, context=context)
            tool = workspace.path / "scanner"
            tool.write_text("#!/bin/sh\nexit 0\n")
            tool.chmod(0o755)
            return out

        def repair(self, *, sandbox, workspace, context, failure_log):
            (workspace.path / "scanner").unlink(missing_ok=True)
            return AgentRunResult(ok=True, summary="removed the tool", cost_usd=0.02)

    agent = _DeletesTheTool(first="VALUE = 42  # type: ignore\n")
    result, _, _, _ = _run(repo, tmp_path, (agent, None, {}), gate="./scanner && " + PYTEST)

    assert result.state is JobState.ON_HOLD and "a gate could not run" in result.note, result.note
    assert "It was run after suppression-repair 1." in result.note, result.note
    assert result.hold_cause == PROJECT and _read_by_the_job(result) == PROJECT


def test_a_later_gate_park_names_a_failing_gate_beside_one_that_could_not_run(repo, tmp_path):
    """The same under a repair park: a gate that failed with tests is named even though another
    gate could not run."""
    class _DeletesTheToolOnTheSuppressionRepair(_BreaksIt):
        def execute(self, *, sandbox, workspace, context):
            out = super().execute(sandbox=sandbox, workspace=workspace, context=context)
            tool = workspace.path / "scanner"
            tool.write_text("#!/bin/sh\nexit 0\n")
            tool.chmod(0o755)
            return out

        def repair(self, *, sandbox, workspace, context, failure_log):
            if "validation gates FAILED" not in failure_log:
                (workspace.path / "scanner").unlink(missing_ok=True)
            return super().repair(sandbox=sandbox, workspace=workspace, context=context,
                                  failure_log=failure_log)

    agent = _DeletesTheToolOnTheSuppressionRepair(first="VALUE = 42  # type: ignore\n")
    result, runner, _, _ = _run(
        repo, tmp_path, (agent, None, {}), security="./scanner")

    said = [c for c in runner.tracker.comments if "On hold" in c][-1]
    for surface in (result.note, said):
        assert "a gate could not run" in surface, surface
        assert "It was run after suppression-repair 1." in surface, surface
        assert "`test` exited 1" in surface, surface
        assert "tests/test_feature.py::test_the_value" in surface, surface
    assert result.hold_cause == PROJECT and _read_by_the_job(result) == PROJECT


def test_a_gate_that_could_not_run_after_a_gate_repair_is_the_projects_cause(repo, tmp_path):
    """The second gate run, after the pass made from what the gate printed, can leave a gate that
    could not run: the park says so and declares PROJECT, not the change's cause."""
    class _DeletesTheToolOnTheGateRepair(_BreaksIt):
        def execute(self, *, sandbox, workspace, context):
            out = super().execute(sandbox=sandbox, workspace=workspace, context=context)
            tool = workspace.path / "scanner"
            tool.write_text("#!/bin/sh\nexit 0\n")
            tool.chmod(0o755)
            return out

        def repair(self, *, sandbox, workspace, context, failure_log):
            if "validation gates FAILED" in failure_log:
                self.gate_briefs.append(failure_log)
                (workspace.path / "scanner").unlink(missing_ok=True)
                (workspace.path / "feature.py").write_text(WRONG)
                return AgentRunResult(ok=True, summary="removed the tool", cost_usd=0.02)
            (workspace.path / "feature.py").write_text(WRONG)
            return AgentRunResult(ok=True, summary="rewrote it", cost_usd=0.02)

    agent = _DeletesTheToolOnTheGateRepair(first="VALUE = 42  # type: ignore\n")
    result, runner, _, _ = _run(
        repo, tmp_path, (agent, None, {}), security="./scanner")

    assert result.state is JobState.ON_HOLD, result.note
    assert len(agent.gate_briefs) == 1 and result.repair_attempts == 1
    assert "a gate could not run" in result.note, result.note
    assert "`security`" in result.note, result.note
    assert "`test` exited 1" in result.note, result.note
    assert "tests/test_feature.py::test_the_value" in result.note, result.note
    assert "No repair was attempted" not in result.note, result.note
    assert result.hold_cause == PROJECT and _read_by_the_job(result) == PROJECT


def test_a_workflow_only_failure_after_a_later_repair_is_handed_over(repo, tmp_path):
    workflow = ".github/workflows/nightly.yml"
    reads = ('from pathlib import Path\n\n\ndef test_reads_the_workflow():\n'
             f'    assert Path("{workflow}").read_text()\n')

    class _AddsAWorkflow(_BreaksIt):
        def repair(self, *, sandbox, workspace, context, failure_log):
            if "validation gates FAILED" in failure_log:
                return super().repair(sandbox=sandbox, workspace=workspace, context=context,
                                      failure_log=failure_log)
            (workspace.path / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
            (workspace.path / workflow).write_text("name: nightly\non: [push]\n")
            (workspace.path / "tests" / "test_feature.py").write_text(reads)
            return AgentRunResult(ok=True, summary="added a workflow", cost_usd=0.02)

    agent = _AddsAWorkflow(first="VALUE = 42  # type: ignore\n")
    result, runner, _, _ = _run(repo, tmp_path, (agent, None, {}))

    assert result.state is JobState.NEEDS_WORKFLOW_CHANGE, result.note
    assert result.hold_cause == REQUIREMENT and _read_by_the_job(result) == REQUIREMENT
    assert agent.gate_briefs == [], "a pass was spent on a workflow file the bot may not push"
    assert "`test`" in result.note and "tests/test_feature.py::test_reads_the_workflow" in (
        result.note), result.note
    assert ("The gate was run again after suppression-repair 1 and no gate repair was spent on "
            "it.") in result.note, result.note
    assert "No gate repair was spent and no second gate was run." not in result.note
    assert workflow in result.note
    assert any("```diff" in c and workflow in c for c in runner.tracker.comments)


def test_a_workflow_only_failure_after_a_gate_repair_pass_is_handed_over(repo, tmp_path):
    workflow = ".github/workflows/nightly.yml"
    reads = ('from pathlib import Path\n\n\ndef test_reads_the_workflow():\n'
             f'    assert Path("{workflow}").read_text()\n')

    class _AddsAWorkflowOnTheGateRepair(_BreaksIt):
        def repair(self, *, sandbox, workspace, context, failure_log):
            if "validation gates FAILED" in failure_log:
                self.gate_briefs.append(failure_log)
                (workspace.path / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
                (workspace.path / workflow).write_text("name: nightly\non: [push]\n")
                (workspace.path / "tests" / "test_feature.py").write_text(reads)
                return AgentRunResult(ok=True, summary="added a workflow", cost_usd=0.02)
            (workspace.path / "feature.py").write_text(WRONG)
            return AgentRunResult(ok=True, summary="rewrote it", cost_usd=0.02)

    agent = _AddsAWorkflowOnTheGateRepair(first="VALUE = 42  # type: ignore\n")
    result, runner, _, _ = _run(repo, tmp_path, (agent, None, {}))

    assert result.state is JobState.NEEDS_WORKFLOW_CHANGE, result.note
    assert result.repair_attempts == 1 and len(agent.gate_briefs) == 1
    assert ("One gate repair pass was made and the gate was run again after suppression-repair "
            "1, and it still fails only on tests that read it.") in result.note, result.note
    assert "No gate repair was spent and no second gate was run." not in result.note
    assert result.hold_cause == REQUIREMENT and _read_by_the_job(result) == REQUIREMENT
    assert any("```diff" in c and workflow in c for c in runner.tracker.comments)


class _RebasesIntoRed(WorktreeSandbox):
    def __init__(self, *args, breaks: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        self._breaks = breaks

    def rebase_onto_base(self, *, workspace, base, remote_url=None) -> str:
        if self._breaks:
            (workspace.path / "feature.py").write_text(WRONG)
        return "rebased"


def _parked_after_a_rebase(repo, tmp_path, *, gate: str = PYTEST, breaks: bool = True,
                           security: str = "true", agent=None, tool: bool = False,
                           refuse_commit: bool = False):
    ticket = _ticket()
    events = InMemoryEventSink()
    sandbox = _RebasesIntoRed(root=tmp_path / "wt", breaks=breaks)
    runner = spine._runner(repo, spine.FakeTracker(ticket),
                           Manifest(validate={"test": gate, "security": security}),
                           tmp_path, sandbox=sandbox, events=events, agent=agent)
    if refuse_commit:
        def _refuse(ws, ticket):
            raise RuntimeError("git refused to commit the job's work in the box (exit 128)")
        runner._commit = _refuse
    branch = "beeverforge/9"
    ws = sandbox.prepare(repo_path=repo, base_branch="main", branch=branch)
    (ws.path / "conftest.py").write_text("")
    (ws.path / "tests").mkdir(exist_ok=True)
    (ws.path / "tests" / "test_feature.py").write_text(TESTS)
    (ws.path / "feature.py").write_text(RIGHT)
    if tool:
        (ws.path / "scanner").write_text("#!/bin/sh\nexit 0\n")
        (ws.path / "scanner").chmod(0o755)
    spine._git(["add", "-A"], ws.path)
    spine._git(["-c", "user.email=bot@example.invalid", "-c", "user.name=bot",
                "commit", "-qm", "the feature"], ws.path)
    held = runner._auto_merge(ticket, ws, "https://forge/pr/1", "main", branch,
                              RunResult(ticket_id="#9", state=JobState.PR_OPEN), None)
    return held, events


def test_the_park_after_a_rebase_that_failed_a_gate_names_it_and_its_tests(repo, tmp_path):
    held, events = _parked_after_a_rebase(repo, tmp_path)

    assert held is not None and held.state is JobState.ON_HOLD, held and held.note
    assert held.pr_url == "https://forge/pr/1"
    assert "`test`" in held.note.split("\n\n")[0], held.note
    assert "tests/test_feature.py::test_the_value" in held.note
    assert held.hold_cause == CODE and _read_by_the_job(held) == CODE
    assert any("tests/test_feature.py::test_the_value" in (r.get("failing_tests") or ())
               for r in _red(events))


def test_the_park_after_a_rebase_of_a_gate_that_could_not_run_is_the_projects_cause(
        repo, tmp_path):
    held, _ = _parked_after_a_rebase(
        repo, tmp_path, gate="beeverforge-not-a-real-tool-1354 check .", breaks=False)

    assert held is not None and held.state is JobState.ON_HOLD, held and held.note
    assert "a gate could not run" in held.note, held.note
    assert held.hold_cause == PROJECT and _read_by_the_job(held) == PROJECT


def test_the_park_after_a_rebase_names_a_failing_gate_beside_one_that_could_not_run(
        repo, tmp_path):
    held, _ = _parked_after_a_rebase(
        repo, tmp_path, security="beeverforge-not-a-real-tool-1354 scan .")

    assert held is not None and held.state is JobState.ON_HOLD, held and held.note
    assert "a gate could not run" in held.note, held.note
    assert "`test`" in held.note.split("\n\n")[0], held.note
    assert "`test` exited 1" in held.note, held.note
    assert "tests/test_feature.py::test_the_value" in held.note, held.note
    assert held.hold_cause == PROJECT and _read_by_the_job(held) == PROJECT


def test_the_park_after_a_rebase_repair_that_leaves_a_gate_that_could_not_run_names_it(
        repo, tmp_path):
    class _RemovesTheToolOnTheRepair:
        def repair(self, *, sandbox, workspace, context, failure_log):
            (workspace.path / "scanner").unlink(missing_ok=True)
            (workspace.path / "feature.py").write_text(RIGHT)
            return AgentRunResult(ok=True, summary="removed the tool", cost_usd=0.02)

    held, _ = _parked_after_a_rebase(
        repo, tmp_path, security="./scanner", tool=True,
        agent=_RemovesTheToolOnTheRepair())

    assert held is not None and held.state is JobState.ON_HOLD, held and held.note
    assert "a gate could not run" in held.note, held.note
    assert "`security`" in held.note, held.note
    assert "No repair was attempted" not in held.note, held.note
    assert held.hold_cause == PROJECT and _read_by_the_job(held) == PROJECT


def test_the_park_after_a_rebase_repair_that_git_will_not_commit_names_the_gate(repo, tmp_path):
    held, _ = _parked_after_a_rebase(repo, tmp_path, refuse_commit=True)

    assert held is not None and held.state is JobState.ON_HOLD, held and held.note
    assert "`test`" in held.note.split("\n\n")[0], held.note
    assert "tests/test_feature.py::test_the_value" in held.note, held.note
    assert "could not be committed" in held.note, held.note
    assert held.hold_cause == CODE and _read_by_the_job(held) == CODE


# ── every place that runs the gates ──────────────────────────────────────────────────────────────

#: Every `self._validate(` call in machine.py, by the method that holds it, and whether it is the
#: read-only call (`only_read=True`, which runs no gate). A new place fails here until it is named
#: and held to the park that names its gate, its tests and its cause.
GATE_CALL_SITES = {
    "run": [False],
    "_gates_on_a_repair": [False, False],
    "_the_gates_after": [False],
    "_land_again": [False],
    "_the_adjusted_change_passes_its_gates": [False],
    "_onto_the_current_base": [False],
    "_a_conflict_gets_a_builder_pass": [False],
    "_repair_a_rebase_that_validated_red": [False],
    "_decided_again": [True],
}


def _validate_call_sites() -> dict[str, list[bool]]:
    class Sites(ast.NodeVisitor):
        def __init__(self) -> None:
            self.methods: list[str] = []
            self.sites: dict[str, list[bool]] = {}

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self.visit_FunctionDef(node)

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self.methods.append(node.name)
            self.generic_visit(node)
            self.methods.pop()

        def visit_Call(self, node: ast.Call) -> None:
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "_validate":
                only_read = any(
                    k.arg == "only_read" and isinstance(k.value, ast.Constant)
                    and k.value.value is True for k in node.keywords)
                self.sites.setdefault(".".join(self.methods), []).append(only_read)
            self.generic_visit(node)

    sites = Sites()
    sites.visit(parsed("beeverforge/orchestrator/machine.py"))
    return sites.sites


def test_every_gate_machine_py_runs_goes_through_a_named_call_site():
    assert _validate_call_sites() == GATE_CALL_SITES, (
        "a new `self._validate(` site in machine.py: name its method here and hold its park to "
        "the gate, the failing tests and the cause")


# ── the upgrade ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("note", ["review-repair 1 broke a gate",
                                  "suppression-repair 1 broke a gate (coverage?) — needs a human"])
def test_a_job_the_previous_version_parked_is_resumed_as_before(repo, tmp_path, note):
    """Its recorded result has the old words, no declared cause and the turns it had spent. NO
    HANDLE: that version parked here without pushing the work, so none was ever recorded, and the
    resume builds the card again. It reads, the job goes to its pull request, and its turns go on
    from where they were."""
    parked = RunResult.model_validate_json(RunResult(
        ticket_id="#9", state=JobState.ON_HOLD, note=note, spent_turns=7).model_dump_json(
            exclude={"hold_cause", "resume_handle"}))

    result, runner, _, _ = _run(repo, tmp_path, _reviewed(), handed={
        "resume_handle": parked.resume_handle, "spent_turns": parked.spent_turns})

    assert result.state is JobState.PR_OPEN and runner.forge.opened, result.note
    assert result.spent_turns >= 7, "the turns the parked attempt spent were forgotten"
