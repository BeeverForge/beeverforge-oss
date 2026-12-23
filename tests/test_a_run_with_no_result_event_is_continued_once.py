"""#1125, part a — a harness that ended without a result event is continued once, then it parks.

WHAT HAPPENED. Cards #276 and #699 parked on "no result event in agent output": the process had been
killed in the middle of its work, and the one missing line was read as the end of the job. The
session was intact, and its handle was in the same answer.

THE REAL RUNNER AND THE REAL ADAPTER over a real worktree box. Only the CLI is scripted: what it
prints is the stream it prints, and what it was asked is read off its command line.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import AcceptanceCriterion, JobState, Manifest, Ticket
from beeverforge.observability import InMemoryEventSink
from tests.test_walking_skeleton import (
    FakeTracker,
    _runner,
    of_the_card,
    repo,  # noqa: F401 — the fixture: a real repository with a bare origin to push to
)

TICKET = Ticket(id="#1", title="add feature", objective="add a feature", repo="o/app",
                acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])
GATES = Manifest(validate={"test": "test -f feature.py"})


def _init(session: str) -> dict:
    return {"type": "system", "subtype": "init", "session_id": session}


def _working(session: str, did: str) -> dict:
    return {"type": "assistant", "session_id": session, "message": {
        "usage": {"input_tokens": 100, "output_tokens": 10},
        "content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": did}}]}}


def _result(session: str, *, ok: bool = True, says: str = "done") -> dict:
    return {"type": "result", "subtype": "success" if ok else "error_max_turns", "result": says,
            "is_error": not ok, "session_id": session, "total_cost_usd": 0.5,
            "usage": {"input_tokens": 7, "output_tokens": 3}}


def _stream(*events: dict) -> str:
    return "\n".join(json.dumps(e) for e in events)


#: A run that was killed (137: the kernel's kill for memory) or ended with exit 0, mid-work.
KILLED, CLEAN = 137, 0


class _Scripted(WorktreeSandbox):
    """A real box whose harness CLI answers from a script: `(exit code, stream)` for each run."""

    def __init__(self, root: Path, *answers: tuple[int, str]) -> None:
        super().__init__(root=root)
        self._answers = list(answers)
        self.sessions: list[str] = []  # the session each run was told to resume, "" for a new one

    def harness_path(self, name: str) -> str:
        return f"/the-box/{name}"

    def run(self, *, workspace, command: str, timeout: int, on_output=None):
        if "/the-box/claude" not in command:
            return super().run(workspace=workspace, command=command, timeout=timeout,
                               on_output=on_output)
        resumed = re.search(r"--resume[= ](\S+)", command)
        self.sessions.append(resumed.group(1).strip("'") if resumed else "")
        (Path(workspace.path) / "feature.py").write_text(f"RUN = {len(self.sessions)}\n")
        return self._answers.pop(0)


@pytest.fixture
def job(repo, tmp_path, monkeypatch):  # noqa: F811
    """`run(*answers)`: the job over a CLI that answers these, a run each."""
    monkeypatch.delenv("BEEVERFORGE_AGENT_TOKENS", raising=False)
    monkeypatch.delenv("BEEVERFORGE_RESUME_BUCKET", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "solo")
    monkeypatch.setenv("BEEVERFORGE_RESUME_DIR", str(tmp_path / "store"))

    def run(*answers, manifest=GATES):
        box = _Scripted(tmp_path / "wt", *answers)
        sink = InMemoryEventSink()
        result = _runner(repo, FakeTracker(TICKET), manifest, tmp_path, sandbox=box, events=sink,
                         agent=ClaudeCodeAdapter()).run("#1")
        return result, box.sessions, sink
    return run


@pytest.mark.parametrize("rc", [KILLED, CLEAN])
def test_one_missing_result_event_continues_the_same_session(job, rc):
    result, sessions, _ = job((rc, _stream(_init("s1"), _working("s1", "a.py"))),
                              (0, _stream(_init("s1"), _working("s1", "b.py"), _result("s1"))))

    assert sessions == ["", "s1"]
    assert result.state is JobState.PR_OPEN, result.note


def test_the_second_miss_parks_with_the_stream_note(job):
    """No third run, and no fresh recovery pass over a box that kills what runs in it."""
    result, sessions, _ = job((KILLED, _stream(_init("s1"), _working("s1", "a.py"))),
                              (KILLED, _stream(_init("s1"), _working("s1", "last.py"))))

    assert sessions == ["", "s1"]
    assert result.state is JobState.ON_HOLD
    assert "no result event in agent output. What the stream shows:" in result.note
    assert "continued once" in result.note
    assert result.resume_handle, "a person's Resume has no session to go on from"


def test_both_runs_are_counted_and_the_dollars_are_unknown(job):
    """The run that was cut spent tokens and did work: neither is dropped with it. Its stream
    priced nothing, so the pass's dollars are unknown, never the continued run's alone."""
    result, _, sink = job((KILLED, _stream(_init("s1"), _working("s1", "a.py"))),
                          (0, _stream(_init("s1"), _working("s1", "b.py"), _result("s1"))))

    executor = [m for m in result.agent_runs if m.role == "executor"]
    assert [(m.input_tokens, m.output_tokens, m.cost_usd) for m in executor] == [(107, 13, None)]
    assert result.total_cost_usd is None
    did = " ".join(e.message for e in sink.events if e.kind == "agent_action")
    assert "a.py" in did and "b.py" in did


@pytest.mark.parametrize("planner", [
    pytest.param((1, _stream(_init("p1"), _result("p1", ok=False, says="1. feature.py"))),
                 id="reported-error"),
    pytest.param((1, "error: unknown option"), id="never-began"),
])
def test_a_planner_that_reported_a_failure_still_builds_and_runs_the_executor(job, planner):
    """Only a planner cut twice without a result event parks: a planner that reported its own
    error (a turn cap, or another harness's non-zero exit) or whose CLI never began still builds
    from its summary and runs the executor, as before."""
    result, sessions, _ = job(planner,
                              (0, _stream(_init("s1"), _result("s1"))),
                              manifest=Manifest(validate={"test": "true"},
                                                planner_stage=True))

    assert result.state is JobState.PR_OPEN, result.note
    assert len(sessions) == 2, "the executor did not run after the planner's own failure"


def test_tokens_are_unknown_when_the_continued_run_reported_none(job):
    """The first run's tokens are not the total when the run that followed did not report its own."""
    second = _result("s1")
    second.pop("usage")
    result, _, _ = job((KILLED, _stream(_init("s1"), _working("s1", "a.py"))),
                       (0, _stream(_init("s1"), _working("s1", "b.py"), second)))

    executor = [m for m in result.agent_runs if m.role == "executor"]
    assert [(m.input_tokens, m.output_tokens) for m in executor] == [(None, None)]


def test_tokens_are_unknown_when_the_cut_run_reported_none(job):
    """The second run's tokens are not the total when the cut run's stream reported none."""
    result, _, _ = job((KILLED, _stream(_init("s1"))),
                       (0, _stream(_init("s1"), _working("s1", "b.py"), _result("s1"))))

    executor = [m for m in result.agent_runs if m.role == "executor"]
    assert [(m.input_tokens, m.output_tokens) for m in executor] == [(None, None)]


def test_a_repair_that_was_cut_is_continued_before_the_gates_judge_it(job):
    gate = Manifest(validate={"test": of_the_card("grep -q 'RUN = 3' feature.py")})

    result, sessions, _ = job((0, _stream(_init("s1"), _result("s1"))),
                              (KILLED, _stream(_init("s2"), _working("s2", "a.py"))),
                              (0, _stream(_init("s2"), _result("s2"))), manifest=gate)

    assert sessions == ["", "", "s2"]
    assert result.state is JobState.PR_OPEN and result.repair_attempts == 1, result.note


@pytest.mark.parametrize("pass_kind", ["plan", "build", "repair"])
def test_a_pass_cut_twice_parks_and_one_cut_once_goes_on(job, pass_kind):
    """Plan, build and repair share one rule: the first cut is continued in its session and a
    good end goes on; a second cut parks with the stream's note and keeps the work for a Resume."""
    if pass_kind == "plan":
        manifest = Manifest(validate={"test": "true"}, planner_stage=True)
        before = ()
        then_good = (0, _stream(_init("p1"), _result("p1", says="1. feature.py")))
        after = ((0, _stream(_init("s1"), _result("s1"))),)
        cut = (KILLED, _stream(_init("p1"), _working("p1", "a.py")))
        cut_again = (KILLED, _stream(_init("p1"), _working("p1", "b.py")))
        good_sessions, park_sessions = ["", "p1", ""], ["", "p1"]
    elif pass_kind == "build":
        manifest = GATES
        before = ()
        then_good = (0, _stream(_init("s1"), _result("s1")))
        after = ()
        cut = (KILLED, _stream(_init("s1"), _working("s1", "a.py")))
        cut_again = (KILLED, _stream(_init("s1"), _working("s1", "b.py")))
        good_sessions = park_sessions = ["", "s1"]
    else:
        manifest = Manifest(validate={"test": of_the_card("grep -q 'RUN = 3' feature.py")})
        before = ((0, _stream(_init("s0"), _result("s0"))),)
        then_good = (0, _stream(_init("s2"), _result("s2")))
        after = ()
        cut = (KILLED, _stream(_init("s2"), _working("s2", "a.py")))
        cut_again = (KILLED, _stream(_init("s2"), _working("s2", "b.py")))
        good_sessions = park_sessions = ["", "", "s2"]

    result, sessions, _ = job(*before, cut, then_good, *after, manifest=manifest)
    assert result.state is JobState.PR_OPEN, result.note
    assert sessions == good_sessions

    result, sessions, _ = job(*before, cut, cut_again, *after, manifest=manifest)
    assert sessions == park_sessions
    assert result.state is JobState.ON_HOLD, result.note
    assert "no result event in agent output. What the stream shows:" in result.note
    assert "continued once" in result.note
    assert result.resume_handle, "a person's Resume has no session to go on from"


def test_a_plan_that_was_cut_is_continued_before_anything_is_built(job):
    result, sessions, _ = job((KILLED, _stream(_init("p1"), _working("p1", "a.py"))),
                              (0, _stream(_init("p1"), _result("p1", says="1. feature.py"))),
                              (0, _stream(_init("s1"), _result("s1"))),
                              manifest=Manifest(validate={"test": "true"},
                                                planner_stage=True))

    assert sessions == ["", "p1", ""]
    assert result.state is JobState.PR_OPEN, result.note


def test_a_plan_that_was_cut_twice_parks_instead_of_building_from_the_note(job):
    """Its summary is the stream's sentence, not a plan; the job parks and keeps the session."""
    result, sessions, _ = job((KILLED, _stream(_init("p1"), _working("p1", "a.py"))),
                              (KILLED, _stream(_init("p1"), _working("p1", "b.py"))),
                              (0, _stream(_init("s1"), _result("s1"))),
                              manifest=Manifest(validate={"test": "true"},
                                                planner_stage=True))

    assert result.state is JobState.ON_HOLD, result.note
    assert sessions == ["", "p1"], "the executor was run on a failed plan"
    assert "no result event in agent output. What the stream shows:" in result.note
    assert "continued once" in result.note
    assert result.resume_handle, "a person's Resume has no session to go on from"


def test_an_agent_error_goes_up_the_recovery_ladder_as_before(job):
    """A run that SAID it failed is not a cut one: one continue, then a fresh recovery, then it
    parks, and no run is added to them."""
    failed = (1, _stream(_init("s1"), _result("s1", ok=False, says="I am stuck")))

    result, sessions, _ = job(failed, failed, failed)

    assert sessions == ["", "s1", ""]
    assert result.state is JobState.ON_HOLD and "no result event" not in result.note


def test_a_run_that_never_began_has_no_session_to_continue(job):
    """The CLI refused its own arguments: nothing to go on from, so the ladder as before."""
    refused = (1, "error: unknown option")

    result, sessions, _ = job(refused, refused, refused)

    assert sessions == ["", "", ""], "the first run and the ladder's two, each from nothing"
    assert result.state is JobState.ON_HOLD and "continued once" not in result.note


def test_a_usage_limit_with_no_result_event_is_still_a_pause(job):
    """What the CLI said decides (#750): a limit waits for its window, and is not run into twice."""
    limited = (1, _stream(_init("s1")) + "\nClaude usage limit reached|1893456000")

    result, sessions, _ = job(limited)

    assert sessions == [""]
    assert result.state is JobState.PAUSED, result.note


def test_a_role_that_answers_somebody_is_not_asked_twice(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "solo")
    monkeypatch.delenv("BEEVERFORGE_AGENT_TOKENS", raising=False)
    from beeverforge.adapters.sandbox.base import Workspace

    box = _Scripted(tmp_path / "wt", (KILLED, _stream(_init("c1"))))
    (tmp_path / "view").mkdir()

    answer = ClaudeCodeAdapter().chat(
        sandbox=box, workspace=Workspace(path=tmp_path / "view", branch="b",
                                         base_branch="main"), question="why?")

    assert not answer.ok and box.sessions == [""]


def test_a_run_a_person_stopped_is_not_continued(tmp_path, monkeypatch, caplog):
    """A person's Stop is not a cut run to continue: the box kills the job's work and no second
    command is started in its session."""
    from beeverforge.adapters.agent.base import AgentContext
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.stopping import Stop

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "solo")
    monkeypatch.delenv("BEEVERFORGE_AGENT_TOKENS", raising=False)
    monkeypatch.delenv("BEEVERFORGE_RESUME_BUCKET", raising=False)
    monkeypatch.setenv("BEEVERFORGE_RESUME_DIR", str(tmp_path / "store"))
    stop = Stop()

    class _Stopped(_Scripted):
        def run(self, *, workspace, command, timeout, on_output=None):
            if "/the-box/claude" in command:
                stop.request("a person stopped the job")
            return super().run(workspace=workspace, command=command, timeout=timeout,
                               on_output=on_output)

    box = _Stopped(tmp_path / "wt",
                   (KILLED, _stream(_init("s1"), _working("s1", "a.py"))),
                   (KILLED, _stream(_init("s1"), _working("s1", "b.py"))))
    box.stop = stop
    (tmp_path / "view").mkdir()
    with caplog.at_level("WARNING"):
        result = ClaudeCodeAdapter().execute(
            sandbox=box,
            workspace=Workspace(path=tmp_path / "view", branch="b", base_branch="main"),
            context=AgentContext(ticket=TICKET, allowed_tools=["Edit"]))

    assert box.sessions == [""], "a stopped run was continued in its session"
    assert result.missed_results == 1
    assert "BEEVERFORGE_NO_RESULT_EVENT" not in caplog.text


def test_both_real_boxes_carry_the_stop_the_adapter_reads(tmp_path):
    """`_stopped` reads `sandbox.stop`: both real boxes carry it, and `JobRunner.hears` hands it
    the job's stop so the adapter sees a person's request."""
    from types import SimpleNamespace

    from beeverforge.adapters.agent.claude_code import _stopped
    from beeverforge.adapters.sandbox.container import ContainerSandbox
    from beeverforge.adapters.sandbox.stopping import Stop
    from beeverforge.orchestrator.machine import JobRunner

    for box in (WorktreeSandbox(root=tmp_path / "wt"),
                ContainerSandbox(image="irrelevant", project="p")):
        assert getattr(box, "stop", "absent") is None, f"{type(box).__name__} has no stop"
        stop = Stop()
        JobRunner.hears(SimpleNamespace(sandbox=box, stop=None), stop)
        assert box.stop is stop, f"{type(box).__name__} was not handed the job's stop"
        assert _stopped(box) is False
        stop.request("a person stopped the job")
        assert _stopped(box) is True
