"""Stop ends whatever model call the turn is in, a question that failed is asked again, and only a
person's Stop says "Stopped" (#1016, the third review of #1066).

THREE THINGS THE FIRST CUT GOT WRONG, each held here on the real code:

  1. THE STOP WAS LENT TO THE ANSWER'S CALL ALONE. A turn makes more model calls than its answer:
     a draft, a comparison, a card review, a survey. `streaming.listening` returned early for
     every phase but the answer's, so a person who pressed Stop while the role drafted was told
     "stopping" while that harness ran to its end or its timeout. Proven with the fake harness of
     `tests/test_the_po_streams_its_answer_and_can_be_stopped.py`, a real process on the real
     box: the process is gone.
  2. ONE FAILED QUESTION TURNED STOP OFF. The activity asks its conversation whether a person
     ended the turn; one query that timed out ended the asking for the rest of the turn. It is
     asked again, later each time, and only failures in a row end it, with a log line.
  3. A CANCELLED ACTIVITY SAID "STOPPED". The turn's ceiling and a worker going down kill the
     harness through the same object, and the turn recorded "Stopped. Nothing was recorded." for
     a Stop nobody pressed. A cancellation kills the same and says nothing.

And the line a stopped turn says follows the language of the message, as every answer does.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent import live as live_mod
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.memory import transcript
from beeverforge.product import (
    cap,
    cards,
    confidence,
    distil,
    door,
    engine,
    semaphore,
    staging,
    stop,
    streaming,
    voice,
)
from beeverforge.product.corpus import Corpus
from beeverforge.product.engine import Message
from beeverforge.product.module import ProductModule, WriteResult
from beeverforge.product.role import ProductAnswer, RequirementDraft
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.conversation import ConversationWorkflow
from tests.test_the_po_streams_its_answer_and_can_be_stopped import (  # noqa: F401 — the bed
    LANG,
    _alive,
    _assistant,
    _Box,
    _delta,
    _harness,
    _message_start,
    _Module,
    _project,
    _result,
    _Staged,
    _tool,
    _turn_in_a_thread,
    _wait,
    memory,
    metered,
)
from tests.the_sink_door import SINK_DOOR
from tests.the_tree_read_once import parsed

ASKS_FOR_A_DRAFT = "Posso registrar isto como requisito?\n\n[[PEDIDO]]"


# ── 1. the stop reaches every model call of the turn ────────────────────────────────────────────

class _AsksAgainAfterTheAnswer(_Module):
    """The answer comes back at once and carries a request, so the engine drafts: a SECOND model
    call, through the same real `ProductRole._ask`, on a harness that goes on until it is killed."""

    def __init__(self, tmp_path, staged, *, phase: str, pidfile) -> None:
        (tmp_path / "answer").mkdir()
        (tmp_path / "next").mkdir()
        answering = _harness(tmp_path / "answer", [(0.0, _assistant(ASKS_FOR_A_DRAFT)),
                                                   (0.0, _result(ASKS_FOR_A_DRAFT))])
        super().__init__(tmp_path, answering, staged)
        self.phase = phase
        self.next = _harness(tmp_path / "next", [(0.0, _tool("Read", file_path="x"))],
                             then_sleep=60, pidfile=pidfile)

    def draft(self, request, *, asked_by=""):
        ws = Workspace(path=self.tmp_path, branch="main", base_branch="main")
        self.role._ask(_Box(self.tmp_path, self.next), ws, request, self.phase)
        self.staged.calls.append("the call came back and the turn went on")
        return ProductAnswer(ok=False, error="nothing to draft")


@pytest.mark.parametrize("phase", ["product_draft", "product_same", "product_issues",
                                   "product_survey", "product_confirm", "product_accept"])
def test_stop_ends_the_harness_of_a_call_that_is_not_the_answer(tmp_path, memory, metered, phase):  # noqa: F811
    pidfile, staged = tmp_path / "pid", _Staged()
    module = _AsksAgainAfterTheAnswer(tmp_path, staged, phase=phase, pidfile=pidfile)
    stopper = stop.TurnStop()
    thread, out = _turn_in_a_thread(_project(), module, stopper, lambda _t: None)
    _wait(lambda: pidfile.exists() and pidfile.read_text().strip())
    pid = int(pidfile.read_text())
    assert _alive(pid), "the second call never started"

    started = time.monotonic()
    stopper.request("ana")
    thread.join(15)

    assert not thread.is_alive() and "error" not in out, out.get("error")
    assert time.monotonic() - started < 8, "Stop waited for the call to end by itself"
    _wait(lambda: not _alive(pid), 5)
    assert staged.calls == [], "the turn went on after the call a person stopped"
    # the request opened its case before the draft was asked for: a write of the turn's
    assert [r.text for r in out["replies"] if r.kind != "receipt"][-1] == voice.stopped(
        language=LANG, wrote=True)
    assert [p for p, _res, _kw in metered] == ["product_answer", phase], "the killed call is metered"


class _DraftsTheCardInItsRoom(_Module):
    """The answer carries a request and the engine drafts. The draft is THE CARD'S OWN CALL
    (`cards.in_a_room`): the real adapter in a room of its own, which does not pass the role's
    one `_ask`."""

    def __init__(self, tmp_path, staged, *, phase: str) -> None:
        (tmp_path / "answer").mkdir()
        super().__init__(tmp_path, _harness(tmp_path / "answer", [
            (0.0, _assistant(ASKS_FOR_A_DRAFT)), (0.0, _result(ASKS_FOR_A_DRAFT))]), staged)
        self.phase = phase

    def draft(self, request, *, asked_by=""):
        said = cards.in_a_room(_project(), ClaudeCodeAdapter(), self.phase)(request)
        self.staged.calls.append(f"the card's call came back ({said!r}) and the turn went on")
        return ProductAnswer(ok=False, error="nothing to draft")


@pytest.mark.parametrize("phase", [cards.DRAFT_PHASE, cards.JUDGE_PHASE])
def test_stop_ends_the_harness_of_the_cards_own_draft_and_judge(
        tmp_path, memory, metered, monkeypatch, phase):  # noqa: F811
    from beeverforge.adapters.sandbox import registry

    (tmp_path / "card").mkdir()
    pidfile, staged = tmp_path / "pid", _Staged()
    hangs = _harness(tmp_path / "card", [(0.0, _tool("Read", file_path="x"))], then_sleep=60,
                     pidfile=pidfile)
    monkeypatch.setattr(registry, "judging_worktree", lambda project, *, root: _Box(root, hangs))
    module = _DraftsTheCardInItsRoom(tmp_path, staged, phase=phase)
    stopper = stop.TurnStop()
    thread, out = _turn_in_a_thread(_project(), module, stopper, lambda _t: None)
    _wait(lambda: pidfile.exists() and pidfile.read_text().strip())
    pid = int(pidfile.read_text())
    assert _alive(pid), "the card's call never started"

    started = time.monotonic()
    stopper.request("ana")
    thread.join(15)

    assert not thread.is_alive() and "error" not in out, out.get("error")
    assert time.monotonic() - started < 8, "Stop waited for the card's call to end by itself"
    _wait(lambda: not _alive(pid), 5)
    assert staged.calls == [], staged.calls
    # the request opened its case before the draft was asked for: a write of the turn's
    assert [r.text for r in out["replies"] if r.kind != "receipt"][-1] == voice.stopped(
        language=LANG, wrote=True)
    assert [p for p, _res, _kw in metered] == ["product_answer", phase]


class _AsksForACard(_Module):
    """The answer asks for a card, and the card is written by the REAL
    `ProductModule.compose_card`: its draft and its judge, in a room of their own."""

    compose_card = ProductModule.compose_card
    _card_judge = ProductModule._card_judge
    _handed_card_judge = None

    def __init__(self, tmp_path, harness, staged) -> None:
        super().__init__(tmp_path, harness, staged)
        self.project, self._agent = _project(), ClaudeCodeAdapter()

    def context(self, **_kw):
        return SimpleNamespace(available=True, reason="", corpus=Corpus(),
                               docs_path=self.tmp_path)


def test_stop_while_the_card_is_written_ends_its_harness_and_asks_no_model_again(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    """THE REVIEW'S OWN SCENE: the person reads "writing the card" and presses Stop. Through
    `engine.turn` and the real `compose_card`."""
    held: list = []
    monkeypatch.setattr(cards, "hold_question", lambda *a, **k: held.append(a))
    text = "Abro o cartão como descrito.\n\n[[TICKET: Exportar o relatório em PDF]]"
    (tmp_path / "answer").mkdir()
    (tmp_path / "card").mkdir()
    pidfile = tmp_path / "pid"
    drafting = _harness(tmp_path / "card", [(0.0, _tool("Read", file_path="x"))], then_sleep=60,
                        pidfile=pidfile)
    monkeypatch.setattr(WorktreeSandbox, "harness_path", lambda self, name: drafting)
    module = _AsksForACard(tmp_path, _harness(tmp_path / "answer", [
        (0.0, _assistant(text)), (0.0, _result(text))]), _Staged())
    stopper, stages = stop.TurnStop(), []
    out: dict = {}

    def _run():
        out["replies"] = engine.turn(
            _project(), Message(project="books", conversation="C0PROD", room="C0PROD",
                                speaker="U0ADMIN", text="abre um cartão para exportar em PDF",
                                id="m1"),
            module=module, partial=lambda _t: None, halt=stopper,
            progress=lambda stage, counts: stages.append(stage))

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    _wait(lambda: pidfile.exists() and pidfile.read_text().strip(), 20)
    first = int(pidfile.read_text())
    assert "card_draft" in stages, stages

    stopper.request("ana")
    thread.join(15)

    assert not thread.is_alive(), "the turn went on writing the card"
    _wait(lambda: not _alive(first), 5)
    assert int(pidfile.read_text()) == first, "the model was asked again after the Stop"
    # the request opened its case before the draft was asked for: a write of the turn's
    assert [r.text for r in out["replies"] if r.kind != "receipt"][-1] == voice.stopped(
        language=LANG, wrote=True)
    assert {r.get("kind") for r in memory.rows if r["role"] == "agent"} == {"stopped"}
    assert held == [], "a question was held for a card the person had stopped"


def test_the_cards_room_lends_the_stop_by_itself_and_reads_nothing_of_a_stopped_run(
        tmp_path, metered, monkeypatch):  # noqa: F811
    """The room alone, under a turn's stop and outside `engine.turn`: it does not lean on the
    turn having lent the stop around it."""
    from beeverforge.adapters.sandbox import registry

    pidfile = tmp_path / "pid"
    hangs = _harness(tmp_path, [(0.0, _tool("Read", file_path="x"))], then_sleep=60,
                     pidfile=pidfile)
    monkeypatch.setattr(registry, "judging_worktree", lambda project, *, root: _Box(root, hangs))
    halt, out = stop.TurnStop(), {}

    def _run():
        with stop.holding(halt):
            try:
                out["said"] = cards.in_a_room(_project(), ClaudeCodeAdapter(),
                                              cards.DRAFT_PHASE)("write the card")
            except stop.TurnStopped:
                out["stopped"] = True

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    _wait(lambda: pidfile.exists() and pidfile.read_text().strip())
    pid = int(pidfile.read_text())
    halt.request("ana")
    thread.join(15)

    assert not thread.is_alive(), "the card's call ran on after the person's Stop"
    _wait(lambda: not _alive(pid), 5)
    assert out == {"stopped": True}


class _AsksWithoutKnowingOfTheStop(_Module):
    """A step written tomorrow: it asks the harness itself, through neither the role's `_ask` nor
    the card's room, and has no checkpoint. The turn lends its stop all the same."""

    def __init__(self, tmp_path, staged, *, pidfile) -> None:
        (tmp_path / "answer").mkdir()
        (tmp_path / "next").mkdir()
        super().__init__(tmp_path, _harness(tmp_path / "answer", [
            (0.0, _assistant(ASKS_FOR_A_DRAFT)), (0.0, _result(ASKS_FOR_A_DRAFT))]), staged)
        self.hangs = _harness(tmp_path / "next", [(0.0, _tool("Read", file_path="x"))],
                              then_sleep=60, pidfile=pidfile)

    def draft(self, request, *, asked_by=""):
        ClaudeCodeAdapter().ask(
            sandbox=_Box(self.tmp_path, self.hangs), prompt=request, phase="a_step_of_tomorrow",
            workspace=Workspace(path=self.tmp_path, branch="main", base_branch="main"))
        return ProductAnswer(ok=False, error="nothing to draft")


def test_stop_ends_a_model_call_made_by_code_that_knows_nothing_of_the_stop(
        tmp_path, memory, metered):  # noqa: F811
    """The kill does not wait on the code that asks: the turn lends the stop to every call made
    inside it. (Such code has no checkpoint, so the turn says what it does after; every model call
    the product makes today passes one.)"""
    pidfile = tmp_path / "pid"
    module = _AsksWithoutKnowingOfTheStop(tmp_path, _Staged(), pidfile=pidfile)
    stopper = stop.TurnStop()
    thread, out = _turn_in_a_thread(_project(), module, stopper, lambda _t: None)
    _wait(lambda: pidfile.exists() and pidfile.read_text().strip())
    pid = int(pidfile.read_text())

    stopper.request("ana")
    thread.join(15)

    assert not thread.is_alive(), "the call ran on after the person's Stop"
    _wait(lambda: not _alive(pid), 5)


def test_the_cards_room_asks_no_model_for_a_turn_already_stopped(metered):  # noqa: F811
    class _Counting:
        name = "claude_code"
        asked = 0

        def ask(self, **_kw):
            type(self).asked += 1
            raise AssertionError("the model was asked for a turn that was already stopped")

    halt = stop.TurnStop()
    halt.request("ana")

    with stop.holding(halt), pytest.raises(stop.TurnStopped):
        cards.in_a_room(_project(), _Counting(), cards.DRAFT_PHASE)("write the card")
    assert _Counting.asked == 0 and metered == []


def test_the_workers_turn_hands_the_engine_its_stop_and_its_text(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    """THE SEAM IN PRODUCTION: the activity's `_conversation_turn`, real, builds the module and
    calls the real `engine.turn` with the turn's stop and its text sink."""
    import beeverforge.product.module as module_mod

    pidfile = tmp_path / "pid"
    bed = _Module(tmp_path, _harness(tmp_path, [(0.0, _message_start()), (0.05, _delta("Podemos"))],
                                     then_sleep=60, pidfile=pidfile), _Staged())
    monkeypatch.setattr(module_mod, "ProductModule", lambda project, via="api": bed)
    halt, partials, out = stop.TurnStop(), [], {}
    inp = acts.TurnInput(product="p", project="books", conversation="C0PROD", room="C0PROD",
                         speaker="U0CLIENT", text="exportar em PDF?", id="m1", ids=["m1"],
                         language=LANG)
    thread = threading.Thread(target=lambda: out.update(replies=acts._conversation_turn(
        _project(), inp, abandoned=threading.Event(), partial=partials.append, halt=halt)),
        daemon=True)
    thread.start()
    _wait(lambda: partials and pidfile.exists() and pidfile.read_text().strip(), 20)
    pid = int(pidfile.read_text())

    halt.request("ana")
    thread.join(15)

    _wait(lambda: not _alive(pid), 5)
    assert partials == ["Podemos"], "the text the turn writes never reached the worker's sink"
    assert [r.text for r in out["replies"] if r.kind != "receipt"] == [
        "Podemos", voice.stopped(language=LANG)]


def test_the_stop_is_lent_to_every_call_and_the_words_are_heard_only_of_the_answer():
    halt = stop.TurnStop()
    with stop.holding(halt), streaming.partials(lambda _text: None):
        with streaming.listening("product_draft"):
            lent = live_mod.current()
            assert lent is not None and lent.stop is halt.box
            assert lent.text is None and lent.tool is None, "a draft has no reader"
        with streaming.listening(streaming.PHASE):
            heard = live_mod.current()
            assert heard.stop is halt.box and heard.text is not None and heard.tool is not None
    with streaming.partials(lambda _text: None), streaming.listening("product_draft"):
        assert live_mod.current() is None, "no stop and no reader: the run it always was"


class _CannotPushItsLines:
    """A box whose `run` takes no `on_output`, as an out-of-process box."""

    def __init__(self) -> None:
        self.stop = None
        self.ran: list[tuple[str, object]] = []

    def harness_path(self, name: str) -> str:
        return "/bin/claude"

    def run(self, *, workspace, command, timeout):
        self.ran.append((command, self.stop))
        return 0, ""


class _PushesItsLines(_CannotPushItsLines):
    def run(self, *, workspace, command, timeout, on_output=None):
        self.ran.append((command, on_output))
        return 0, ""


def test_a_box_that_can_push_its_lines_is_handed_a_reader_only_for_a_listener_that_hears(tmp_path):
    ws = Workspace(path=tmp_path, branch="main", base_branch="main")
    halt = stop.TurnStop()
    for live, pushed in ((live_mod.Live(stop=halt.box), False),
                         (live_mod.Live(text=lambda _t: None, stop=halt.box), True)):
        box = _PushesItsLines()
        with live_mod.listening(live):
            ClaudeCodeAdapter().ask(sandbox=box, workspace=ws, prompt="x", phase="product_draft")
        (_command, on_output), = box.ran
        assert (on_output is not None) is pushed


def test_a_call_that_is_only_lent_the_stop_is_the_command_it_always_was(tmp_path, caplog):
    box, halt = _CannotPushItsLines(), stop.TurnStop()
    ws = Workspace(path=tmp_path, branch="main", base_branch="main")
    with caplog.at_level("WARNING"), live_mod.listening(live_mod.Live(stop=halt.box)):
        ClaudeCodeAdapter().ask(sandbox=box, workspace=ws, prompt="x", phase="product_draft")

    (command, lent), = box.ran
    assert lent is halt.box and box.stop is None, "the stop is lent for the one command"
    assert "--include-partial-messages" not in command
    assert "BEEVERFORGE_LIVE_UNAVAILABLE" not in caplog.text, "nobody asked for its lines"


# ── 2. a question that failed is asked again ────────────────────────────────────────────────────

@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(acts.activity, "heartbeat", lambda *a: None)
    monkeypatch.setattr(acts, "_STOP_POLL", 0.02)
    monkeypatch.setattr(acts, "_STOP_BACKOFF_MAX", 0.2)


def _until_ended(halt, seconds: float = 10.0):
    def _work(_abandoned):
        deadline = time.monotonic() + seconds
        while not halt.is_set() and time.monotonic() < deadline:
            time.sleep(0.01)
        return "stopped" if halt.requested else "ran to its end"
    return _work


async def test_one_question_that_failed_does_not_turn_stop_off(quick):
    halt, asked = stop.TurnStop(), []

    async def _asked() -> bool:
        asked.append(time.monotonic())
        if len(asked) == 1:
            raise TimeoutError("the query timed out")
        return len(asked) >= 4          # the person presses Stop later in the turn

    assert await acts._turning(_until_ended(halt), "a turn", halt=halt, asked=_asked) == "stopped"
    assert len(asked) >= 4


async def test_a_question_that_keeps_failing_is_asked_later_each_time(quick):
    halt, asked = stop.TurnStop(), []

    async def _asked() -> bool:
        asked.append(time.monotonic())
        raise TimeoutError("the engine does not answer")

    await acts._turning(_until_ended(halt, 1.2), "a turn", halt=halt, asked=_asked)

    gaps = [b - a for a, b in zip(asked, asked[1:], strict=False)]
    assert len(gaps) >= 4, gaps
    for n, (gap, least) in enumerate(zip(gaps, (0.04, 0.08, 0.16, 0.2, 0.2), strict=False)):
        assert gap >= least * 0.9, f"question {n + 2} came {gap:.3f}s after the one before it"


def test_the_wait_doubles_after_each_failure_up_to_its_ceiling_and_starts_at_the_poll():
    assert [acts._stop_pause(n) for n in range(7)] == [0.5, 1.0, 2.0, 4.0, 8.0, 8.0, 8.0]
    assert acts._STOP_GIVE_UP == 12


async def test_failures_in_a_row_end_the_asking_and_the_log_says_so(quick, monkeypatch, caplog):
    monkeypatch.setattr(acts, "_STOP_GIVE_UP", 3)
    halt, asked = stop.TurnStop(), []

    async def _asked() -> bool:
        asked.append(1)
        raise TimeoutError("the engine does not answer")

    with caplog.at_level("WARNING"):
        ended = await acts._turning(_until_ended(halt, 1.0), "a turn", halt=halt, asked=_asked)

    assert ended == "ran to its end" and len(asked) == 3
    assert caplog.text.count("BEEVERFORGE_STOP_NOT_HEARD") == 1
    assert "3 times in a row" in caplog.text


async def test_an_answer_starts_the_count_of_failures_again(quick, monkeypatch, caplog):
    monkeypatch.setattr(acts, "_STOP_GIVE_UP", 3)
    halt, asked = stop.TurnStop(), []

    async def _asked() -> bool:
        asked.append(1)
        if len(asked) % 3:               # two failures, then an answer, over and over
            raise TimeoutError("the engine does not answer")
        return len(asked) >= 9

    with caplog.at_level("WARNING"):
        ended = await acts._turning(_until_ended(halt), "a turn", halt=halt, asked=_asked)

    assert ended == "stopped" and "BEEVERFORGE_STOP_NOT_HEARD" not in caplog.text


# ── 3. a cancellation is not a person's Stop ────────────────────────────────────────────────────

def test_a_cancelled_turn_ends_its_harness_and_does_not_say_it_was_stopped(
        tmp_path, memory, metered, caplog):  # noqa: F811
    pidfile, staged = tmp_path / "pid", _Staged()
    module = _Module(tmp_path, _harness(tmp_path, [(0.0, _tool("Read", file_path="x"))],
                                        then_sleep=60, pidfile=pidfile), staged)
    stopper = stop.TurnStop()
    with caplog.at_level("WARNING"):
        thread, out = _turn_in_a_thread(_project(), module, stopper, lambda _t: None)
        _wait(lambda: pidfile.exists() and pidfile.read_text().strip())
        pid = int(pidfile.read_text())
        stopper.cancel("its activity was cancelled")
        thread.join(15)

    assert not thread.is_alive() and "error" not in out, out.get("error")
    _wait(lambda: not _alive(pid), 5)
    assert [r.text for r in out["replies"] if r.kind != "receipt"] == []
    assert [(r["role"], r["text"]) for r in memory.rows] == [("person", "exportar em PDF?")], (
        "a turn nobody stopped recorded that it was stopped")
    assert staged.calls == []
    assert "BEEVERFORGE_PRODUCT_TURN_CANCELLED" in caplog.text
    assert "its activity was cancelled" in caplog.text and "before any write" in caplog.text


async def test_a_cancelled_activity_cancels_the_turn_and_presses_no_stop(quick):
    halt = stop.TurnStop()
    task = asyncio.ensure_future(acts._turning(_until_ended(halt), "a turn", halt=halt))
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert halt.cancelled and not halt.requested
    assert halt.box.requested, "the harness was left running after its activity was cancelled"


def test_a_turn_cancelled_while_it_waits_for_its_slot_is_not_answered_as_stopped(monkeypatch):
    class _Full:
        @contextlib.contextmanager
        def hold(self, product, *, abandoned=None):
            until = time.monotonic() + 4
            while not abandoned.is_set():
                assert time.monotonic() < until, "a cancellation did not release the wait"
                time.sleep(0.01)
            raise cap.Abandoned("full")
            yield

    kept: list[str] = []
    monkeypatch.setattr(cap, "ceiling", lambda: _Full())
    monkeypatch.setattr(transcript, "record", lambda project, **k: kept.append(k["text"]) or "ts")
    halt = stop.TurnStop()
    threading.Timer(0.2, halt.cancel, args=("its activity was cancelled",)).start()
    inp = acts.TurnInput(product="p", project="books", conversation="sala", room="sala",
                         speaker="U0ANA", text="oi", id="m1", ids=["m1"], language=LANG)

    with pytest.raises(cap.Abandoned):
        acts._conversation_turn(_project(), inp, abandoned=threading.Event(), halt=halt)
    assert kept == [], "a turn nobody stopped was recorded as stopped"


def test_whichever_comes_first_is_what_the_turn_was():
    pressed, given_up = stop.TurnStop(), stop.TurnStop()
    pressed.request("ana")
    pressed.cancel("its activity was cancelled")
    given_up.cancel("its activity was cancelled")
    given_up.request("ana")

    assert (pressed.requested, pressed.cancelled, pressed.by) == (True, False, "ana")
    assert (given_up.requested, given_up.cancelled, given_up.by) == (False, True, "")
    with stop.holding(pressed), pytest.raises(stop.TurnStopped):
        stop.checkpoint()
    with stop.holding(given_up), pytest.raises(stop.TurnCancelled) as gone:
        stop.checkpoint()
    assert gone.value.why == "its activity was cancelled"
    assert pressed.is_set() and given_up.is_set(), "a wait for a slot is released either way"


# ── the line follows the language of the message ────────────────────────────────────────────────

class _Said:
    role = "person"

    def __init__(self, text: str) -> None:
        self.text = text


@pytest.mark.parametrize("project, text, before, line", [
    ("en", "exportar em PDF?", [], "Parado. Nada foi registrado."),
    ("pt-BR", "can we export it as a PDF?", [], "Stopped. Nothing was recorded."),
    ("en", "ok?", ["quero exportar o relatório em PDF, por favor"], "Parado. Nada foi registrado."),
    ("en", "ok?", [], "Stopped. Nothing was recorded."),
])
def test_the_stopped_line_follows_the_message_then_the_conversation_then_the_project(
        tmp_path, memory, metered, monkeypatch, project, text, before, line):  # noqa: F811
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [_Said(t) for t in before])
    module = _Module(tmp_path, _harness(tmp_path, [(0.0, _tool("Read", file_path="x"))],
                                        then_sleep=60), _Staged())
    stopper = stop.TurnStop()
    thread, out = _turn_in_a_thread(_project(project), module, stopper, lambda _t: None,
                                    text=text)
    time.sleep(0.8)
    stopper.request("ana")
    thread.join(15)

    assert [r.text for r in out["replies"] if r.kind != "receipt"] == [line]


# ── what the earlier rounds of review could not see ─────────────────────────────────────────────

class _WritesForReal(_Module):
    """A turn whose module took a write through the REAL `ProductModule._checked_write`, on the
    real semaphore, before the model was asked."""

    _checked_write = ProductModule._checked_write

    def answer(self, question, *, context="", conversation="", pending=""):
        self._checked_write(act="a requirement", kind="requirement", text=question, seen=None,
                            write=lambda: WriteResult(ok=True, ref="REQ-0001"),
                            found=lambda item: None)
        return super().answer(question, context=context, conversation=conversation,
                              pending=pending)


@pytest.mark.parametrize("the_semaphore_is_held, line", [
    (False, voice.stopped(language=LANG, wrote=True)),
    (True, voice.stopped(language=LANG)),
])
def test_the_stopped_line_reads_what_the_real_checked_write_counted(
        tmp_path, memory, metered, monkeypatch, the_semaphore_is_held, line):  # noqa: F811
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "log"))
    if the_semaphore_is_held:
        def _held(*_a, **_k):
            raise semaphore.Busy("books", 0.1)
        monkeypatch.setattr(semaphore, "check_and_write", _held)
    module = _WritesForReal(tmp_path, _harness(tmp_path, [(0.0, _tool("Read", file_path="x"))],
                                               then_sleep=60), _Staged())
    stopper = stop.TurnStop()
    thread, out = _turn_in_a_thread(_project(), module, stopper, lambda _t: None)
    time.sleep(0.8)
    stopper.request("ana")
    thread.join(15)

    assert vars(module)["_write_outcomes"] == ["refused" if the_semaphore_is_held else "written"]
    assert [r.text for r in out["replies"] if r.kind != "receipt"] == [line]


def test_what_a_stopped_turn_left_is_read_back_to_no_model_as_the_roles_answer(monkeypatch):
    """Through the real record and the real read: the words the person had been shown and the
    platform's line are both kept, both marked, and neither is in what the next prompt reads or
    in what the distillation takes for the role's."""
    import beeverforge.observability.query as query_mod

    rows: list = []
    monkeypatch.setattr(SINK_DOOR, lambda *a, **k: type("Sink", (), {"record": rows.append})())
    monkeypatch.setattr(query_mod, "records_of_kind", lambda project, kind, *, limit=500, **kw: [
        {"ticket": r.ticket, "role": r.role, "ts": r.ts, "extra": r.extra}
        for r in rows if r.project == project and r.kind == kind][-limit:])
    project = _project()
    asked = Message(project="books", conversation="C0PROD", room="C0PROD", speaker="U0CLIENT",
                    text="exportar em PDF?", id="m1")

    engine.stopped_replies(project, asked, shown="Podemos exportar em PDF, sim, porque",
                           arrived=False)
    turns = transcript.recent(project, thread="C0PROD", channel="C0PROD")

    assert [(t.role, t.kind) for t in turns] == [
        ("person", "answer"), ("agent", engine.STOPPED), ("agent", engine.STOPPED)]
    assert [t.text for t in engine._not_the_platform(turns)] == ["exportar em PDF?"]
    assert [distil._is_platform(t) for t in turns] == [False, True, True]


def test_the_status_line_is_the_stage_of_the_turn_the_frame_names():
    """A running turn that has written and said no stage, beside a turn past its bound that said
    one: the frame named the running turn and showed the other turn's line."""
    conversation = ConversationWorkflow.__new__(ConversationWorkflow)
    conversation._pending, conversation._fast, conversation._answering = [], [], []
    conversation._running = [type("Arrival", (), {"id": "m2"})()]
    conversation._working = {"m1": {"stage": "board", "words": "lendo o quadro"},
                             "m2": {"stage": "", "words": "", "partial": "Podemos", "n": 1}}

    presence = conversation._presence()

    assert presence["turn"] == "m2" and presence["partial"]["turn"] == "m2"
    assert presence["stage"] == "", "the status line shown was another turn's"
    conversation._working["m2"].update(stage="composing", words="escrevendo")
    assert conversation._presence()["stage"] == "escrevendo"


def test_a_run_whose_history_the_engine_finds_long_rests_at_its_first_idle_moment(monkeypatch):
    """WHAT BOUNDS THE HISTORY THE PARTIALS ADD: every partial is a signal in the conversation
    run's history, and a run hands over to a new one when the engine says its history is long,
    not only after its count of turns. Never while a turn of its own still works."""
    from beeverforge.runtime.temporal import conversation as conversation_mod

    long = {"suggested": True}
    monkeypatch.setattr(conversation_mod.workflow, "info", lambda: type("Info", (), {
        "is_continue_as_new_suggested": lambda self: long["suggested"]})())
    run = ConversationWorkflow.__new__(ConversationWorkflow)
    run._turns, run._busy = 1, 0
    run._pending, run._running, run._fast, run._overheard = [], [], [], []

    assert run._may_rest(), "one turn in, and the engine finds the history long"
    run._running = [object()]
    assert not run._may_rest(), "a run does not hand over while its own turn works"
    run._running, long["suggested"] = [], False
    assert not run._may_rest(), "a short history and one turn: nothing is due"


def _a_product_memory(monkeypatch, tmp_path) -> list:
    """The product's memory as a list, wired at both ends so what is recorded is read back."""
    import beeverforge.observability.query as query_mod

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "log"))
    rows: list = []
    monkeypatch.setattr(SINK_DOOR, lambda *a, **k: type("Sink", (), {"record": rows.append})())
    monkeypatch.setattr(query_mod, "records_of_kind", lambda project, kind, *, limit=500, **kw: [
        {"ticket": r.ticket, "role": r.role, "ts": r.ts, "extra": r.extra}
        for r in rows if r.project == project and r.kind == kind][-limit:])
    return rows


def test_what_a_stopped_turn_left_is_not_recalled_into_another_conversation(monkeypatch, tmp_path):
    """The other way a model is handed what the role said: the recall across conversations."""
    _a_product_memory(monkeypatch, tmp_path)
    project = _project()
    asked = Message(project="books", conversation="C0PROD", room="C0PROD", speaker="U0CLIENT",
                    text="podemos exportar o relatório em PDF?", id="m1")
    engine.stopped_replies(project, asked, arrived=False,
                           shown="Podemos exportar o relatório em PDF, sim, porque")

    block = engine._with_elsewhere(project, "", "o relatório pode ser exportado em PDF?",
                                   own="C0OTHER", agent_name="Nina")

    assert "podemos exportar o relatório em PDF?" in block, "the person's own line is recalled"
    assert "sim, porque" not in block and "Parado" not in block, block
    assert transcript.STOPPED == engine.STOPPED


def test_what_a_stopped_turn_left_is_not_in_the_products_search(tmp_path):
    from beeverforge.memory.recall import CONVERSATION, Said
    from beeverforge.product.index.store import Index
    from beeverforge.product.index.sync import sync

    said = [Said(id=f"t:{n}", ts=f"2026-12-09T10:00:0{n}+00:00", store=CONVERSATION,
                 where="C0PROD", role="agent", actor="", text=text, kind=kind)
            for n, (text, kind) in enumerate([("Podemos exportar, sim, porque", engine.STOPPED),
                                              ("Sim: exporta em PDF.", transcript.ANSWER)])]
    index = Index("p", path=tmp_path / "index.db")

    sync(index, said=said)

    with index.open() as con:
        kept = [row[0] for row in con.execute("SELECT text FROM items WHERE kind = 'turn'")]
    assert len(kept) == 1 and "Sim: exporta em PDF." in kept[0], kept


# ── the sentence of a message that waits, and a Stop that could not be asked ────────────────────

def test_a_message_that_waits_behind_the_answer_is_told_so_in_a_sentence_of_its_own():
    assert voice.queued_status(language="en") == "queued — the answer in progress finishes first"
    for language in ("pt-BR", "pt-PT"):
        assert voice.queued_status(language=language) == (
            "na fila — a resposta em curso termina primeiro")


def test_no_table_of_sentences_is_bound_twice_in_the_voice():
    """HOW THAT SENTENCE WAS LOST: its table had the name of another one further down the module,
    which replaced it at import. No name at the top of the module is bound twice."""
    tree = parsed(Path(voice.__file__))
    seen: dict[str, int] = {}
    twice = []
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, ast.AnnAssign) else [])
        for name in [t.id for t in targets if isinstance(t, ast.Name)]:
            if name in seen:
                twice.append(f"{name} (lines {seen[name]} and {node.lineno})")
            seen[name] = node.lineno
    assert twice == []


class _Conversation:
    """The engine's handle on a conversation, failing where a test says."""

    def __init__(self, *, query=None, signal=None) -> None:
        self._query, self._signal = query, signal

    def get_workflow_handle(self, _wid, **_k):
        return self

    async def query(self, _name, *_a, **_k):
        if self._query is not None:
            raise self._query
        return {"m1": "U0ANA"}

    async def signal(self, _name, *_a, **_k):
        if self._signal is not None:
            raise self._signal


@pytest.mark.parametrize("failing", [
    {"query": TimeoutError("the query timed out")},
    {"signal": RuntimeError("the engine did not take the signal")},
])
async def test_a_stop_that_could_not_be_asked_or_sent_does_not_say_nothing_is_running(
        failing, caplog):
    with caplog.at_level("WARNING"):
        halted = await door.stop(_project(), conversation="sala", by="U0ANA",
                                 client=_Conversation(**failing))

    assert not halted.ok and halted.why == door.COULD_NOT_ASK
    assert "BEEVERFORGE_STOP_NOT_ASKED" in caplog.text


@pytest.mark.parametrize("target, stage", [
    ("/srv/app/requirements.txt", "looking"),
    ("/srv/app/src/boarding/pass.py", "looking"),
    ("/srv/app/src/shop/cards/models.py", "looking"),
    ("/srv/app/src/kanban/board/views.py", "looking"),
    ("/srv/app/src/gh/pulls/client.py", "looking"),
    ("/srv/app/src/api/requirements/base.txt", "looking"),
    ("/srv/docs/concepts/requirement-gathering.md", "looking"),
    ("/srv/facts/pulls/12.md", "board"),
    ("/srv/facts/cards/12.md", "board"),
    ("/srv/docs/requirements/REQ-0007.md", "requirements"),
    ("/srv/facts/board.md", "board"),
])
def test_a_tools_stage_is_read_off_exact_names_and_not_a_word_inside_one(target, stage):
    assert streaming.stage_of("Read", target) == stage


# ── what the second local review found ──────────────────────────────────────────────────────────

LEAK = "O Carlos disse em privado que quer cancelar o contrato em março por causa do preço alto"


def _private_material_in_play(monkeypatch):
    memory_of_the_turn = confidence.Memory(
        held_block="## Held in confidence\n- há preocupação com o preço",
        held=("há preocupação com o preço",),
        private=("quero cancelar o contrato em março por causa do preço alto",),
        names=frozenset({"carlos"}))
    monkeypatch.setattr(engine, "_memory_of_the_turn", lambda ex, *, before: memory_of_the_turn)


def test_an_answer_checked_before_it_is_sent_is_not_shown_while_it_is_written(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    """PRIVATE MATERIAL IN PLAY (ADR-0060): a reply that fails the check is never sent. Its text
    was streamed to the conversation, partial by partial, before the check read it."""
    _private_material_in_play(monkeypatch)
    module = _Module(tmp_path, _harness(tmp_path, [
        (0.0, _message_start()), (0.05, _delta(LEAK)), (0.2, _assistant(LEAK)),
        (0.0, _result(LEAK))]), _Staged())
    partials: list[str] = []

    said = engine.turn(_project(), Message(project="books", conversation="C0PROD", room="C0PROD",
                                           speaker="U0CLIENT", text="e o contrato?", id="m1"),
                       module=module, partial=partials.append)

    assert [r.text for r in said if r.kind != "receipt"] == [confidence.held_back(LANG)]
    assert partials == [], "the text the check held back had already been streamed"


def test_a_stop_while_a_checked_answer_is_written_keeps_nothing_of_it(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    _private_material_in_play(monkeypatch)
    pidfile = tmp_path / "pid"
    module = _Module(tmp_path, _harness(tmp_path, [(0.0, _message_start()), (0.05, _delta(LEAK))],
                                        then_sleep=60, pidfile=pidfile), _Staged())
    stopper = stop.TurnStop()
    thread, out = _turn_in_a_thread(_project(), module, stopper, lambda _t: None,
                                    text="e o contrato?")
    _wait(lambda: pidfile.exists() and pidfile.read_text().strip())
    time.sleep(0.4)

    stopper.request("ana")
    thread.join(15)

    assert [r.text for r in out["replies"] if r.kind != "receipt"] == [voice.stopped(language=LANG)]
    assert all("Carlos" not in r["text"] for r in memory.rows), memory.rows


def test_the_factorys_own_question_to_the_role_is_not_streamed_as_an_answer(tmp_path, metered):  # noqa: F811
    envelope = '{"settled": true, "record": "Page size A4.", "person": "Tamanho A4."}'
    module = _Module(tmp_path, _harness(tmp_path, [
        (0.0, _message_start()), (0.05, _delta(envelope)), (0.1, _assistant(envelope)),
        (0.0, _result(envelope))]), _Staged())
    partials: list[str] = []
    halt = stop.TurnStop()

    with streaming.partials(partials.append), stop.holding(halt):
        engine.consult(_project(), "Qual o tamanho da página?", module=module)

    assert partials == [] and halt.shown == ""


class _Drafts(_Module):
    def draft(self, request, *, asked_by=""):
        return ProductAnswer(ok=True, text="", draft=RequirementDraft(
            title="Exportar o relatório em PDF", why="o cliente pede",
            must_be_true=["o relatório é exportado em PDF"]))

    def next_requirement_number(self):
        return 7


def test_a_stop_heard_once_the_proposal_is_staged_is_too_late_and_says_nothing_false(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    """THE STOP IS HEARD AT THE MODEL CALLS AND AT THE STAGING DOOR, and one heard after the
    staging door is too late: the turn says what it did, the proposal and its question. A
    checkpoint after the turn's last step said "Stopped. Nothing was recorded." over the proposal
    it had just staged, and the next "yes" wrote a requirement the person had never read."""
    text = "Posso registrar isto como requisito?\n\n[[PEDIDO]]"
    module = _Drafts(tmp_path, _harness(tmp_path, [(0.0, _assistant(text)), (0.0, _result(text))]),
                     _Staged())
    stopper, real = stop.TurnStop(), staging._sequenced

    def _the_stop_is_heard_as_the_proposal_is_written(*a, **k):
        stopper.request("ana")
        return real(*a, **k)

    monkeypatch.setattr(staging, "_sequenced", _the_stop_is_heard_as_the_proposal_is_written)
    thread, out = _turn_in_a_thread(_project(), module, stopper, lambda _t: None)
    thread.join(20)

    said = [r for r in out["replies"] if r.kind != "receipt"]
    assert staging.pending_for(staging.key_for("C0PROD", "U0CLIENT"), project=_project())
    assert voice.stopped(language=LANG) not in [r.text for r in said]
    assert any(r.options for r in said), "the proposal was staged and its question not asked"


def test_a_turn_that_was_stopped_asks_no_model_for_the_conversations_summary(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    asked: list = []
    monkeypatch.setattr(engine, "thread_memory_headroom", lambda: 0)
    monkeypatch.setattr(engine, "_keep_the_thread", lambda *a, **k: asked.append(a))
    module = _Module(tmp_path, _harness(tmp_path, [(0.0, _tool("Read", file_path="x"))],
                                        then_sleep=60), _Staged())
    stopper = stop.TurnStop()
    thread, out = _turn_in_a_thread(_project(), module, stopper, lambda _t: None)
    time.sleep(0.8)

    stopper.request("ana")
    thread.join(15)

    assert [r.text for r in out["replies"] if r.kind != "receipt"] == [voice.stopped(language=LANG)]
    assert asked == [], "a stopped turn asked a model for the conversation's summary"


class _SettlesAnAcceptance(_Module):
    """"Não funcionou": the delivery's verdict is recorded in the ledger, as the real module
    records it, then a defect is staged for it."""

    def settle_acceptance(self, text, **_kw):
        from beeverforge.memory import store as loop_store
        from beeverforge.memory.ledger import ACCEPTANCE, open_loop

        loop_store.write("books", [open_loop(ACCEPTANCE, "#12", owner="po", ts="t", about="C0")],
                         sink=SimpleNamespace(record=lambda row: True))
        return "did-not-work", SimpleNamespace(context={"issues": "#12", "title": "PDF"}), False


def test_a_stop_after_the_turn_recorded_a_verdict_says_what_was_recorded_stays(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    stopper = stop.TurnStop()
    module = _SettlesAnAcceptance(tmp_path, "unused", _Staged())
    monkeypatch.setattr(engine, "_maybe_release", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_violated_promise",
                        lambda loop, module: stopper.request("ana") or "")

    thread, out = _turn_in_a_thread(_project(), module, stopper, lambda _t: None,
                                    text="não funcionou")
    thread.join(15)

    assert [r.text for r in out["replies"] if r.kind != "receipt"] == [
        voice.stopped(language=LANG, wrote=True)]
