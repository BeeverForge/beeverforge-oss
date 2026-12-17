"""A needs-action conversation always answers (ADR-0051 D14 as amended; #1033).

WHAT HAPPENED. A person wrote their answer, with a file, in the needs-action conversation the
platform had opened to ask them something. Nothing came back — no reply, no acknowledgement — twice.
A needs-action conversation is a shared conversation (`room:<id>`, `product/shared.py`); the room
rule said a message there that does not mention the role is OVERHEARD, and the panel's socket says
`mentioned=false` for a message that names nobody. So `product_say` answered `state: overheard` and
no turn ran. The proof of the feature had called the row directly, where calling the row names the
role: the panel's path was never exercised.

THE RULE PINNED HERE. A conversation the platform opened TO ASK somebody something is a conversation
with the role: every message in it from a person who may answer is addressed to the role, whatever
it mentions. It is decided where addressing is decided — the door, from what the conversation IS —
never from a flag a page sends. And no door answers a person with silence: a message a real room
only overhears is acknowledged as overheard, which a page can show.

  1. the core's definition has a fourth way, `asked`, and the conversation reads an arrival by it;
  2. the door says `asked` from the conversation's registry and who may answer in it, and only there;
  3. THROUGH THE SOCKET (`api/product_chat.py`): a message with no mention in a needs-action
     conversation starts a turn and is answered with the confirmation; in an ordinary room it is
     overheard and the acknowledgement says so;
  4. on the conversation workflow as it ships.
"""
# ruff: noqa: F811 — the fixtures are imported by name from the two benches they belong to

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from beeverforge.product import addressing, door, shared, voice
from beeverforge.product.engine import Message
from beeverforge.product.key import product_key
from beeverforge.runtime.temporal.io import Arrival
from tests.test_no_vendor_in_the_core import (  # noqa: F401 — fixtures, by name
    AGENT,
    LANG,
    QUICK,
    _kept_worker,
    _settled,
    books,
    env,
    table,
)
from tests.test_the_one_door import _Worker
from tests.test_the_panel_is_a_chat import (  # noqa: F401 — the socket's bench, by name
    ANA,
    BRUNO,
    CARLA,
    Conversations,
    _open,
    chat,
    say,
    subscribe,
    until,
)

ANSWER = "o pacote está anexado, é a versão 3"


def _action(product: str, *, card: str = "134", requester: str = "bruno",
            settled: bool = False) -> str:
    """A needs-action conversation the platform opened to ask `requester` about `card`."""
    key = shared.action_key(product, f"card:{card}")
    shared.ensure_action(product, key, name=f"#{card} Pacote", by="techlead",
                         about={"card": card, "requirement": "8", "group": "now",
                                "kind": "document", "question": "Qual pacote o cartão usa?",
                                "questions": ["Qual pacote o cartão usa?"],
                                "requester": requester, "settled_at": ""})
    if settled:
        shared.settle_action(product, key, settled_at="2026-12-11T11:00:00+00:00",
                             settled_by="techlead", settled_where="card")
    return key


# ── 1. the core's one definition, with its fourth way ──────────────────────────────────────────

@pytest.mark.parametrize("mentioned, in_reply_to, takes_part", [
    (False, "", False), (True, "", False), (False, "m1", False), (False, "m1", True)],
    ids=["names-nobody", "mentions", "replies-elsewhere", "replies-where-it-takes-part"])
def test_a_conversation_the_platform_opened_to_ask_is_addressed_to_the_role_whatever_it_mentions(
        mentioned, in_reply_to, takes_part):
    assert addressing.why_addressed(direct=False, mentioned=mentioned, in_reply_to=in_reply_to,
                                    takes_part=takes_part, asked=True) == addressing.ASKED
    assert addressing.ASKED in addressing.REASONS


def test_an_arrival_is_read_by_the_one_rule_and_an_old_one_reads_as_it_always_did():
    """The conversation reads an arrival through `why_it_is_addressed`: `asked` is carried on the
    arrival, and an arrival admitted before it existed (no `asked`) is read the way it was."""
    asked = Arrival(id="m1", project="books", conversation="room:aabbccdd", mentions_role=False,
                    asked=True)
    kept = Arrival(id="m2", project="books", conversation="room:aabbccdd", mentions_role=False)
    old = Arrival.model_validate({"id": "m3", "project": "books", "conversation": "books"})
    assert addressing.why_it_is_addressed(asked, takes_part=False) == addressing.ASKED
    assert addressing.why_it_is_addressed(kept, takes_part=False) == ""
    assert old.asked is False
    assert addressing.why_it_is_addressed(old, takes_part=False) == addressing.MENTION


# ── 2. the door decides it, from what the conversation is ──────────────────────────────────────

class _Engine:
    """An engine that takes what the door enqueues and is too slow to say where it stands."""

    def __init__(self) -> None:
        self.arrivals: list = []

    async def start_workflow(self, *_a, start_signal_args=(), **_kw):
        self.arrivals.append(start_signal_args[0])

    def get_workflow_handle(self, _wid):
        class _Slow:
            async def query(self, *_a, **_kw):
                raise TimeoutError("the conversation did not say in time")

        return _Slow()


def _said(text: str, *, conversation: str, speaker: str) -> Message:
    return Message(project="books", conversation=conversation, speaker=speaker, text=text,
                   via="panel", mentions_role=False)


async def test_the_door_says_asked_for_the_person_asked_and_an_admin_and_nobody_else(books):
    from beeverforge.product.key import product_key

    product = product_key(books)
    asking = _action(product, requester="dora@acme.example")
    chatting = shared.create(product, name="Fechamento", by="dora@acme.example")
    engine = _Engine()
    for conversation, speaker in ((asking, "dora@acme.example"), (asking, "ana@acme.example"),
                                  (asking, "eve@acme.example"), (chatting.key, "dora@acme.example"),
                                  ("books", "dora@acme.example")):
        await door.receive(_said("segue", conversation=conversation, speaker=speaker),
                           project=books, client=engine, settings=QUICK)
    assert [a.asked for a in engine.arrivals] == [True, True, False, False, False]


async def test_a_settled_needs_action_conversation_is_still_a_conversation_with_the_role(books):
    """What the conversation IS does not change when its question is settled: a person who comes
    back to it is still talking to the role."""
    from beeverforge.product.key import product_key

    asking = _action(product_key(books), requester="dora@acme.example", settled=True)
    engine = _Engine()
    await door.receive(_said("mais uma coisa", conversation=asking, speaker="dora@acme.example"),
                       project=books, client=engine, settings=QUICK)
    assert [a.asked for a in engine.arrivals] == [True]


async def test_a_room_message_the_door_knows_is_overheard_is_said_so_even_when_the_engine_is_slow(
        books):
    """NO SILENCE, AND NO GUESS. A message in a room that names nobody and replies to nothing can
    only be kept — the door knows that without the conversation, so a conversation slow to say
    where it stands does not turn "kept for the room" into "kept, an answer may come"."""
    from beeverforge.product.key import product_key

    chatting = shared.create(product_key(books), name="Fechamento", by="dora@acme.example")
    ack = await door.receive(_said("alguém viu o extrato?", conversation=chatting.key,
                                   speaker="dora@acme.example"),
                             project=books, client=_Engine(), settings=QUICK)
    assert ack.accepted and ack.state == door.OVERHEARD
    assert ack.text == voice.overheard(language=LANG, agent_name=AGENT)


# ── 3. through the socket, as the panel sends it ───────────────────────────────────────────────

class _Addressing(Conversations):
    """The socket's engine stood in for, reading every arrival by THE CONVERSATION'S OWN RULE
    (`addressing.why_it_is_addressed`, the call `ConversationWorkflow.hear` makes): a message not
    addressed to the role is kept and answered `overheard`, as the workflow answers it."""

    def __init__(self) -> None:
        super().__init__()
        self.kept: set[str] = set()

    async def start_workflow(self, workflow, arg, *, id, task_queue, start_signal=None,
                             start_signal_args=(), **kw):
        arrival = start_signal_args[0]
        if not addressing.why_it_is_addressed(arrival, takes_part=False):
            self.kept.add(arrival.id)
            self.arrivals.append(arrival)
            return
        await super().start_workflow(workflow, arg, id=id, task_queue=task_queue,
                                     start_signal=start_signal,
                                     start_signal_args=start_signal_args, **kw)

    def get_workflow_handle(self, wid):
        handle, engine = super().get_workflow_handle(wid), self

        class _Handle:
            async def query(self, name, arg, **kw):
                if name == "where" and arg in engine.kept:
                    return {"state": "overheard", "ahead": 0, "coalesced": False,
                            "duplicate": False, "replies": []}
                if name == "where":
                    return {"state": "queued", "ahead": 0, "coalesced": False,
                            "duplicate": False, "replies": []}
                return await handle.query(name, arg, **kw)

        return _Handle()


@pytest.fixture
def asked(chat, monkeypatch):
    """The panel's bench, with the engine reading each arrival by the conversation's rule, and the
    model that composes an answer for the Tech Lead standing in: the person's words settle it."""
    from beeverforge.actions import catalog
    from beeverforge.product import action_sessions

    engine = _Addressing()

    async def _engine():
        return engine

    async def _connected():
        return engine, None

    def _composed(_project, _module, prompt):
        import re

        latest = re.search(r"^Latest message: (.*)$", prompt, re.MULTILINE).group(1)
        return json.dumps({"settled": True, "record": latest, "person": latest})

    monkeypatch.setattr(door, "_engine", _engine)
    monkeypatch.setattr(catalog, "_connected", _connected)
    monkeypatch.setattr(action_sessions, "ask_the_model", _composed)
    chat.engine = engine
    return chat


def _product():
    from beeverforge.registry import ProjectRegistry

    return product_key(ProjectRegistry().get("books"))


def test_through_the_socket_a_message_naming_nobody_in_a_needs_action_conversation_is_answered(
        asked):
    """THE INCIDENT, ON THE PANEL'S PATH. Bruno is asked about card #134 and writes his answer in
    the conversation, naming nobody. The socket says `mentioned=false`, as it does for any room
    message that names nobody — and the message starts a turn, is acknowledged as heard, not as
    overheard, and is answered with the confirmation of his answer for the Tech Lead."""
    from beeverforge.api import app as api

    key = _action(_product(), requester="bruno")
    with TestClient(api.app) as client, _open(client, BRUNO) as bruno:
        frames = subscribe(bruno, thread=key)
        assert frames[-1]["kind"] == "history", frames
        sid = say(bruno, ANSWER)
        ack = until(bruno, lambda f: f["kind"] == "ack" and f["id"] == sid)[-1]
        assert ack["ok"] is True and ack["state"] != "overheard", ack
        assert ack["text"] and ack["text"] != voice.overheard(language=LANG, agent_name=AGENT)
        reply = until(bruno, lambda f: f["kind"] == "reply" and ANSWER in f["text"]
                      and "#134" in f["text"])[-1]
    [arrival] = [a for a in asked.engine.arrivals if a.text == ANSWER]
    assert arrival.mentions_role is False and arrival.asked is True
    assert ANSWER in reply["text"]


def test_through_the_socket_an_admin_answering_in_the_conversation_is_answered_too(asked):
    """A product admin reads the conversation and talks in it, and is answered: heard, never
    overheard, and replied to. What they say is a turn of the conversation — ONLY THE PERSON ASKED
    GIVES THE TECH LEAD THE ANSWER (#1094, the review of the needs-action conversation), so it is
    never staged as the answer to card #134."""
    from beeverforge.api import app as api

    key = _action(_product(), requester="bruno")
    with TestClient(api.app) as client, _open(client, ANA) as ana:
        subscribe(ana, thread=key)
        sid = say(ana, ANSWER)
        ack = until(ana, lambda f: f["kind"] == "ack" and f["id"] == sid)[-1]
        assert ack["ok"] is True and ack["state"] != "overheard", ack
        reply = until(ana, lambda f: f["kind"] == "reply" and f.get("in_reply_to") == sid
                      and f.get("final"))[-1]
    assert "#134" not in reply["text"], "an admin's words were staged as the answer for the TL"


def test_through_the_socket_a_message_naming_nobody_in_an_ordinary_room_is_overheard_and_said_so(
        asked):
    """The room rule still holds where it belongs: in a conversation people opened among
    themselves, a line naming nobody is kept for the room — and the person who wrote it is told so
    in the acknowledgement, which a page shows under their message. Never silence."""
    from beeverforge.api import app as api

    room = shared.create(_product(), name="Fechamento", by="bruno")
    with TestClient(api.app) as client, _open(client, BRUNO) as bruno:
        subscribe(bruno, thread=room.key)
        sid = say(bruno, "alguém viu o extrato?")
        ack = until(bruno, lambda f: f["kind"] == "ack" and f["id"] == sid)[-1]
    assert ack["ok"] is True and ack["state"] == "overheard", ack
    assert ack["text"] == voice.overheard(language=LANG, agent_name=AGENT)
    assert asked.engine.kept, "the message was turned"


def test_through_the_socket_somebody_not_asked_cannot_even_open_it(asked):
    from beeverforge.api import app as api

    key = _action(_product(), requester="bruno")
    with TestClient(api.app) as client, _open(client, CARLA) as carla:
        frames = subscribe(carla, thread=key)
    assert frames[-1]["kind"] == "refused", frames


# ── 4. on the conversation workflow, as it ships ───────────────────────────────────────────────

@pytest.mark.owns_its_engine
async def test_on_the_workflow_a_message_naming_nobody_in_a_needs_action_conversation_is_turned(
        env, books, table):
    w = _Worker()
    asking = _action(product_key(books), requester="dora@acme.example")
    async with _kept_worker(env, w):
        ack = await door.receive(_said(ANSWER, conversation=asking, speaker="dora@acme.example"),
                                 project=books, client=env.client, settings=QUICK)
        stands = await _settled(env, ack)
    assert stands["state"] == "answered"
    assert [t["text"] for t in w.turns] == [ANSWER]


@pytest.mark.owns_its_engine
async def test_on_the_workflow_the_same_message_in_an_ordinary_room_is_kept(env, books, table):
    w = _Worker()
    room = shared.create(product_key(books), name="Fechamento", by="dora@acme.example")
    async with _kept_worker(env, w):
        ack = await door.receive(_said(ANSWER, conversation=room.key, speaker="dora@acme.example"),
                                 project=books, client=env.client, settings=QUICK)
        stands = await _settled(env, ack)
    assert stands["state"] == "overheard" and w.turns == []
