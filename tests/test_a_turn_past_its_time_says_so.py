"""A turn of the conversation that reaches its time ends itself and says that (#1270).

THE DEFECT. A turn had fifteen minutes by the engine's clock alone. One that reached them was run
again, whole, beside the thread of the first, and the person then read "something broke on my side
… try again shortly": nothing had broken, what it had already written was not said, and the same
request took as long the second time.
"""

# ruff: noqa: F811 — the fixtures are imported to be used by name
from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from temporalio.exceptions import ActivityError, TimeoutType
from temporalio.exceptions import TimeoutError as TimedOut

from beeverforge.observability import limits
from beeverforge.product import module as module_
from beeverforge.product import stop, voice
from beeverforge.product.authoring import WriteResult
from beeverforge.roles import running, session
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import conversation
from tests import test_a_stop_ends_every_model_call_and_only_a_person_says_stopped as stops
from tests import test_a_stop_reaches_the_turn_that_is_running as engine_
from tests.test_a_stop_ends_every_model_call_and_only_a_person_says_stopped import (  # noqa: F401
    memory,
    metered,
    quick,
)
from tests.test_a_stop_reaches_the_turn_that_is_running import env, registry  # noqa: F401

LANG = stops.LANG


# ── the turn's own clock ────────────────────────────────────────────────────────────────────────

def test_the_clock_ends_a_turn_once_and_never_one_that_is_over():
    late, pressed, gone = stop.TurnStop(), stop.TurnStop(), stop.TurnStop()
    pressed.request("ana")
    gone.cancel("its activity was cancelled")
    for turn in (late, pressed, gone):
        turn.out_of_time()

    assert [t.late for t in (late, pressed, gone)] == [True, False, False]
    assert late.requested and not gone.requested
    with stop.holding(late), pytest.raises(stop.TurnStopped) as ended:
        stop.checkpoint()
    assert ended.value.late
    with stop.holding(pressed), pytest.raises(stop.TurnStopped) as ended:
        stop.checkpoint()
    assert not ended.value.late


def test_a_turn_knows_how_long_it_still_has():
    turn = stop.TurnStop()
    assert turn.left() is None and stop.left() is None
    turn.ends_within(60)
    with stop.holding(turn):
        assert 58 < stop.left() <= 60


async def test_the_platforms_loop_ends_the_turn_at_its_time(quick, monkeypatch):
    monkeypatch.setattr(acts, "_TURN_PULSE", 0.1)
    halt = stop.TurnStop()
    halt.ends_within(0.2)
    began = time.monotonic()

    assert await acts._turning(stops._until_ended(halt), "a turn", halt=halt) == "stopped"
    assert halt.late and time.monotonic() - began < 5

    unhurried = stop.TurnStop()
    assert await acts._turning(stops._until_ended(unhurried, 0.3), "a tech lead's turn",
                               halt=unhurried) == "ran to its end", "a turn with no time was ended"


@pytest.mark.owns_its_engine
async def test_a_conversations_turn_has_fifteen_minutes_and_is_never_run_again_for_them(
        env, registry, monkeypatch):
    assert stop.TURN_SECONDS == 15 * 60
    assert conversation.TURN_CEILING >= timedelta(seconds=stop.TURN_SECONDS + 240), (
        "the engine ends the turn before it can say why it ended")
    turn = engine_._Turn()
    monkeypatch.setattr(stop, "TURN_SECONDS", 1)
    monkeypatch.setattr(acts, "_conversation_turn", turn)
    async with engine_._worker(env):
        said = await engine_._say(env, registry, "lenta, a primeira")
        await engine_.door.wait(said, client=env.client, bound=15)

    assert turn.stopped == ["lenta, a primeira"] and turn.started == turn.stopped


# ── what the person reads ───────────────────────────────────────────────────────────────────────

class _WritesTwo(stops._WritesForReal):
    """…a requirement and a card, each by the name a person knows it by."""

    def answer(self, question, *, context="", conversation="", pending=""):
        for n, made in enumerate((WriteResult(ok=True, number=7, ref="requirements/0007-x.md"),
                                  WriteResult(ok=True, ref="31"), WriteResult(ok=True, ref="a/b.md"),
                                  WriteResult(ok=False, ref="32"))):
            self._checked_write(act="x", kind="x", text=f"{question} {n}", seen=None,
                                write=lambda made=made: made, found=lambda item: None)
        return super().answer(question, context=context, conversation=conversation,
                              pending=pending)


def test_the_person_reads_that_it_took_too_long_and_what_was_already_written(
        tmp_path, memory, metered, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "log"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    asks = stops._harness(tmp_path, [(0.0, stops._tool("Read", file_path="x"))], then_sleep=60)
    module = _WritesTwo(tmp_path, asks, stops._Staged())
    # the role's session, standing in: what it does is write and call a model that does not end
    monkeypatch.setattr(session, "answer", lambda ex, **_kw: ex.module.answer(ex.text).text)
    halt = stop.TurnStop()
    thread, out = stops._turn_in_a_thread(stops._project(), module, halt, lambda _t: None)
    time.sleep(0.8)
    halt.out_of_time()
    thread.join(15)

    assert [r.text for r in out["replies"] if r.kind != "receipt"] == [
        voice.took_too_long(language=LANG, wrote=True, done=["REQ-0007", "#31", "REQ-0001"])]
    assert limits.counted(stops._project().name) == {"conversation.turn": 1}


@pytest.mark.parametrize("language, words", [
    ("pt-BR", ("levou mais tempo", "Nada foi registrado.", "O que já tinha sido registrado",
               "continua valendo: REQ-0007, #31.", "uma de cada vez")),
    ("en", ("took longer", "Nothing was recorded.", "What was already recorded stays.",
            "stays: REQ-0007, #31.", "one at a time"))])
def test_it_says_why_what_stays_and_what_to_do(language, words):
    nothing = voice.took_too_long(language=language, wrote=False)
    something = voice.took_too_long(language=language)
    named = voice.took_too_long(language=language, done=["REQ-0007", "#31"])

    assert all(words[0] in said and said.endswith(words[4] + ".")
               for said in (nothing, something, named))
    assert words[1] in nothing and words[2] in something and words[3] in named
    assert len({nothing, something, named}) == 3


def test_a_turn_that_waited_its_whole_time_for_a_place_says_that_it_took_too_long(monkeypatch):
    from contextlib import contextmanager

    from beeverforge.product import cap

    @contextmanager
    def full(product, *, abandoned):
        raise cap.Abandoned("full")
        yield

    said = []
    monkeypatch.setattr(cap, "ceiling", lambda: SimpleNamespace(hold=full))
    monkeypatch.setattr("beeverforge.product.engine.stopped_replies",
                        lambda *a, **kw: said.append(kw["late"]) or [])
    for end in ("out_of_time", "request"):
        halt = stop.TurnStop()
        getattr(halt, end)()
        acts._conversation_turn(stops._project(), _asked(), halt=halt)
    assert said == [True, False]


def _asked():
    from beeverforge.runtime.temporal.io import TurnInput

    return TurnInput(project="books", id="m1", conversation="C", room="C", speaker="U1",
                     text="x", product="books")


def test_a_turn_the_engine_had_to_end_is_not_said_to_be_broken(monkeypatch):
    import logging

    monkeypatch.setattr(conversation.workflow, "logger", logging.getLogger("a-conversation"))

    def replies(cause):
        lost = ActivityError("x", scheduled_event_id=1, started_event_id=2, identity="w",
                             activity_type="t", activity_id="1", retry_state=None)
        lost.__cause__ = cause

        class Handle:
            def result(self):
                raise lost

        own = SimpleNamespace(_conversation="C", _said=lambda text, last: text)
        return conversation.ConversationWorkflow._replies_of(
            own, Handle(), SimpleNamespace(language="en"))

    def timed_out(kind):
        return TimedOut("t", type=kind, last_heartbeat_details=[])

    assert replies(timed_out(TimeoutType.START_TO_CLOSE)) == [voice.took_too_long(language="en")]
    for other in (timed_out(TimeoutType.HEARTBEAT), None):
        assert replies(other) == [voice.broke(language="en")]


# ── a session's turn ────────────────────────────────────────────────────────────────────────────

def test_a_sessions_harness_is_given_what_is_left_of_its_turn(monkeypatch):
    from temporalio import activity

    monkeypatch.setattr(activity, "in_activity", lambda: True)
    monkeypatch.setattr(activity, "info", lambda: SimpleNamespace(
        started_time=datetime.now(UTC), start_to_close_timeout=timedelta(minutes=20)))
    turn = stop.TurnStop()
    with stop.holding(turn):
        assert running.left_of_the_activity() > 1190
        turn.ends_within(300)
        assert 295 < running.left_of_the_activity() <= 300


@pytest.mark.parametrize("a_persons", [True, False])
def test_a_sessions_turn_at_its_end_is_answered_when_a_person_waits_for_it(tmp_path, a_persons):
    halt = stop.TurnStop()
    if a_persons:
        halt.ends_within(60)

    class Agent:
        name = "claude"

        def converse(self, turn, **_):
            until = time.monotonic() + 15
            while not halt.is_set() and time.monotonic() < until:
                time.sleep(0.05)

    desk = SimpleNamespace(home=tmp_path, project=SimpleNamespace(name="acme"), conversation="c",
                           turn="t", scratch=None, shown=None)
    (tmp_path / "i.md").write_text("x")
    role = running.Role(phase="p", instructions=tmp_path / "i.md", tools=())
    with stop.holding(halt), pytest.raises(
            stop.TurnStopped if a_persons else stop.TurnCancelled):
        running._one_run(Agent(), role, desk, SimpleNamespace(), SimpleNamespace(), "m",
                         running.Kept("s"),
                         left=2.0)
    assert halt.late is a_persons


def test_what_a_write_made_is_named_as_a_person_knows_it():
    named = module_._named
    assert named(WriteResult(ok=True, number=12)) == "REQ-0012"
    assert named(WriteResult(ok=True, ref="DAR-7")) == "DAR-7"
    assert named(WriteResult(ok=True, ref="from-chat/x.md")) == ""
    assert named(WriteResult(ok=False, ref="#7")) == "" and named(None) == ""
