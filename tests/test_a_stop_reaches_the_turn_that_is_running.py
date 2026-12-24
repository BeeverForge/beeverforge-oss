"""STOP reaches the turn that is running, through the conversation, and the queue moves on (
#1016); and what the turn writes reaches the conversation while it writes (#1030).

WHAT IS PROVEN, on Temporal's own test server with the REAL `conversation_turn` activity and the
real workflow, with only the engine's turn behind the activity replaced:

  · the text a turn is writing reaches the conversation's presence while the turn runs, once per
    change, and goes with the answer;
  · `door.stop` ends the running turn of the conversation: the activity is told within a moment
    (not at its next heartbeat), the turn answers as stopped, and the answer is published as any
    answer is;
  · a message sent while the role was answering is queued, not lost — and when the person presses
    Stop it starts at once;
  · only the person whose message is being answered, or an admin, may stop it — anybody else is
    refused, and the turn goes on;
  · a stop with nothing to stop says so;
  · an activity that is CANCELLED — a worker shutting down, a workflow giving up — ends the
    harness too, and a stop that arrives while the turn waits for its slot answers as stopped
    instead of being retried.
"""

from __future__ import annotations

import asyncio
import threading
import time

import pytest
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product import door, engine_words, stop, voice
from beeverforge.product.engine import Message, Reply
from beeverforge.product.key import product_key
from beeverforge.runtime.temporal import TASK_QUEUE
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.activities import conversation_report, conversation_turn
from beeverforge.runtime.temporal.conversation import ConversationWorkflow
from tests.what_the_engine_holds import said_back

LANG, AGENT = "pt-BR", "Nina"
ANA, BRUNO, ADMIN = "U0ANA", "U0BRUNO", "U0ADMIN"
QUICK = door.Settings(debounce_seconds=0.1, bound_seconds=30.0)

pytestmark = pytest.mark.owns_its_engine


def _project() -> Project:
    return Project(name="books", repo_path="/work/books", language=LANG,
                   product=ProductConfig(docs_repo="acme/books-docs", admins=[ADMIN],
                                         agent_name=AGENT))


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.fixture
def registry(monkeypatch, tmp_path) -> Project:
    from beeverforge.registry import ProjectRegistry

    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    books = _project()
    ProjectRegistry(path).add(books)
    return books


class _Turn:
    """The engine's turn behind the real activity: it writes a few words, tells them, and — for a
    text a test marked as slow — goes on until it is stopped, as the real turn does when its
    harness is killed. Called on the activity's thread with the activity's own sinks."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.stopped: list[str] = []
        self.release = threading.Event()

    def __call__(self, project, inp, *, abandoned=None, progress=None, again=False,
                 partial=None, halt=None):
        self.started.append(inp.text)
        if partial is not None:
            partial("Podemos ")
            time.sleep(0.2)
            partial("Podemos exportar")
        if inp.text.startswith("lenta"):
            # BOUNDED, so a stop that is never heard fails the test rather than hanging it
            until = time.monotonic() + 12
            while (not (halt is not None and halt.requested) and not self.release.is_set()
                   and time.monotonic() < until):
                time.sleep(0.02)
            if halt is not None and halt.requested:
                self.stopped.append(inp.text)
                return [Reply(text=voice.stopped(language=LANG), addressed_to=inp.speaker,
                              in_reply_to=inp.id, conversation=inp.conversation)]
        return [Reply(text=f"resposta a: {inp.text}", addressed_to=inp.speaker,
                      in_reply_to=inp.id, conversation=inp.conversation)]


async def _say(env, registry, text, *, speaker=ANA, id=None):
    return await door.receive(
        Message(**({"id": id} if id else {}), project="books", conversation="sala",
                speaker=speaker, text=text, via="panel", mentions_role=True),
        project=registry, client=env.client, settings=QUICK)


async def _until(handle, wanted, *, within: float = 15.0) -> dict:
    deadline = time.monotonic() + within
    while True:
        got = engine_words.open_watched(await handle.query("watch", 0), product_key(_project()),
                                        "sala")
        if wanted(got):
            return got
        if time.monotonic() > deadline:
            raise AssertionError(f"waited {within}s; saw {got['presence']}")
        await asyncio.sleep(0.05)


def _worker(env):
    return Worker(env.client, task_queue=TASK_QUEUE, workflows=[ConversationWorkflow],
                  activities=[conversation_turn, conversation_report])


async def test_the_text_the_turn_writes_reaches_the_presence_and_goes_with_the_answer(
        env, registry, monkeypatch):
    turn = _Turn()
    monkeypatch.setattr(acts, "_conversation_turn", turn)
    async with _worker(env):
        ack = await _say(env, registry, "lenta, a primeira")
        handle = env.client.get_workflow_handle(ack.workflow_id)
        got = await _until(handle, lambda g: (g["presence"].get("partial") or {})
                           .get("text") == "Podemos exportar")
        partial = got["presence"]["partial"]
        assert partial["turn"] == ack.id and partial["n"] >= 1
        turn.release.set()
        done = await _until(handle, lambda g: g["presence"]["working"] == 0)
        assert not done["presence"].get("partial"), "the partial outlived the answer"
        stands = await handle.query("where", ack.id)
        assert said_back(ack.product, "sala", stands["replies"]) == ["resposta a: lenta, a primeira"]


async def test_stop_ends_the_running_turn_and_the_queued_message_starts_at_once(
        env, registry, monkeypatch):
    turn = _Turn()
    monkeypatch.setattr(acts, "_conversation_turn", turn)
    async with _worker(env):
        first = await _say(env, registry, "lenta, a primeira")
        handle = env.client.get_workflow_handle(first.workflow_id)
        await _until(handle, lambda g: g["presence"]["running"])
        second = await _say(env, registry, "a segunda")
        queued = await handle.query("where", second.id)
        assert queued["state"] == "queued", "a message sent while the role answers was lost"
        assert "a segunda" not in turn.started

        halted = await door.stop(registry, conversation="sala", by=ANA, admin=False,
                                 client=env.client)
        assert halted.ok and halted.turns == (first.id,), halted
        stopped = await door.wait(first, client=env.client, bound=15)
        assert [r.text for r in stopped] == [voice.stopped(language=LANG)]
        answered = await door.wait(second, client=env.client, bound=15)
        assert [r.text for r in answered] == ["resposta a: a segunda"]
        assert turn.stopped == ["lenta, a primeira"]
        # …AND A STOP IS FORGOTTEN WITH ITS TURN: the conversation keeps nothing of what ended
        assert await handle.query("stop_asked", first.id) is False
        assert await handle.query("working_for") == {}


async def test_somebody_elses_stop_is_refused_and_an_admins_is_not(env, registry, monkeypatch):
    turn = _Turn()
    monkeypatch.setattr(acts, "_conversation_turn", turn)
    async with _worker(env):
        first = await _say(env, registry, "lenta, a primeira")
        handle = env.client.get_workflow_handle(first.workflow_id)
        await _until(handle, lambda g: g["presence"]["running"])

        refused = await door.stop(registry, conversation="sala", by=BRUNO, admin=False,
                                  client=env.client)
        assert not refused.ok and refused.why == door.NOT_YOURS and refused.turns == ()
        await asyncio.sleep(0.6)
        assert turn.stopped == [], "somebody else's stop ended the turn"
        assert (await handle.query("where", first.id))["state"] == "running"

        allowed = await door.stop(registry, conversation="sala", by=ADMIN, admin=True,
                                  client=env.client)
        assert allowed.ok and allowed.turns == (first.id,)
        await door.wait(first, client=env.client, bound=15)
        assert turn.stopped == ["lenta, a primeira"]


async def test_a_stop_with_nothing_running_says_so(env, registry, monkeypatch):
    turn = _Turn()
    monkeypatch.setattr(acts, "_conversation_turn", turn)
    async with _worker(env):
        first = await _say(env, registry, "curta")
        await door.wait(first, client=env.client, bound=15)
        nothing = await door.stop(registry, conversation="sala", by=ANA, admin=False,
                                  client=env.client)
        assert not nothing.ok and nothing.why == door.NOTHING_TO_STOP
        never = await door.stop(registry, conversation="outra", by=ANA, admin=False,
                                client=env.client)
        assert not never.ok and never.why == door.NOTHING_TO_STOP


# ── the activity's own side ─────────────────────────────────────────────────────────────────────

async def test_the_activity_polls_the_conversation_and_stops_the_turn_within_a_moment(
        monkeypatch):
    """The conversation says a stop was asked; the loop that heartbeats hears it on its own short
    clock — not at the heartbeat's — and the turn's `halt` is requested."""
    monkeypatch.setattr(acts.activity, "heartbeat", lambda *a: None)
    monkeypatch.setattr(acts, "_STOP_POLL", 0.05)
    halt, asked = stop.TurnStop(), []

    async def _asked() -> bool:
        asked.append(time.monotonic())
        return len(asked) >= 3

    def _work(_abandoned):
        deadline = time.monotonic() + 10
        while not halt.requested and time.monotonic() < deadline:
            time.sleep(0.01)
        return "parou" if halt.requested else "esperou"

    started = time.monotonic()
    assert await acts._turning(_work, "a turn", halt=halt, asked=_asked) == "parou"
    assert time.monotonic() - started < 3, "the stop waited for the heartbeat"


async def test_a_cancelled_activity_ends_the_harness_too(monkeypatch):
    monkeypatch.setattr(acts.activity, "heartbeat", lambda *a: None)
    halt = stop.TurnStop()

    def _work(_abandoned):
        deadline = time.monotonic() + 10
        while not halt.is_set() and time.monotonic() < deadline:
            time.sleep(0.01)

    task = asyncio.ensure_future(acts._turning(_work, "a turn", halt=halt))
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert halt.box.requested, (
        "the turn's harness was left running after its activity was cancelled")
    # …AND NOBODY PRESSED STOP: the turn is cancelled, and will not say it was stopped
    assert halt.cancelled and not halt.requested


def test_a_stop_that_comes_while_the_turn_waits_for_its_slot_answers_as_stopped(monkeypatch):
    """`cap.Abandoned` ends a turn that never started — and an activity that raises is retried.
    A stop is not a failure: the turn answers as stopped and is not run again."""
    import contextlib

    from beeverforge.product import cap

    class _Full:
        @contextlib.contextmanager
        def hold(self, product, *, abandoned=None):
            until = time.monotonic() + 4
            while not (abandoned is not None and abandoned.is_set()):
                if time.monotonic() > until:
                    raise AssertionError("a stop did not release a turn waiting for its slot")
                time.sleep(0.01)
            raise cap.Abandoned("full")
            yield

    monkeypatch.setattr(cap, "ceiling", lambda: _Full())
    halt = stop.TurnStop()
    threading.Timer(0.2, halt.request, args=("ana",)).start()
    inp = acts.TurnInput(product="p", project="books", conversation="sala", room="sala",
                         speaker=ANA, text="oi", id="m1", ids=["m1"], language=LANG)
    from beeverforge.memory import transcript

    kept: list[str] = []
    monkeypatch.setattr(transcript, "record", lambda project, *, thread, role, text, **k:
                        kept.append(text) or "ts")
    replies = acts._conversation_turn(_project(), inp, abandoned=threading.Event(), halt=halt)
    assert [r.text for r in replies] == [voice.stopped(language=LANG)]
    assert kept == ["oi", voice.stopped(language=LANG)]
