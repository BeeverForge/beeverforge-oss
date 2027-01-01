"""A message the core accepted and has not begun is in the conversation's history, as waiting.

The person is told their message was taken; the transcript records it only when its turn begins,
which may be minutes later. A page that reloads in between is handed the message from the
conversation itself, marked `waiting`, after the recorded turns.

HOW. The real app's socket, the real door, the real `product_say`, the real conversation workflow
on Temporal's test server and the real transcript. Only the role's answer (and the product module
behind it) is stood in for, so that a turn can be held for as long as a test needs it.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from temporalio import activity
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.api import events
from beeverforge.memory import transcript
from beeverforge.product import door
from beeverforge.product.key import product_key
from beeverforge.runtime.temporal import TASK_QUEUE
from beeverforge.runtime.temporal import conversation as conversation_mod
from beeverforge.runtime.temporal.activities import conversation_report
from beeverforge.runtime.temporal.conversation import ConversationWorkflow
from beeverforge.runtime.temporal.io import OverheardInput, TurnInput
from tests.test_the_panel_is_a_chat import (
    ANA,
    BRUNO,
    Role,
    _project,
    answered,
    say,
    subscribe,
    until,
)
from tests.what_the_engine_holds import opened

pytestmark = pytest.mark.owns_its_engine


class Turns:
    """What holds a turn. A text with `hold-<word>` is held inside the role, after the turn began
    and its line was recorded; one with `queue-<word>` is held before the engine begins it, as a
    turn waiting for a free slot is; one with `break` cannot be run at all."""

    def __init__(self) -> None:
        self.released: set[str] = set()
        self.in_the_role: list[str] = []
        self.taken: list[str] = []
        #: ids of the lines the conversation handed over to be kept, said to somebody else
        self.overheard: list[str] = []

    def release(self, word: str) -> None:
        self.released.add(word)

    def held(self, text: str, prefix: str) -> None:
        words = [w for w in text.split() if w.startswith(prefix)]
        while any(w not in self.released and "*" not in self.released for w in words):
            time.sleep(0.02)


class EngineThread:
    """Temporal's test server and a worker, on a loop of their own, so that the app's socket —
    which runs on the test client's loop — talks to a real conversation workflow."""

    def __init__(self, turns: Turns) -> None:
        self.turns = turns
        self.target = ""
        self.ready = threading.Event()
        self.done = threading.Event()
        self.no_worker = threading.Event()
        self.worker_gone = threading.Event()
        self.failed: BaseException | None = None
        self.clients: dict = {}
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _activities(self) -> list:
        turns = self.turns

        @activity.defn(name="conversation_turn")
        async def turn(inp: TurnInput) -> dict:
            from beeverforge.registry import ProjectRegistry
            from beeverforge.runtime.temporal.activities import _conversation_turn

            work = opened(inp)
            if "break" in work.text.split():
                raise ApplicationError("no worker can run it", non_retryable=True)
            turns.taken.append(work.text)

            def run():
                turns.held(work.text, "queue-")
                return _conversation_turn(ProjectRegistry().get(work.project), work)

            replies = await asyncio.to_thread(run)
            return {"replies": [r.model_dump(mode="json") for r in replies
                                if r.kind != "receipt"]}

        @activity.defn(name="conversation_overheard")
        async def overheard(inp: OverheardInput) -> dict:
            # not written to the transcript: the moment before it is kept, and for as long as a
            # test looks
            turns.overheard.append(inp.id)
            return {"kept": True}

        return [turn, overheard, conversation_report]

    def _run(self) -> None:
        async def main():
            env = await WorkflowEnvironment.start_time_skipping(
                data_converter=pydantic_data_converter)
            try:
                # unsandboxed, so that a test can shorten what the conversation keeps
                async with Worker(env.client, task_queue=TASK_QUEUE,
                                  workflows=[ConversationWorkflow],
                                  activities=self._activities(),
                                  workflow_runner=UnsandboxedWorkflowRunner()):
                    self.target = env.client.service_client.config.target_host
                    self.ready.set()
                    while not (self.done.is_set() or self.no_worker.is_set()):
                        await asyncio.sleep(0.05)
                self.worker_gone.set()
                while not self.done.is_set():
                    await asyncio.sleep(0.05)
            finally:
                await env.shutdown()

        try:
            asyncio.run(main())
        except BaseException as exc:  # noqa: BLE001 — carried to the test
            self.failed = exc
            self.ready.set()

    async def client(self) -> Client:
        loop = asyncio.get_running_loop()
        if loop not in self.clients:
            self.clients[loop] = await Client.connect(self.target,
                                                      data_converter=pydantic_data_converter)
        return self.clients[loop]

    def call(self, what):
        """Run `what(client)` from the test's own thread."""
        async def go():
            return await what(await Client.connect(self.target,
                                                   data_converter=pydantic_data_converter))

        return asyncio.run(go())


@pytest.fixture
def bench(monkeypatch, tmp_path):
    from beeverforge.actions import catalog
    from beeverforge.api import product_chat
    from beeverforge.product import module as product_module
    from beeverforge.registry import ProjectRegistry
    from beeverforge.roles import session as role_session

    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_DEBOUNCE_SECONDS", "0")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TURN_BOUND_SECONDS", "60")
    project = _project("books", "acme/books-docs", "acme/books")
    ProjectRegistry(path).add(project)
    # a second registry project of the SAME product: a person's own conversation is one for both
    ProjectRegistry(path).add(_project("books-api", "acme/books-docs", "acme/books-api"))
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", f"{ANA}:ana:Ana,{BRUNO}:bruno:Bruno")
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    monkeypatch.delenv("BEEVERFORGE_PRODUCT_TOKENS", raising=False)

    turns = Turns()
    engine = EngineThread(turns)
    engine.thread.start()
    assert engine.ready.wait(60) and engine.failed is None, engine.failed

    async def _connected():
        return await engine.client(), None

    def role_answers(ex, **_kw) -> str:
        turns.in_the_role.append(ex.text)
        turns.held(ex.text, "hold-")
        return f"resposta a: {ex.text}"

    monkeypatch.setattr(door, "_engine", engine.client)
    monkeypatch.setattr(catalog, "_connected", _connected)
    monkeypatch.setattr(product_module, "ProductModule", Role)
    monkeypatch.setattr(role_session, "answer", role_answers)
    monkeypatch.setattr(product_chat, "BUSY_TICK", 0.02)
    monkeypatch.setattr(product_chat, "IDLE_TICK", 0.05)

    from beeverforge.api import app as api

    with TestClient(api.app) as client:
        try:
            yield SimpleNamespace(client=client, engine=engine, turns=turns, project=project)
        finally:
            turns.release("*")
    engine.done.set()
    engine.thread.join(20)


# ── what a test does ────────────────────────────────────────────────────────────────────────────

@contextlib.contextmanager
def page(bench, token: str = ANA, *, room: bool = False, project: str = "books"):
    """A page that has just been opened (or reloaded): its socket, and the history it was handed."""
    with bench.client.websocket_connect(
            "/api/product/stream", headers={"authorization": f"Bearer {token}"}) as ws:
        ws.history = subscribe(ws, project, room=room)[-1]
        assert ws.history["kind"] == "history", ws.history
        yield ws


def history(bench, token: str = ANA, *, room: bool = False) -> list[dict]:
    with page(bench, token, room=room) as ws:
        return ws.history["turns"]


def taken(ws, text: str) -> str:
    """Send, and wait until the core says it took the message."""
    sid = say(ws, text)
    ack = until(ws, lambda f: f["kind"] == "ack" and f["id"] == sid)[-1]
    assert ack["ok"], ack
    return sid


def exchanged(ws, text: str) -> str:
    """Send, and wait for the answer. A turn nothing holds may answer before the send is
    acknowledged, so the answer is all that is waited for."""
    sid = say(ws, text)
    until(ws, answered(text))
    return sid


def eventually(ready, *, within: float = 10.0) -> None:
    deadline = time.monotonic() + within
    while not ready():
        assert time.monotonic() < deadline, "waited and it never happened"
        time.sleep(0.02)


def waiting(turns: list[dict]) -> list[str]:
    return [t["id"] for t in turns if t.get("waiting")]


def of(turns: list[dict], sid: str) -> list[dict]:
    return [t for t in turns if t["id"] == sid and t["role"] == "person"]


# ── the gap between taken and begun ─────────────────────────────────────────────────────────────

def test_a_message_sent_while_another_turn_runs_is_in_the_history_once_waiting_then_recorded(
        bench):
    with page(bench) as ws:
        first = taken(ws, "the first hold-a")
        eventually(lambda: bench.turns.in_the_role)
        second = taken(ws, "the second hold-b")

        seen = history(bench)
        assert [t["id"] for t in seen] == [first, second]
        assert waiting(seen) == [second]
        entry = seen[-1]
        assert (entry["role"], entry["actor"], entry["mine"]) == ("person", "ana", True)
        assert entry["text"] == "the second hold-b"

        bench.turns.release("hold-a")
        eventually(lambda: len(bench.turns.in_the_role) == 2)
        seen = history(bench)
        assert waiting(seen) == []
        assert len(of(seen, second)) == 1
        assert of(seen, second)[0]["text"] == "the second hold-b"

        bench.turns.release("hold-b")
        until(ws, answered("the second hold-b"))
        seen = history(bench)
        assert waiting(seen) == []
        assert len(of(seen, second)) == 1
        assert [t["in_reply_to"] for t in seen if t["role"] == "agent"] == [first, second]


def test_a_turn_taken_and_not_yet_begun_by_the_engine_is_still_waiting(bench):
    with page(bench) as ws:
        sid = taken(ws, "me queue-a")
        eventually(lambda: bench.turns.taken)
        assert waiting(history(bench)) == [sid]
        bench.turns.release("queue-a")
        until(ws, answered("me queue-a"))
        assert waiting(history(bench)) == []
        assert len(of(history(bench), sid)) == 1


def test_messages_answered_as_one_turn_wait_one_by_one_and_are_then_told_once(bench):
    with page(bench) as ws:
        taken(ws, "the first hold-a")
        eventually(lambda: bench.turns.in_the_role)
        one = taken(ws, "one more")
        two = taken(ws, "and another hold-b")
        assert waiting(history(bench)) == [one, two]

        bench.turns.release("hold-a")
        eventually(lambda: len(bench.turns.in_the_role) == 2)
        seen = history(bench)
        # one turn, recorded under the last one's id with both texts in it
        assert waiting(seen) == []
        assert of(seen, one) == []
        assert "one more" in of(seen, two)[0]["text"]
        assert sum("one more" in t["text"] for t in seen if t["role"] == "person") == 1


# ── the conversation says what waits, not what this read happens to hold ────────────────────────

def _asked_where(monkeypatch) -> list[str]:
    """Every id the conversation is asked about from here on."""
    asked: list[str] = []
    real = door._where

    async def _where(client, wid, message_id, **kw):
        asked.append(message_id)
        return await real(client, wid, message_id, **kw)

    monkeypatch.setattr(door, "_where", _where)
    return asked


def test_an_old_answered_message_off_the_page_and_out_of_the_outbox_is_not_waiting(
        bench, monkeypatch):
    monkeypatch.setattr(conversation_mod, "OUTBOX", 2)
    real = transcript.page
    monkeypatch.setattr(transcript, "page", lambda *a, **kw: real(*a, **{**kw, "limit": 4}))
    with page(bench, room=True) as room, page(bench, BRUNO, room=True) as bruno:
        old = exchanged(room, "@Nina said once")
        for n in range(3):
            exchanged(bruno, f"@Nina later {n}")

    seen = history(bench, room=True)
    assert of(seen, old) == []
    assert waiting(seen) == []


def test_a_message_in_line_is_listed_when_a_later_one_of_the_same_person_began_first(bench):
    """Turns are one speaker's on one registry project, so what a person wrote through a second
    one waits while a later message of theirs is taken up with an earlier one."""
    with page(bench) as books, page(bench, project="books-api") as api:
        taken(books, "the first hold-a")
        eventually(lambda: bench.turns.in_the_role)
        taken(api, "through the api")
        behind = taken(books, "through books")
        taken(api, "api again hold-b")
        bench.turns.release("hold-a")
        eventually(lambda: len(bench.turns.in_the_role) == 2)

        assert waiting(history(bench)) == [behind]


def test_a_message_whose_place_could_not_be_read_is_not_listed_and_the_turns_still_come(
        bench, monkeypatch):
    with page(bench) as ws:
        first = taken(ws, "the first hold-a")
        eventually(lambda: bench.turns.in_the_role)
        taken(ws, "behind it")

        async def _unread(*_a, **_k):
            return None

        monkeypatch.setattr(door, "_where", _unread)
        assert [t["id"] for t in history(bench)] == [first]


def test_the_conversation_is_asked_about_nothing_but_what_may_wait(bench, monkeypatch):
    with page(bench) as ws:
        exchanged(ws, "a turn")
        asked = _asked_where(monkeypatch)
        history(bench)
        assert asked == []

        taken(ws, "the first hold-a")
        eventually(lambda: len(bench.turns.in_the_role) == 2)
        behind = taken(ws, "behind it")
        asked.clear()
        history(bench)
        assert asked == [behind]


def test_a_turn_past_its_bound_and_not_yet_begun_is_still_waiting(bench, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TURN_BOUND_SECONDS", "0.2")
    with page(bench) as ws:
        sid = taken(ws, "me queue-a")
        eventually(lambda: bench.turns.taken)
        eventually(lambda: bench.engine.call(lambda c: c.get_workflow_handle(
            door.workflow_id(product_key(bench.project), ws.history["conversation"])
        ).query("where", sid))["state"] == "answered")

        assert waiting(history(bench)) == [sid]


def test_a_turn_past_its_bound_is_still_waiting_when_a_later_one_of_the_person_began_first(
        bench, monkeypatch):
    """Turns past their bound wait for a free slot in no order, so a later one may get it."""
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TURN_BOUND_SECONDS", "0.2")
    with page(bench) as ws:
        first = taken(ws, "me queue-a")
        eventually(lambda: bench.turns.taken)
        exchanged(ws, "and then")

        assert waiting(history(bench)) == [first]


def test_a_message_answered_while_the_history_is_read_is_told_once(bench, monkeypatch):
    with page(bench) as ws:
        sid = taken(ws, "me queue-a")
        eventually(lambda: bench.turns.taken)
        real, reads = transcript.page, []

        def _page(*a, **kw):
            found = real(*a, **kw)
            if not reads:
                # the turn runs to its end between this read and the asking
                bench.turns.release("queue-a")
                eventually(lambda: any(t.role == "agent" for t in real(*a, **kw)[0]))
                eventually(lambda: bench.engine.call(lambda c: c.get_workflow_handle(
                    door.workflow_id(product_key(bench.project), ws.history["conversation"])
                ).query("where", sid))["state"] == "answered")
            reads.append(1)
            return found

        monkeypatch.setattr(transcript, "page", _page)
        seen = history(bench)
        assert len(of(seen, sid)) == 1 and waiting(seen) == []


def test_a_live_frame_of_a_message_the_history_carried_is_not_said_again(bench):
    from beeverforge.api import product_chat

    sub = product_chat.Subscriber(person="ana", own="", product="p", project="books",
                                  conversation="books", may_read_room=True,
                                  frames=asyncio.Queue())
    sub.echoes = product_chat._echoes([
        {"role": "person", "id": f"w{n}", "in_reply_to": "", "text": "same", "waiting": True}
        for n in range(product_chat.ECHO_TURNS + 3)])
    sub.echo_until = time.monotonic() + 10
    assert product_chat.ProductChat._an_echo(sub, {"kind": "said", "id": "w0", "text": "same"})
    assert not product_chat.ProductChat._an_echo(sub, {"kind": "said", "id": "new",
                                                       "text": "same"})


# ── who is shown it ─────────────────────────────────────────────────────────────────────────────

def test_in_the_room_everybody_who_reads_it_is_shown_it_and_a_private_one_its_owner_alone(bench):
    with page(bench, room=True) as room, page(bench) as alone:
        taken(room, "@Nina the first hold-a")
        eventually(lambda: bench.turns.in_the_role)
        in_room = taken(room, "@Nina in the room")
        in_private = taken(alone, "only me hold-b")
        eventually(lambda: len(bench.turns.in_the_role) == 2)
        behind = taken(alone, "only me, behind")

        brunos_room = history(bench, BRUNO, room=True)
        assert waiting(brunos_room) == [in_room]
        assert brunos_room[-1]["mine"] is False and brunos_room[-1]["actor"] == "ana"
        brunos_own = history(bench, BRUNO)
        assert brunos_own == []
        assert waiting(history(bench)) == [behind]
        assert in_private not in waiting(history(bench))


def test_a_line_the_room_said_to_somebody_else_is_never_waiting_nor_asked_about(
        bench, monkeypatch):
    with page(bench, room=True) as room:
        aside = taken(room, "lunch at noon?")
        eventually(lambda: bench.turns.overheard == [aside])

    asked = _asked_where(monkeypatch)
    seen = history(bench, BRUNO, room=True)
    assert [t["id"] for t in seen] == []
    assert asked == []


def test_a_message_the_conversation_says_it_only_overheard_is_not_listed(bench, monkeypatch):
    with page(bench) as ws:
        first = taken(ws, "the first hold-a")
        eventually(lambda: bench.turns.in_the_role)
        taken(ws, "behind it")

        async def _overheard(*_a, **_k):
            return {"state": "overheard"}

        monkeypatch.setattr(door, "_where", _overheard)
        assert [t["id"] for t in history(bench)] == [first]


# ── one that is dropped does not wait for ever ──────────────────────────────────────────────────

def test_a_message_whose_turn_could_not_be_run_does_not_stay_waiting(bench):
    with page(bench) as ws:
        sid = say(ws, "break")
        until(ws, lambda f: f["kind"] == "reply" and f["in_reply_to"] == sid)
        assert waiting(history(bench)) == []


def test_a_conversation_that_was_closed_keeps_nothing_waiting(bench):
    with page(bench) as ws:
        key = ws.history["conversation"]
        taken(ws, "the first hold-a")
        eventually(lambda: bench.turns.in_the_role)
        sid = taken(ws, "behind it")
    assert waiting(history(bench)) == [sid]

    wid = door.workflow_id(product_key(bench.project), key)
    bench.engine.call(lambda client: client.get_workflow_handle(wid).terminate())
    assert waiting(history(bench)) == []


# ── the history is never lost to it ─────────────────────────────────────────────────────────────

def test_an_engine_that_cannot_say_what_waits_still_gives_the_history(bench, monkeypatch):
    from beeverforge.api import product_chat

    with page(bench) as ws:
        sid = exchanged(ws, "a turn")

    async def _unreachable(*_a, **_k):
        raise RuntimeError("the engine is not answering")

    monkeypatch.setattr(product_chat.ProductChat, "said_since", _unreachable)
    assert len(of(history(bench), sid)) == 1


def test_a_history_is_not_held_by_a_read_of_what_waits_that_never_answers(bench, monkeypatch):
    from beeverforge.api import product_chat

    with page(bench) as ws:
        sid = exchanged(ws, "a turn")

    async def _never(*_a, **_k):
        await asyncio.Event().wait()

    monkeypatch.setattr(product_chat.ProductChat, "said_since", _never)
    started = time.monotonic()
    assert len(of(history(bench), sid)) == 1
    assert time.monotonic() - started < product_chat.WAITING_WITHIN + 1.5


def test_with_no_worker_the_socket_that_knows_it_asks_nothing_more(bench, monkeypatch):
    from beeverforge.api import product_chat

    with page(bench) as ws:
        sid = exchanged(ws, "a turn")
    bench.engine.no_worker.set()
    assert bench.engine.worker_gone.wait(30)
    asked = _asked_where(monkeypatch)
    reads = []

    async def _read(*_a, **_k):
        reads.append(1)
        return []

    monkeypatch.setattr(product_chat.ProductChat, "said_since", _read)
    started = time.monotonic()
    seen = history(bench)
    took = time.monotonic() - started
    print(f"SUBSCRIBE_WITH_NO_WORKER {took:.2f}s")
    assert len(of(seen, sid)) == 1
    assert (reads, asked) == ([], [])
    assert took < 4.0


# ── what it says is in the published contract ───────────────────────────────────────────────────

def test_the_history_frame_with_a_waiting_entry_is_one_the_contract_describes(bench):
    with page(bench) as ws:
        taken(ws, "the first hold-a")
        eventually(lambda: bench.turns.in_the_role)
        taken(ws, "behind it")
    with page(bench) as ws:
        frame = dict(ws.history)
    read = events.validate(events.from_frame(
        "/api/product/stream", frame, id="1", at="2026-01-01T00:00:00+00:00",
        project="books", product=product_key(bench.project)))
    assert [t.waiting for t in read.data.turns] == [None, True]


# ── its files ───────────────────────────────────────────────────────────────────────────────────

def test_a_waiting_message_shows_its_files_as_the_recorded_turn_will(bench):
    sent = bench.client.post("/api/product/books/attachments?room=0", content=b"a note\n",
                             headers={"authorization": f"Bearer {ANA}",
                                      "x-attachment-name": "note.txt"}).json()
    assert sent["ok"], sent
    with page(bench) as ws:
        taken(ws, "the first hold-a")
        eventually(lambda: bench.turns.in_the_role)
        sid = "with-a-file-0001"
        ws.send_json({"kind": "say", "id": sid, "text": "see it", "attachments": [sent["id"]]})
        until(ws, lambda f: f["kind"] == "ack" and f["id"] == sid and f["ok"])

        before = of(history(bench), sid)[0]
        bench.turns.release("hold-a")
        until(ws, answered("see it"))
        after = of(history(bench), sid)[0]
        assert before["waiting"] is True and "waiting" not in after
        assert before["attachments"] == after["attachments"]
        assert before["attachments"][0]["name"] == "note.txt"
