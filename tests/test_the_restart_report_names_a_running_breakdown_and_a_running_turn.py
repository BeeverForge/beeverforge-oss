"""The restart report names a requirement being broken down and a conversation turn being answered,
each with whether a restart is safe for it and why.

THE DEFECT. `beeverforge poller status` and the pause said "in flight: nothing" while a requirement
was being broken down into cards, and while the product role was answering a person. Both run on
the worker as activities of their own workflows, so neither is in the job list, and an install made
on that word restarted the worker under them: the breakdown ended, and the person was told it did
not finish.

WHAT EACH ONE DOES ON A RESTART, read from the code and proven on the engine below:

- a BREAKDOWN is run again by its workflow ONLY WHERE THE WORKFLOW DOES (`io.BREAKDOWN_RE_RUNS`):
  there the round starts over, up to that many more times, and what it already filed is found, not
  filed twice, so a restart is safe at the price of the time already spent; where it does not, a
  restart ends the breakdown and the report says NOT safe. It is read from the tree it runs in;
- a CONVERSATION TURN is run again once (`conversation.TURN_RETRY`): the person's words are in the
  conversation's history, and the new worker answers. Safe for the message, at the price of the
  time already spent; a second restart under the second try ends it with the apology, and a turn
  that is a yes which had already written finds the proposal gone and says so.

What is pinned:

- the lines, parseable: `in flight: nothing` only when no job, no breakdown and no turn runs, and
  an unread list is UNKNOWN, never nothing;
- the floor's read of each, and an engine that does not answer is unread, not empty;
- on the engine, the real workflow: the report names a breakdown while it runs and not after it
  ended; a turn, with a restart in the middle, is run again and answers;
- the pause names them too, and does not say "Nothing is in flight" over them.
"""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker
from typer.testing import CliRunner

from beeverforge.floor.ladder import FloorInputs
from beeverforge.runtime.temporal import io
from beeverforge.runtime.temporal.io import (
    ProductBreakdownInput,
    breakdown_workflow_id,
)

IN_FLIGHT = re.compile(r"^in flight: (.*)$", re.MULTILINE)
BREAKING = re.compile(r"^breaking down: (\d+) requirement\(s\)$", re.MULTILINE)
ANSWERING = re.compile(r"^answering: (\d+) conversation turn\(s\)$", re.MULTILINE)

JOB = {"project": "routing", "issue": "210", "status": "running", "state": "coding",
       "attention": False}
BREAKDOWN = {"workflow_id": "beeverforge-product-breakdown-routing-7", "project": "routing",
             "number": 7, "since": "2026-12-17T10:02:11+00:00"}
TURN = {"workflow_id": "po-routing-sala", "since": "2026-12-17T10:03:00+00:00", "attempt": 1}


def _said(capsys, jobs=(), watches=(), breakdowns=(), turns=(), **kw) -> str:
    from beeverforge.cli import _say_flight

    _say_flight(list(jobs) if jobs is not None else None, watches, breakdowns, turns, **kw)
    return capsys.readouterr().out


# ── 1. the lines ─────────────────────────────────────────────────────────────────────────────────

def test_a_requirement_being_broken_down_is_in_flight_and_a_restart_is_safe_for_it(
        capsys, monkeypatch):
    monkeypatch.setattr(io, "BREAKDOWN_RE_RUNS", 3, raising=False)
    out = _said(capsys, breakdowns=[BREAKDOWN])

    assert IN_FLIGHT.search(out).group(1) != "nothing", out
    assert BREAKING.search(out).group(1) == "1", out
    [line] = [x for x in out.splitlines() if "routing REQ-7" in x]
    assert "breaking down since 2026-12-17T10:02:11+00:00" in line, line
    assert "restart: safe" in line, line
    assert "up to 3 more times" in line, line
    assert "not filed twice" in line and "time already spent" in line, line


def test_where_the_workflow_does_not_run_a_round_again_a_restart_is_said_not_safe(
        capsys, monkeypatch):
    """The sentence is read from the tree it runs in: with no bound a restart ends the breakdown."""
    monkeypatch.delattr(io, "BREAKDOWN_RE_RUNS", raising=False)
    out = _said(capsys, breakdowns=[BREAKDOWN])

    [line] = [x for x in out.splitlines() if "routing REQ-7" in x]
    assert "restart: NOT safe" in line and "ask again" in line, line
    assert "run again" not in line and "more times" not in line, line
    assert BREAKING.search(out).group(1) == "1", out


def test_a_conversation_turn_being_answered_is_in_flight_and_a_restart_is_safe_for_the_message(
        capsys):
    out = _said(capsys, turns=[TURN])

    assert IN_FLIGHT.search(out).group(1) != "nothing", out
    assert ANSWERING.search(out).group(1) == "1", out
    [line] = [x for x in out.splitlines() if "po-routing-sala" in x]
    assert "turn running since 2026-12-17T10:03:00+00:00" in line, line
    assert "restart: safe for the message" in line and "run again once" in line, line
    assert "second restart" in line and "apology" in line, line


def test_a_turn_already_on_its_second_try_is_said_not_safe(capsys):
    """A restart now cuts the last try: the turn ends with the apology, so it is NOT safe."""
    out = _said(capsys, turns=[{**TURN, "attempt": 2}])

    [line] = [x for x in out.splitlines() if "po-routing-sala" in x]
    assert "attempt 2" in line and "restart: NOT safe" in line, line


def test_nothing_is_in_flight_only_when_no_job_no_breakdown_and_no_turn_runs(capsys):
    out = _said(capsys)

    assert IN_FLIGHT.search(out).group(1) == "nothing", out
    assert BREAKING.search(out).group(1) == "0" and ANSWERING.search(out).group(1) == "0", out


def test_a_job_and_a_breakdown_are_counted_together_on_the_one_line(capsys):
    out = _said(capsys, jobs=[JOB], breakdowns=[BREAKDOWN], turns=[TURN])

    assert IN_FLIGHT.search(out).group(1) == "1 job(s), 1 breakdown(s), 1 turn(s)", out
    [job] = [x for x in out.splitlines() if "routing #210" in x]
    assert "restart: NOT safe" in job, job


def test_a_card_that_waits_for_the_main_line_is_said_safe_until_its_work_is_run_on_it(capsys):
    """#1627: it sleeps on the engine's clock until that line moves, and only then is there a build
    to cut off."""
    waits = {**JOB, "issue": "4", "state": "merging",
             "action": {"kind": "merge_wait", "auto": True, "waits_for_main": True}}
    runs = {**waits, "issue": "5", "action": {**waits["action"], "working": True}}
    merges = {**waits, "issue": "6", "action": {"kind": "merge_wait", "auto": True}}
    asks = {**JOB, "issue": "7", "state": "awaiting_your_merge", "attention": True}
    out = _said(capsys, jobs=[waits, runs, merges, asks])
    line = {ref: next(x for x in out.splitlines() if f"routing #{ref} " in x)
            for ref in ("4", "5", "6", "7")}

    assert "restart: safe" in line["4"] and "main line" in line["4"], line["4"]
    assert "restart: NOT safe" in line["5"], line["5"]
    assert "restart: NOT safe" in line["6"], line["6"]
    assert "restart: safe" in line["7"] and "a person" in line["7"], line["7"]


def test_an_unread_list_of_breakdowns_or_turns_is_unknown_never_nothing(capsys):
    out = _said(capsys, breakdowns=None, turns=None)

    assert IN_FLIGHT.search(out).group(1) != "nothing", out
    assert "breaking down: UNKNOWN" in out and "answering: UNKNOWN" in out, out
    assert BREAKING.search(out) is None and ANSWERING.search(out) is None, out


def test_a_caller_that_did_not_ask_for_them_prints_nothing_about_them(capsys):
    from beeverforge.cli import _say_flight

    _say_flight([], [])
    out = capsys.readouterr().out

    assert IN_FLIGHT.search(out).group(1) == "nothing" and "breaking down" not in out, out


def test_the_status_command_asks_for_them_and_says_them(monkeypatch):
    from beeverforge.cli import app
    from beeverforge.floor import reading as floor

    asked: list[tuple] = []

    async def gather(client=None, *, want=(), **_kw):
        asked.append(tuple(want))
        return FloorInputs(intake={"known": True, "on": True, "note": ""}, jobs=[], watches=[],
                           breakdowns=[BREAKDOWN], turns=[TURN], other=[
                               {"workflow_id": "w", "activity": "onboard_product", "since": "t",
                                "attempt": 1, "safe": False, "why": "y"}])

    monkeypatch.setattr(floor, "gather", gather)
    monkeypatch.setattr("beeverforge.runtime.host.the_client", lambda: True)

    out = CliRunner().invoke(app, ["poller", "status"]).output

    assert asked and {"breakdowns", "turns", "other"} <= set(asked[0]), asked
    assert IN_FLIGHT.search(out).group(1) == "1 breakdown(s), 1 turn(s), 1 other task(s)", out
    assert "onboard_product" in out, out
    assert "routing REQ-7" in out and "po-routing-sala" in out, out


def _pause(monkeypatch, **flight):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor
    from beeverforge.floor import reading as floor
    from beeverforge.runtime.temporal import schedule

    async def gather(client=None, *, want=(), **_kw):
        return FloorInputs(jobs=[], watches=[], **{"other": [], **flight})

    async def hold_poller(*, on, note):
        return {"changed": True, "was_on": True, "note": note}

    monkeypatch.setattr(floor, "gather", gather)
    monkeypatch.setattr(schedule, "hold_poller", hold_poller)
    monkeypatch.setattr("beeverforge.runtime.host.the_client", lambda: True)
    return asyncio.run(catalog._poller_hold(on=False, by=Actor(id="rob"), note="rolling"))


def test_the_pause_says_a_restart_ends_a_breakdown_where_the_workflow_does_not_run_it_again(
        monkeypatch):
    monkeypatch.delattr(io, "BREAKDOWN_RE_RUNS", raising=False)
    out = _pause(monkeypatch, breakdowns=[BREAKDOWN], turns=[])

    assert "1 requirement(s) being broken down" in out.message, out.message
    assert "NOT safe" in out.message and "ask again" in out.message, out.message
    assert "run again by itself" not in out.message, out.message


def test_the_pause_does_not_say_nothing_is_in_flight_over_a_breakdown_and_a_turn(monkeypatch):
    monkeypatch.setattr(io, "BREAKDOWN_RE_RUNS", 3, raising=False)
    out = _pause(monkeypatch, breakdowns=[BREAKDOWN], turns=[TURN])

    assert out.ok, out.message
    assert "Nothing is in flight" not in out.message, out.message
    assert "1 requirement(s) being broken down" in out.message, out.message
    assert "1 conversation turn(s)" in out.message and "run again" in out.message, out.message
    assert out.data["breaking_down"] == [BREAKDOWN] and out.data["answering"] == [TURN], out.data


@pytest.mark.parametrize("safe", (False, True))
def test_the_pause_names_the_other_work_a_restart_ends_and_hands_over_all_of_it(monkeypatch, safe):
    row = {"workflow_id": "w", "activity": "onboard_product", "since": "t", "attempt": 1,
           "safe": safe, "why": "its only try"}
    out = _pause(monkeypatch, breakdowns=[], turns=[], other=[row])

    assert ("1 other task(s) are running that a restart ends" in out.message) is not safe
    assert ("onboard_product (its only try)" in out.message) is not safe, out.message
    assert out.data["other_work"] == [row]


def test_the_pause_says_other_work_it_could_not_read_is_unknown(monkeypatch):
    out = _pause(monkeypatch, breakdowns=[], turns=[], other=None)

    assert "Nothing is in flight" not in out.message, out.message
    assert "do not roll the deployment until it can" in out.message and out.data["other_work"] is None


def test_the_pause_says_a_turn_on_its_second_try_is_not_safe_as_the_status_does(monkeypatch):
    second = {**TURN, "workflow_id": "po-routing-bia", "attempt": 2}
    out = _pause(monkeypatch, breakdowns=[], turns=[TURN, second])

    assert "2 conversation turn(s) being answered" in out.message, out.message
    assert "NOT safe for 1 of them" in out.message and "second try" in out.message, out.message
    assert out.data["answering"] == [TURN, second], out.data


def test_the_pause_says_a_turn_on_its_first_try_is_safe_for_the_message(monkeypatch):
    out = _pause(monkeypatch, breakdowns=[], turns=[TURN])

    assert "NOT safe" not in out.message, out.message
    assert "A restart is safe for the message" in out.message, out.message


def test_the_pause_says_nothing_is_in_flight_when_all_three_were_read_and_are_empty(monkeypatch):
    out = _pause(monkeypatch, breakdowns=[], turns=[])

    assert "Nothing is in flight" in out.message, out.message


def test_the_pause_says_when_it_could_not_read_them(monkeypatch):
    out = _pause(monkeypatch, breakdowns=None, turns=None)

    assert "Nothing is in flight" not in out.message, out.message
    assert "could not be read" in out.message, out.message
    assert out.data["breaking_down"] is None and out.data["answering"] is None, out.data


# ── 2. the floor's read ──────────────────────────────────────────────────────────────────────────

class _Listing:
    """An engine whose visibility list answers `wfs` per workflow type, and describes them — or
    raises, as one that is down does."""

    def __init__(self, wfs=None, *, pending=None, raises: Exception | None = None) -> None:
        self.wfs, self.pending, self.raises, self.asked = wfs or {}, pending or {}, raises, []

    def list_workflows(self, query: str):
        self.asked.append(query)

        async def listed():
            if self.raises is not None:
                raise self.raises
            for kind, found in self.wfs.items():
                if f'"{kind}"' in query:
                    for wf in found:
                        yield wf

        return listed()

    def get_workflow_handle(self, wf_id, **_kw):
        outer = self

        class _Handle:
            async def describe(self):
                if outer.raises is not None:
                    raise outer.raises
                return SimpleNamespace(raw_description=SimpleNamespace(
                    pending_activities=outer.pending.get(wf_id, [])))

        return _Handle()


def _pending(name: str, attempt: int, started: datetime):
    return SimpleNamespace(
        activity_type=SimpleNamespace(name=name), attempt=attempt,
        last_started_time=SimpleNamespace(ToDatetime=lambda tzinfo=None: started.replace(
            tzinfo=tzinfo)),
        scheduled_time=SimpleNamespace(ToDatetime=lambda tzinfo=None: started.replace(
            tzinfo=tzinfo)))


async def test_the_floor_reads_the_breakdowns_by_their_ids(monkeypatch):
    from beeverforge.floor import reading as floor
    from beeverforge.runtime.temporal import view

    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    monkeypatch.setattr(view, "_registered_projects", lambda: ["routing", "demo-api"])
    since = datetime(2026, 12, 17, 10, 2, 11, tzinfo=UTC)
    engine = _Listing({"ProductBreakdownWorkflow": [
        SimpleNamespace(id="beeverforge-product-breakdown-demo-api-12", start_time=since),
        SimpleNamespace(id="openfactory-product-breakdown-routing-7", start_time=since)]})

    got = await floor.gather(engine, want=("breakdowns",))

    assert got.breakdowns == [
        {"workflow_id": "beeverforge-product-breakdown-demo-api-12", "project": "demo-api",
         "number": 12, "since": since.isoformat()},
        {"workflow_id": "openfactory-product-breakdown-routing-7", "project": "routing",
         "number": 7, "since": since.isoformat()}], got.breakdowns
    assert 'ExecutionStatus = "Running"' in engine.asked[0], engine.asked


async def test_the_floor_reads_only_the_conversations_whose_turn_is_running(monkeypatch):
    from beeverforge.floor import reading as floor

    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    at = datetime(2026, 12, 17, 10, 3, 0)
    engine = _Listing(
        {"ConversationWorkflow": [SimpleNamespace(id="po-a-quiet"), SimpleNamespace(id="po-a-busy"),
                                  SimpleNamespace(id="po-a-retried"),
                                  SimpleNamespace(id="po-a-listening")]},
        pending={"po-a-listening": [_pending("conversation_overheard", 1, at)],
                 "po-a-busy": [_pending("conversation_turn", 1, at),
                               _pending("conversation_overheard", 1, at)],
                 "po-a-retried": [_pending("conversation_turn", 2, at)]})

    got = await floor.gather(engine, want=("turns",))

    assert got.turns == [
        {"workflow_id": "po-a-busy", "since": "2026-12-17T10:03:00+00:00", "attempt": 1},
        {"workflow_id": "po-a-retried", "since": "2026-12-17T10:03:00+00:00", "attempt": 2}], \
        got.turns


class _SlowToDescribe(_Listing):
    """An engine that answers at once and takes `each` seconds over every describe, counting how
    many it is asked together."""

    def __init__(self, n: int, *, each: float) -> None:
        super().__init__({"ConversationWorkflow": [SimpleNamespace(id=f"po-{i}") for i in range(n)]})
        self.each, self.together, self.most = each, 0, 0

    def get_workflow_handle(self, wf_id, **_kw):
        outer = self

        class _Handle:
            async def describe(self):
                outer.together += 1
                outer.most = max(outer.most, outer.together)
                try:
                    await asyncio.sleep(outer.each)
                finally:
                    outer.together -= 1
                return SimpleNamespace(raw_description=SimpleNamespace(pending_activities=[]))

        return _Handle()


async def test_describes_that_run_out_of_time_leave_the_turns_unread_and_the_engine_answering(
        monkeypatch):
    """ONE DESCRIBE PER RUNNING CONVERSATION IS THIS READ'S OWN COST. Out of its time, the turns are
    unread — and the engine is NOT remembered as silent, which would make every other read of the
    floor fail fast for a window because an operator asked for the status."""
    from beeverforge.floor import reading as floor
    from beeverforge.runtime.temporal import view

    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    monkeypatch.setattr(view, "_TURNS_SECONDS", 0.05)
    monkeypatch.setattr(view, "_SILENT_UNTIL", 0.0)
    engine = _SlowToDescribe(3, each=5.0)

    with pytest.raises(view.EngineUnreachable, match="3 running conversations"):
        await view.list_turns(engine)
    assert view.unreachable_for() == 0.0, "a slow fan-out was remembered as a silent engine"

    got = await floor.gather(engine, want=("turns", "breakdowns"))
    assert got.turns is None, "turns that could not be read were said as none"
    assert got.breakdowns == [], "the read after it did not ask the engine"


async def test_many_conversations_are_described_a_bounded_number_together(monkeypatch):
    from beeverforge.runtime.temporal import view

    monkeypatch.setattr(view, "_SILENT_UNTIL", 0.0)
    engine = _SlowToDescribe(100, each=0.01)

    assert await view.list_turns(engine) == []
    assert 1 < engine.most <= view._DESCRIBED_TOGETHER, engine.most


async def test_lists_the_engine_did_not_give_are_unread_not_empty(monkeypatch):
    from beeverforge.floor import reading as floor

    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")

    got = await floor.gather(_Listing(raises=RuntimeError("visibility is down")),
                             want=("breakdowns", "turns"))

    assert got.breakdowns is None and got.turns is None


# ── 3. on the engine, a restart in the middle ────────────────────────────────────────────────────

TQ = "test-the-restart-report-names-what-runs"
STARTED = {"event": None}


@activity.defn(name="product_role_break_down")
async def _a_round(inp: ProductBreakdownInput) -> list[dict]:
    STARTED["event"].set()
    await asyncio.sleep(3600)              # the round is still running when the report is read
    return []


@activity.defn(name="product_breakdown_did_not_finish")
async def _told(inp: ProductBreakdownInput) -> bool:
    return True


class _Visible:
    """The engine's client, with the visibility list the test server does not implement answered
    from the workflows this test started, each described by the engine as it is listed."""

    def __init__(self, client, started: dict[str, str]) -> None:
        self._client, self._started = client, started

    def __getattr__(self, name):
        return getattr(self._client, name)

    def list_workflows(self, query: str):
        async def listed():
            for wf_id, kind in self._started.items():
                if f'"{kind}"' not in query:
                    continue
                described = await self._client.get_workflow_handle(wf_id).describe()
                if ('ExecutionStatus = "Running"' in query
                        and described.status != WorkflowExecutionStatus.RUNNING):
                    continue
                yield described

        return listed()


@pytest.fixture
async def env(monkeypatch):
    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    STARTED["event"] = asyncio.Event()
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.mark.owns_its_engine
async def test_a_breakdown_the_engine_runs_is_named_and_is_gone_from_the_report_when_it_ends(
        env, monkeypatch, capsys):
    from beeverforge.cli import _say_flight
    from beeverforge.floor import reading as floor
    from beeverforge.runtime.temporal import view
    from beeverforge.runtime.temporal.workflow import ProductBreakdownWorkflow

    monkeypatch.setattr(view, "_registered_projects", lambda: ["routing"])
    wf_id = breakdown_workflow_id("routing", 7)
    async with Worker(env.client, task_queue=TQ, workflows=[ProductBreakdownWorkflow],
                      activities=[_a_round, _told], workflow_runner=UnsandboxedWorkflowRunner(),
                      graceful_shutdown_timeout=timedelta(0)):
        handle = await env.client.start_workflow(
            ProductBreakdownWorkflow.run,
            ProductBreakdownInput(project="routing", number=7, actor="bia", asked_for=True,
                                  conversation="C1", room="R1"),
            id=wf_id, task_queue=TQ)
        await asyncio.wait_for(STARTED["event"].wait(), timeout=20)
        visible = _Visible(env.client, {wf_id: "ProductBreakdownWorkflow"})
        got = await floor.gather(visible, want=("jobs", "breakdowns"))
        _say_flight([], [], got.breakdowns, [])
        said = capsys.readouterr().out
        await handle.terminate("the test is over")

    assert BREAKING.search(said).group(1) == "1" and "routing REQ-7" in said, said
    _say_flight([], [], await _after(visible), [])
    assert BREAKING.search(capsys.readouterr().out).group(1) == "0"


async def _after(visible):
    from beeverforge.floor import reading as floor

    return (await floor.gather(visible, want=("breakdowns",))).breakdowns


# ── 4. a conversation turn, on the engine: what a restart really does to it ─────────────────────

@pytest.fixture
def registry(monkeypatch, tmp_path):
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project
    from beeverforge.registry import ProjectRegistry

    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    books = Project(name="books", repo_path="/work/books", language="en",
                    product=ProductConfig(docs_repo="acme/books-docs", admins=["U0ADMIN"],
                                          agent_name="Nina"))
    ProjectRegistry(path).add(books)
    return books


class _TurnOnAWorkerThatGoesAway:
    """The engine's turn behind the REAL `conversation_turn` activity: the first run is on the
    worker that is shut down and never answers; the next answers."""

    def __init__(self) -> None:
        self.runs: list[int] = []
        self.began = asyncio.Event()
        self.loop = asyncio.get_running_loop()

    def __call__(self, project, inp, *, abandoned=None, again=False, **_kw):
        from beeverforge.product.engine import Reply

        self.runs.append(1 if not again else 2)
        if len(self.runs) == 1:
            self.loop.call_soon_threadsafe(self.began.set)
            abandoned.wait(60)               # the worker is shut down under it
            raise RuntimeError("the worker went away")
        return [Reply(text=f"answer to: {inp.text}", addressed_to=inp.speaker,
                      in_reply_to=inp.id, conversation=inp.conversation)]


@pytest.mark.owns_its_engine
async def test_a_turn_the_report_named_is_run_again_on_the_new_worker_and_answers_once(
        env, registry, monkeypatch, capsys):
    """WHAT A RESTART DOES TO A TURN, measured: the message is a signal in the conversation's
    history, so nothing a person said is lost; the activity is run again (attempt 2) by the worker
    that replaces the one that went away, and the person gets ONE answer. The report said so."""
    from beeverforge.cli import _say_flight
    from beeverforge.floor import reading as floor
    from beeverforge.product import door
    from beeverforge.product.engine import Message
    from beeverforge.runtime.temporal import TASK_QUEUE
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.activities import conversation_report, conversation_turn
    from beeverforge.runtime.temporal.conversation import ConversationWorkflow

    turn = _TurnOnAWorkerThatGoesAway()
    monkeypatch.setattr(acts, "_conversation_turn", turn)
    settings = door.Settings(debounce_seconds=0.1, bound_seconds=600.0)

    def worker(**kw):
        return Worker(env.client, task_queue=TASK_QUEUE, workflows=[ConversationWorkflow],
                      activities=[conversation_turn, conversation_report],
                      max_cached_workflows=0, **kw)

    async with worker(graceful_shutdown_timeout=timedelta(0)):
        ack = await door.receive(
            Message(project="books", conversation="room", speaker="U0ANA", text="what is open?",
                    via="panel", mentions_role=True),
            project=registry, client=env.client, settings=settings)
        await asyncio.wait_for(turn.began.wait(), timeout=20)
        visible = _Visible(env.client, {ack.workflow_id: "ConversationWorkflow"})
        got = await floor.gather(visible, want=("turns",))
        _say_flight([], [], [], got.turns)
        said = capsys.readouterr().out
    # THE RESTART: the worker the report spoke of is gone

    assert ANSWERING.search(said).group(1) == "1", said
    assert "restart: safe for the message" in said, said
    assert [t["attempt"] for t in got.turns] == [1], got.turns

    async with worker():
        replies = await door.wait(ack, client=env.client, bound=30)

    assert [r.text for r in replies] == ["answer to: what is open?"], replies
    assert turn.runs == [1, 2], f"the turn was not run again exactly once: {turn.runs}"
