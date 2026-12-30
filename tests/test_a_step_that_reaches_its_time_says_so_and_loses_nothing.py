"""A step of a run that reaches its time names the limit and what gives it more, each time is the
project's to set, and nothing that was done is lost when one is reached (#1270).

THE DEFECT. A deploy of the promotion chain longer than the twenty minutes a box waits held the card
as "not reached", and nothing ever read that it had ended well. The preparation, the list of tests
and the end-to-end run had times no project could change, and a gate stopped at its own read as a
gate that failed, with no reason in what was kept of its output.
"""

from __future__ import annotations

import asyncio
import subprocess
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from temporalio import activity
from temporalio.worker import Worker

from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.adapters.sandbox.timeouts import timeout_result
from beeverforge.contracts import JobState, Manifest, RunResult
from beeverforge.contracts.manifest import Timeouts
from beeverforge.observability import limits
from beeverforge.orchestrator import machine
from beeverforge.orchestrator.validation import gate_seconds
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import JobParams, PromoteInput, ReleaseInput
from tests import test_temporal_workflow as jobs
from tests.test_a_manifest_that_would_announce_early_is_refused import (
    _CHAIN,
    _Deploys,
)
from tests.test_a_manifest_that_would_announce_early_is_refused import _runner as _promotion
from tests.test_temporal_workflow import env  # noqa: F401 — a fixture, by name
from tests.test_walking_skeleton import FakeTracker, _runner, repo  # noqa: F401 — the same

CHANGED = {"setup_minutes": 61, "gate_minutes": 62, "inventory_minutes": 13, "e2e_minutes": 64,
           "promotion_minutes": 65}


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))


class _Box(WorktreeSandbox):
    """A box that ends the commands named in `slow` at their time, and records each command's."""

    def __init__(self, root, slow=()) -> None:
        super().__init__(root=root)
        self.slow, self.waits = slow, {}

    def run(self, *, workspace, command, timeout, **kw):
        self.waits[command] = timeout
        if command in self.slow:
            return timeout_result(command, timeout, "line\n" * 60)
        return super().run(workspace=workspace, command=command, timeout=timeout, **kw)


def _ticket(**kw):
    from tests.test_a_failing_setup_is_not_silent import _ticket as ticket

    made = ticket()
    return made.model_copy(update=kw) if kw else made


def _run(repo, tmp_path, manifest, *, slow=(), **kw):  # noqa: F811
    box, tracker = _Box(tmp_path / "wt", slow), FakeTracker(_ticket(**kw.pop("ticket", {})))
    runner = _runner(repo, tracker, manifest, tmp_path, sandbox=box, **kw)
    runner.project = SimpleNamespace(name="shop", language="en")
    return runner, box


# ── the times of a project ──────────────────────────────────────────────────────────────────────

def test_the_defaults_are_the_times_there_were_and_a_key_nobody_reads_is_refused():
    said = Timeouts()
    assert (said.setup_minutes, said.gate_minutes, said.inventory_minutes, said.e2e_minutes) == (
        30, 30, 5, 25)
    for wrong in ({"gates_minutes": 60}, {"setup_minutes": 0}, {"inventory_minutes": 61}):
        with pytest.raises(ValidationError):
            Manifest(timeouts=wrong)


def test_each_step_is_waited_for_as_long_as_the_project_says(repo, tmp_path):  # noqa: F811
    manifest = Manifest(setup=["true"], validate={"test": "true ", "lint": {
        "command": " true", "timeout_minutes": 7}}, timeouts=CHANGED)
    runner, box = _run(repo, tmp_path, manifest)
    runner.run("#1")

    assert box.waits["true"] == 61 * 60 and box.waits["true "] == 62 * 60
    assert box.waits[" true"] == 7 * 60, "a gate's own time comes first"
    assert gate_seconds("x", manifest) == 62 * 60


def test_a_preparation_stopped_at_its_time_says_so(repo, tmp_path):  # noqa: F811
    runner, _box = _run(repo, tmp_path, Manifest(setup=["true"], validate={"test": "true "},
                                                 timeouts={"setup_minutes": 2}), slow=("true",))
    note = runner.run("#1").note

    assert "was stopped after 2 minutes (`timeouts.setup_minutes`" in note, note
    assert "exited 124" not in note


@pytest.mark.parametrize("gate, named", [
    ("false", "timeouts.gate_minutes"),
    ({"command": "false", "timeout_minutes": 3}, "validate.test.timeout_minutes")])
def test_a_gate_stopped_at_its_time_says_so_before_its_output(gate, named, tmp_path):
    said = []
    host = SimpleNamespace(sandbox=_Box(tmp_path, ("false",)), manifest=Manifest(
        validate={"test": gate}, timeouts={"gate_minutes": 3}),
        _emit=lambda ticket, kind, text, **kw: said.append(text))
    box = SimpleNamespace(path=tmp_path)
    ran = machine.JobRunner._run_validations(host, box, [], None)
    [result] = [one for one in ran if one.name == "test"]

    first = result.output_tail.splitlines()[0]
    assert "stopped after 3 minutes" in first and f"`{named}`" in first
    assert not result.passed and "test: FAIL · stopped at its time" in said


#: Red on the change alone: the main line has no such file.
GATE = "test ! -f work.txt"


class _Mends:
    """A builder that changes the code at each pass, and counts the repairs it was asked for."""

    name = "mends"

    def __init__(self):
        self.repairs = 0

    def _writes(self, workspace, words):
        from beeverforge.adapters.agent.base import AgentRunResult

        (workspace.path / "work.txt").write_text(f"{words}\n")
        return AgentRunResult(ok=True, summary=words)

    def execute(self, *, workspace, **_):
        return self._writes(workspace, "built")

    def repair(self, *, workspace, **_):
        self.repairs += 1
        return self._writes(workspace, f"mended {self.repairs}")


@pytest.mark.parametrize("out_of_time, repairs", [(True, 0), (False, 3)])
def test_a_gate_that_only_ran_out_of_time_gets_no_repair_and_says_what_gives_it_more(
        repo, tmp_path, out_of_time, repairs):  # noqa: F811
    """Each round costs the gate's whole time, and a gate that named no failure gives a builder
    nothing to mend: the card stops on the first run."""
    builder = _Mends()
    runner, box = _run(repo, tmp_path, Manifest(
        validate={"test": GATE}, repair_max_attempts=3),
        slow=(GATE,) if out_of_time else (), agent=builder)
    asked = []
    box.run, was = (lambda **kw: asked.append(kw["command"]) or was(**kw)), box.run

    ended = runner.run("#1")

    assert builder.repairs == repairs and ended.state is JobState.ON_HOLD, ended.note
    assert ended.stop.code == ("gate-out-of-time" if out_of_time else "gates-red")
    assert ended.hold_cause == ("project" if out_of_time else "code")
    if out_of_time:
        assert "`test` was stopped after 30 minutes (`timeouts.gate_minutes`" in ended.note
        assert ended.repair_attempts == 0 and "repair pass" not in ended.note
        assert len([c for c in asked if GATE in c]) == 1, "it ran again, or the base was asked"


def test_the_card_that_ran_out_of_time_goes_on_from_its_work_once_the_gate_has_more(
        repo, tmp_path):  # noqa: F811
    """What was built is on the card's branch at the stop, and the Resume starts from it: the gate
    is run again over that same work, and nothing is built a second time."""
    gate, found = "grep -q built work.txt", []

    def kept():
        return subprocess.check_output(["git", "rev-parse", "refs/heads/beeverforge/1"],
                                       cwd=tmp_path / "origin.git", text=True).strip()

    class _Finds(_Mends):
        def execute(self, *, workspace, **_):
            from beeverforge.adapters.agent.base import AgentRunResult

            there = workspace.path / "work.txt"
            found.append(there.read_text() if there.exists() else "")
            return (AgentRunResult(ok=True, summary="it is all there") if found[-1]
                    else self._writes(workspace, "built"))

    stopped, _ = _run(repo, tmp_path, Manifest(validate={"test": gate}), slow=(gate,),
                      agent=_Finds())
    ended = stopped.run("#1")
    built = kept()
    assert ended.stop.code == "gate-out-of-time" and ended.resume_handle, ended.note

    again, box = _run(repo, tmp_path / "again", Manifest(
        validate={"test": gate}, timeouts=Timeouts(gate_minutes=60)), agent=_Finds())
    done = again.run("#1", resume_handle=ended.resume_handle)

    assert done.state is JobState.PR_OPEN, done.note
    assert found == ["", "built\n"], "the second run did not start from what the first one built"
    assert box.waits[gate] == 3600
    assert kept() == built, "something was built a second time"


@pytest.mark.parametrize("beside", ["a failure", "a failure that was mended"])
def test_a_failure_beside_a_gate_out_of_time_is_still_repaired(
        repo, tmp_path, beside):  # noqa: F811
    """Only a card whose gates ALL named nothing stops at once: a failure another gate names is
    repaired as ever, and once it is gone, what is left out of time gets no pass of its own."""
    lint = GATE if beside == "a failure" else "test ! -f work.txt || grep -q mended work.txt"
    slow = "echo the whole suite"
    builder = _Mends()
    runner, _ = _run(repo, tmp_path, Manifest(
        validate={"test": slow, "lint": lint}, repair_max_attempts=3), slow=(slow,), agent=builder)

    ended = runner.run("#1")

    assert ended.state is JobState.ON_HOLD, ended.note
    assert builder.repairs == (3 if beside == "a failure" else 1)
    assert ended.stop.code == ("gates-red" if beside == "a failure" else "gate-out-of-time")


def test_a_list_of_tests_stopped_at_its_time_is_counted_and_named(
        repo, tmp_path, caplog):  # noqa: F811
    from beeverforge.policy.census import inventory_command

    manifest = Manifest(validate={"test": "true"}, test_inventory="echo a::b",
                        timeouts=CHANGED)
    assert inventory_command(manifest) == "echo a::b"
    runner, box = _run(repo, tmp_path, manifest, slow=("echo a::b",))

    assert runner._take_census(SimpleNamespace(path=tmp_path)) is None
    assert box.waits["echo a::b"] == 13 * 60
    assert limits.counted("shop") == {"project.inventory": 1}
    assert "`timeouts.inventory_minutes`" in caplog.text


class _NeverEnds:
    """A forge whose end-to-end run starts and does not end."""

    def __init__(self, starts: bool) -> None:
        self.starts, self.asked = starts, 0

    def latest_run(self, *, workflow):
        self.asked += 1
        new = self.starts and self.asked > 1
        return {"id": 2 if new else 1, "status": "in_progress", "url": "https://ci/2"}

    def dispatch_workflow(self, *, workflow, ref) -> None:
        pass


@pytest.mark.parametrize("starts, said", [(True, "its result: https://ci/2"),
                                          (False, "No run of it was seen to start")])
def test_an_end_to_end_run_past_its_time_is_where_it_runs(repo, tmp_path, monkeypatch, starts,  # noqa: F811
                                                          said):
    now = [0.0]
    monkeypatch.setattr(machine.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(machine.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    runner, _box = _run(repo, tmp_path, Manifest(validate={"test": "true"}, e2e_workflow="e2e.yml",
                                                 timeouts={"e2e_minutes": 2}),
                        forge=_NeverEnds(starts))
    note = runner._run_e2e_check(_ticket(), None).note

    assert "did not finish within 2 minutes (`timeouts.e2e_minutes`" in note and said in note
    assert 120 <= now[0] < 150


def test_the_proof_of_a_box_gives_a_preparation_and_a_gate_the_projects_times():
    from beeverforge.box_prove import prove
    from tests.test_box_prove_gives_each_gate_the_job_limit import _probes

    def waits(**kw) -> dict:
        seen = {}
        proof = prove("acme", "mycorp/ci:1", _probes(
            run_gate=lambda cmd, timeout, _line: seen.setdefault(cmd, timeout) and (0, ""), **kw))
        assert proof.ok, [f.message for f in proof.findings if not f.ok]
        return seen

    assert "pip install -q pytest" not in waits(), "the box's own limit is the default"
    asked = waits(timeouts=lambda: Timeouts(**CHANGED))
    assert asked["pip install -q pytest"] == 61 * 60 and asked["ruff check"] == 62 * 60


# ── a deploy of the promotion chain ─────────────────────────────────────────────────────────────

def _look(deploys, *, waited, most=120):
    runner, clock = _promotion(deploys, _CHAIN, ["staging", "prod"], window=None)
    runner.manifest = runner.manifest.model_copy(update={
        "timeouts": Timeouts(promotion_minutes=most)})
    runner.waited = waited
    return runner, clock


def test_a_deploy_that_still_runs_is_held_by_nobody_while_the_projects_time_lasts():
    runner, clock = _look(_Deploys(staging=["pending"]), waited=0)
    seen = runner.promote("#7")

    assert seen.stage_pending == "staging" and seen.state is not JobState.ON_HOLD
    assert JobState.ON_HOLD not in [h.state for h in seen.handed_back]
    assert sum(clock.slept) == 20 * 60, "the box waits what a box can"
    [told] = runner.tracker.comments
    assert "still runs after 20 min" in told and "120 min in all" in told

    later, clock = _look(_Deploys(staging=["pending"]), waited=30)
    again = later.promote("#7")
    assert again.stage_pending == "staging" and clock.slept == [], "a look again reads once"
    assert later.tracker.comments == [] and again.handed_back == [], "said and handed back twice"


def test_at_the_projects_time_it_is_held_with_the_limit_and_what_gives_it_more():
    runner, _clock = _look(_Deploys(staging=["pending"]), waited=120)
    held = runner.promote("#7")

    assert held.state is JobState.ON_HOLD and not held.stage_pending
    [told] = runner.tracker.comments
    assert "after 120 min" in told and "timeouts.promotion_minutes" in told and "merged" in told


@pytest.mark.parametrize("waited, most, slept", [(None, 120, 20), (0, 5, 5)])
def test_one_that_is_looked_at_once_or_has_little_time_is_held_at_once(waited, most, slept):
    runner, clock = _look(_Deploys(staging=["pending"]), waited=waited, most=most)

    assert runner.promote("#7").state is JobState.ON_HOLD
    assert sum(clock.slept) == slept * 60
    assert f"after {slept} min" in runner.tracker.comments[0]


def test_a_release_looked_at_again_is_not_approved_nor_tagged_twice(monkeypatch):
    from tests.test_a_manifest_that_would_announce_early_is_refused import _Forge

    tags = []
    monkeypatch.setattr(_Forge, "create_tag", lambda self, *, tag, ref: tags.append(tag))
    runner, _clock = _look(_Deploys(staging=["success"], prod=["pending"]), waited=0)
    assert runner.release_prod("#7", version="1", approver="alice").stage_pending == "prod"
    again, _clock = _look(_Deploys(staging=["success"], prod=["success"]), waited=40)
    done = again.release_prod("#7", version="1", approver="alice")

    assert done.state is JobState.DONE and again.tracker.comments == []
    assert tags == ["v1"]


def test_each_look_is_a_task_of_its_own_and_is_told_how_long_was_waited(monkeypatch):
    launched = []
    monkeypatch.setattr(acts, "installed_box_traits", lambda kind: SimpleNamespace(remote=True))
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(
        get=lambda name: SimpleNamespace(tracker=SimpleNamespace(options={}, kind="x"),
                                         forge=None)))
    monkeypatch.setattr(acts, "_ref_repo", lambda project, issue: ("", issue))
    monkeypatch.setattr(acts, "_remote_launch",
                        lambda p, s, box, **kw: launched.append((kw["variant"], kw["extra_env"])))
    for waited in (None, 0, 30):
        acts._run_promotion("p", "1", "staging", acts._waited(
            PromoteInput(project="p", issue="1", waited=waited)), "run", sandbox="far")

    assert [variant for variant, _env in launched] == ["-staging", "-staging", "-staging-30"]
    assert [env_.get("BEEVERFORGE_PROMOTION_WAITED") for _v, env_ in launched] == [None, "0", "30"]


@pytest.mark.parametrize("told, waited", [("", None), ("0", 0), ("30", 30)])
def test_the_box_hears_it(monkeypatch, told, waited):
    from beeverforge.runtime import boxed_job

    runner = SimpleNamespace(waited="unset", promote=lambda ref: ref)
    monkeypatch.setattr(boxed_job, "_register", lambda *a: None)
    monkeypatch.setattr("beeverforge.factory.build_promotion_runner", lambda *a: runner)
    monkeypatch.setenv("BEEVERFORGE_PROMOTION_WAITED", told)
    boxed_job.run_promotion(SimpleNamespace(issue="7"), "staging", workdir=None, token=None)

    assert runner.waited == waited


LOOKS: list[int | None] = []
#: how many looks at each step of the chain find its deploy running
RUNNING = {"staging": 0, "release": 0}


def _a_look(kind: str, inp, ended: JobState) -> RunResult:
    LOOKS.append(inp.waited)
    RUNNING[kind] -= 1
    if RUNNING[kind] >= 0:
        return RunResult(ticket_id=inp.issue, state=JobState.STAGING_VERIFYING, stage_pending=kind)
    return RunResult(ticket_id=inp.issue, state=ended)


@activity.defn(name="promote_staging")
async def _stages(inp: PromoteInput) -> RunResult:
    return _a_look("staging", inp, JobState.AWAITING_PROD_APPROVAL)


@activity.defn(name="release_prod")
async def _releases(inp: ReleaseInput) -> RunResult:
    return _a_look("release", inp, JobState.DONE)


@pytest.mark.owns_its_engine
async def test_the_job_looks_again_until_the_deploy_ends_and_the_next_cards_do_not_wait(env):  # noqa: F811
    LOOKS.clear()
    RUNNING.update(staging=3, release=1)
    mocks = [m for m in jobs.MOCKS if m not in (jobs.mock_promote_staging, jobs.mock_release_prod)]
    async with Worker(env.client, task_queue=jobs.TQ, workflows=jobs.JOB_FLOWS,
                      activities=[*mocks, _stages, _releases]):
        job = await jobs._start(env.client, JobParams(project="p", issue="10", promote=True))
        for _ in range(jobs._POLL_TRIES):       # the first look found the deploy running
            if LOOKS:
                break
            await asyncio.sleep(jobs._POLL_SLEEP)
        await env.sleep(5 * 60)
        assert LOOKS == [0] and (await job.query(wf.JobWorkflow.place))["place"] == "waiting"
        await env.sleep(40 * 60)
        for _ in range(jobs._POLL_TRIES):
            if await job.query(wf.JobWorkflow.awaiting_approval):
                break
            await asyncio.sleep(jobs._POLL_SLEEP)
        await jobs.approve_prod(job, "1.2.0", "alice", "ship it")
        result = await job.result()

    assert result.state == JobState.DONE
    assert LOOKS == [0, 10, 20, 30, 0, 10], "each step of the chain is looked at until it ends"
