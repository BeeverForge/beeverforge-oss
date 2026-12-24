"""What the panel is handed while the role writes, and how a person stops it (#1030, #1016).

THE FRAMES. While a turn runs, the socket carries two kinds the page may ignore — a page that
ignores them still works, because the final `reply` frame is exactly what it always was:

  · `reply_partial` — `conversation`, `turn` (the id of the message being answered), `text` (what
    has been written so far, whole: a frame lost is a frame the next one makes up for) and `n` (it
    only grows);
  · `status` — `conversation`, `turn` and ONE plain line in the person's language: what the role
    is doing ("lendo os requisitos", "escrevendo a resposta"), or that a message is queued.

Both are offered to every subscriber and ASKED, like a reply: a private conversation's reach only
its owner, a room's only whoever may read it. Neither carries a path, a tool name or a person.

THE STOP. `product_stop` is a row of the action layer; the socket's `stop` message is how the page
says it. Only the person whose message is being answered, or an admin, is heard.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from beeverforge.api.product_chat import (
    ProductChat,
    Subscriber,
    _Watch,
    frames_of,
    presence_for,
)
from tests import test_the_panel_is_a_chat as bench
from tests.test_the_panel_is_a_chat import ANA, BRUNO, _open, subscribe, until

#: the bench's own fixture — the engine, the memory and the role stood in for, as that file has them
chat = bench.chat

PRODUCT = "project:acme"


def _sub(person="ana", own="person:ana", conversation="person:ana", room=False):
    return Subscriber(person=person, own=own, product=PRODUCT, project="acme",
                      conversation=conversation, may_read_room=room, frames=asyncio.Queue(),
                      held=None)


def _drain(sub) -> list[dict]:
    out = []
    while not sub.frames.empty():
        out.append(sub.frames.get_nowait()[1])
    return out


def _raw(**more) -> dict:
    return {"running": True, "fast": 0, "waiting": [], "working": 1, "stage": "", **more}


def _watch(hub, conversation="person:ana") -> _Watch:
    return _Watch(hub, PRODUCT, conversation)


def test_the_text_so_far_is_handed_as_a_reply_partial_once_per_change():
    hub, sub = ProductChat(), _sub()
    hub._subs.add(sub)
    watch = _watch(hub)
    first = _raw(partial={"turn": "m1", "text": "Podemos ", "n": 1})
    second = _raw(partial={"turn": "m1", "text": "Podemos exportar", "n": 2})
    for raw in (first, first, second, second):
        watch._present(raw)
    partials = [f for f in _drain(sub) if f["kind"] == "reply_partial"]
    assert partials == [
        {"kind": "reply_partial", "conversation": "person:ana", "turn": "m1",
         "text": "Podemos ", "n": 1},
        {"kind": "reply_partial", "conversation": "person:ana", "turn": "m1",
         "text": "Podemos exportar", "n": 2}]


def test_the_status_is_one_line_handed_when_it_changes_and_cleared_with_the_turn():
    hub, sub = ProductChat(), _sub()
    hub._subs.add(sub)
    watch = _watch(hub)
    for raw in (_raw(stage="lendo os requisitos", turn="m1"),
                _raw(stage="lendo os requisitos", turn="m1"),
                _raw(stage="escrevendo a resposta", turn="m1"),
                {"running": False, "fast": 0, "waiting": [], "working": 0, "stage": ""}):
        watch._present(raw)
    statuses = [f for f in _drain(sub) if f["kind"] == "status"]
    assert [(f["turn"], f["text"]) for f in statuses] == [
        ("m1", "lendo os requisitos"), ("m1", "escrevendo a resposta"), ("m1", "")]
    assert all(f["conversation"] == "person:ana" for f in statuses)


def _open_watch(hub, conversation="person:ana"):
    """A reader of the conversation that has already read it once, as one a subscriber joins."""
    watch = _watch(hub, conversation)
    watch.primed.set()
    watch.task = asyncio.ensure_future(asyncio.sleep(30))
    hub._watches[(PRODUCT, conversation)] = watch
    return watch


async def test_a_subscriber_who_joins_mid_turn_is_handed_the_last_status_and_the_text_so_far():
    """A second tab, or a reconnect before the dead socket was dropped, joins a watch that is
    already past the frames the first subscriber saw: the frames are handed once per CHANGE, so
    without a replay the newcomer sees nothing until the next word."""
    hub, early = ProductChat(), _sub()
    hub._subs.add(early)
    watch = _open_watch(hub)
    try:
        watch._present(_raw(stage="escrevendo a resposta", turn="m1",
                            partial={"turn": "m1", "text": "Podemos exportar", "n": 2}))
        late = _sub()
        late.held = []
        await hub.subscribe(late)
        kinds = [f["kind"] for f in late.held]
        assert {"status", "reply_partial"} <= set(kinds), kinds
        partial = next(f for f in late.held if f["kind"] == "reply_partial")
        assert partial == {"kind": "reply_partial", "conversation": "person:ana", "turn": "m1",
                           "text": "Podemos exportar", "n": 2}
        status = next(f for f in late.held if f["kind"] == "status")
        assert (status["turn"], status["text"]) == ("m1", "escrevendo a resposta")
    finally:
        watch.task.cancel()


async def test_a_subscriber_who_joins_after_the_turn_is_handed_no_stale_text_or_status():
    hub, early = ProductChat(), _sub()
    hub._subs.add(early)
    watch = _open_watch(hub)
    try:
        watch._present(_raw(stage="escrevendo a resposta", turn="m1",
                            partial={"turn": "m1", "text": "Podemos", "n": 1}))
        watch._present({"running": False, "fast": 0, "waiting": [], "working": 0, "stage": ""})
        late = _sub()
        late.held = []
        await hub.subscribe(late)
        assert [f["kind"] for f in late.held if f["kind"] in ("status", "reply_partial")] == []
    finally:
        watch.task.cancel()


async def test_what_is_replayed_to_a_newcomer_is_only_what_he_may_read():
    hub = ProductChat()
    watch = _open_watch(hub, "person:ana")
    try:
        watch._present(_raw(stage="escrevendo a resposta", turn="m1",
                            partial={"turn": "m1", "text": "Podemos", "n": 1}))
        stranger = _sub(person="bruno", own="person:bruno", conversation="person:ana")
        stranger.held = []
        await hub.subscribe(stranger)
        assert [f for f in stranger.held if f["kind"] in ("status", "reply_partial")] == []
    finally:
        watch.task.cancel()


def test_the_presence_frame_is_what_it_was_and_carries_no_text():
    raw = _raw(stage="lendo os requisitos", turn="m1",
               partial={"turn": "m1", "text": "segredo", "n": 3})
    frame = presence_for(raw, "ana")
    assert set(frame) == {"kind", "state", "ahead", "stage"}
    assert "segredo" not in json.dumps(frame)


def test_the_final_reply_frame_is_exactly_what_it_was():
    sub = _sub()
    [frame] = frames_of({"seq": 4, "type": "replies", "final": True, "replies": [
        {"text": "hello", "kind": "answer", "in_reply_to": "m1"}]}, sub)
    # `filed` JOINED THE FRAME ON PURPOSE (K3): what the answer filed into the product's documents,
    # `[]` when nothing — declared in the event models (`events.ReplyData.filed`) and the schema
    # `batch` JOINED IT ON PURPOSE TOO: several decisions of one kind proposed as one, `None` when the
    # reply proposes none — declared in the event models (`events.ReplyData.batch`) and the schema
    # `performed` TOO (the sandbox check of 2026-12-12): what a person's yes performed, card by
    # card, `[]` when the reply performed nothing (`events.ReplyData.performed`)
    assert set(frame) == {"kind", "seq", "id", "text", "type", "in_reply_to", "options", "proposal",
                          "final", "took_s", "filed", "batch", "performed"}
    assert frame["filed"] == []
    assert frame["batch"] is None and frame["performed"] == []


def test_a_partial_reaches_only_those_who_may_read_the_conversation():
    """A private conversation's text goes to its owner and to nobody else, a room's to whoever may
    read the room — the check made for every frame, not trusted from the subscription."""
    hub = ProductChat()
    owner = _sub()
    other = _sub(person="bruno", own="person:bruno", conversation="person:ana")
    elsewhere = _sub(conversation="person:bruno")
    outsider = _sub(person="eva", own="", conversation="acme", room=False)
    reader = _sub(person="bia", own="person:bia", conversation="acme", room=True)
    for s in (owner, other, elsewhere, outsider, reader):
        hub._subs.add(s)
    raw = _raw(stage="lendo o quadro", turn="m1", partial={"turn": "m1", "text": "oi", "n": 1})
    _watch(hub, "person:ana")._present(raw)
    _watch(hub, "acme")._present(raw)
    kinds = {name: sorted({f["kind"] for f in _drain(s)} - {"presence"})
             for name, s in (("owner", owner), ("other", other), ("elsewhere", elsewhere),
                             ("outsider", outsider), ("reader", reader))}
    assert kinds == {"owner": ["reply_partial", "status"], "other": [], "elsewhere": [],
                     "outsider": [], "reader": ["reply_partial", "status"]}


def test_no_path_and_no_tool_name_is_in_any_frame_the_pipe_can_make():
    from beeverforge.product import streaming, voice

    leaked = []
    for tool, target in (("Read", "/srv/turns/books/facts/requirements.md"),
                         ("Grep", "/srv/turns/books/facts/board.md"),
                         ("Glob", "/srv/docs/.okf/concepts/*.md"), ("Bash", "ls /etc")):
        for language in ("pt-BR", "en"):
            words = voice.stage_text(streaming.stage_of(tool, target), language=language)
            leaked += [w for w in ("/", tool, ".md", "srv", "turns", "okf") if w in words]
    assert leaked == []


# ── the event models ────────────────────────────────────────────────────────────────────────────

def test_the_event_models_describe_the_two_new_kinds():
    from beeverforge.api import events

    assert {"reply_partial", "status"} <= set(events.KINDS)
    assert {"reply_partial", "status"} <= set(events.PRODUCT_KINDS)
    assert {"reply_partial", "status"} <= set(events.STREAMS["/api/product/stream"])
    at = "2026-12-09T12:00:00+00:00"
    partial = events.from_frame("/api/product/stream", {
        "kind": "reply_partial", "conversation": "person:ana", "turn": "m1", "text": "oi", "n": 1},
        id="e1", at=at, product=PRODUCT)
    assert events.validate(partial).data.text == "oi"
    status = events.from_frame("/api/product/stream", {
        "kind": "status", "conversation": "person:ana", "turn": "m1", "text": "escrevendo"},
        id="e2", at=at, product=PRODUCT)
    assert events.validate(status).data.text == "escrevendo"
    with pytest.raises(Exception):  # noqa: B017 — a partial without its text is no partial
        events.validate({**partial, "data": {"conversation": "x", "turn": "m1", "n": 1}})
    with pytest.raises(Exception):  # noqa: B017 — nor one that says which turn it is about
        events.validate({**partial, "data": {"conversation": "x", "text": "oi", "n": 1}})
    with pytest.raises(Exception):  # noqa: B017 — and one is never about no product
        events.validate({**partial, "product": None})


# ── the row, and the socket's way of saying it ──────────────────────────────────────────────────

def _spy_stop(monkeypatch, *, ok=True, why="", turns=("m1",)):
    from beeverforge.product import door

    calls: list[dict] = []

    async def _stop(project, *, conversation, by, admin=False, client=None):
        calls.append({"conversation": conversation, "by": by, "admin": admin})
        return door.Halted(ok=ok, why=why, turns=tuple(turns))

    monkeypatch.setattr(door, "stop", _stop)
    return calls


async def test_the_row_stops_the_callers_own_conversation_as_the_caller(chat, monkeypatch):
    from beeverforge import actions
    from beeverforge.actions.base import Actor

    calls = _spy_stop(monkeypatch)
    by = Actor(id="bruno", via="panel", conversation="person:bruno", admin=True,
                roles=frozenset({"admin"}))
    outcome = await actions.perform("product_stop", by=by, project="books")
    assert outcome.ok, outcome.message
    # the panel gives every credential `admin`; the row asks the PRODUCT's admins, and bruno is not
    assert calls == [{"conversation": "person:bruno", "by": "bruno", "admin": False}]
    assert outcome.data["stopped"] == ["m1"]
    # ana is on the product's admin list
    ana = Actor(id="ana", via="panel", conversation="person:ana")
    await actions.perform("product_stop", by=ana, project="books")
    assert calls[-1] == {"conversation": "person:ana", "by": "ana", "admin": True}


async def test_the_row_says_why_when_it_is_not_the_callers_to_stop(chat, monkeypatch):
    from beeverforge import actions
    from beeverforge.actions.base import Actor
    from beeverforge.product import door

    _spy_stop(monkeypatch, ok=False, why=door.NOT_YOURS, turns=())
    by = Actor(id="bruno", via="panel", conversation="person:bruno")
    outcome = await actions.perform("product_stop", by=by, project="books", thread="books")
    assert not outcome.ok and outcome.code == "denied", outcome

    _spy_stop(monkeypatch, ok=False, why=door.NOTHING_TO_STOP, turns=())
    nothing = await actions.perform("product_stop", by=by, project="books", thread="books")
    assert not nothing.ok and nothing.code == "not_found", nothing

    # COULD NOT ASK IS NOT "NOTHING IS RUNNING": the turn may well be, and the row says so
    _spy_stop(monkeypatch, ok=False, why=door.COULD_NOT_ASK, turns=())
    unasked = await actions.perform("product_stop", by=by, project="books", thread="books")
    assert not unasked.ok and unasked.code == "unavailable", unasked
    assert "may still be running" in unasked.message and "nothing is being" not in unasked.message


def test_the_socket_says_stop_and_is_answered_by_an_ack(chat, monkeypatch):
    from beeverforge.api import app as api

    calls = _spy_stop(monkeypatch)
    with TestClient(api.app) as client, _open(client, ANA) as ana:
        subscribe(ana, room=False)
        ana.send_json({"kind": "stop", "id": "s1"})
        ack = until(ana, lambda f: f["kind"] == "ack" and f["id"] == "s1")[-1]
        assert ack["ok"] is True and ack["state"] == "stopping", ack
    assert [c["by"] for c in calls] == ["ana"]
    assert calls[0]["conversation"].startswith("person:ana")


def test_the_socket_refuses_a_stop_that_is_not_the_persons_to_make(chat, monkeypatch):
    from beeverforge.api import app as api
    from beeverforge.product import door

    _spy_stop(monkeypatch, ok=False, why=door.NOT_YOURS, turns=())
    with TestClient(api.app) as client, _open(client, BRUNO) as bruno:
        subscribe(bruno, room=True)
        bruno.send_json({"kind": "stop", "id": "s2"})
        ack = until(bruno, lambda f: f["kind"] == "ack" and f["id"] == "s2")[-1]
        assert ack["ok"] is False and ack["text"], ack


def test_a_message_sent_while_the_role_answers_is_told_it_is_queued(chat, monkeypatch):
    """The ack keeps its words; beside it, a status says the message is queued — for the sender's
    socket alone."""
    from beeverforge.api import app as api
    from beeverforge.product import door, voice

    async def _behind(client, wid, message_id):
        return {"state": "queued", "ahead": 1, "coalesced": False, "duplicate": False,
                "replies": []}

    monkeypatch.setattr(door, "_where", _behind)
    with TestClient(api.app) as client, _open(client, ANA) as ana:
        subscribe(ana, room=False)
        ana.send_json({"kind": "say", "id": "m-queued-1", "text": "e depois?"})
        seen = until(ana, lambda f: f["kind"] == "status" and f.get("turn") == "m-queued-1")
        assert any(f["kind"] == "ack" and f["state"] == "queued" for f in seen), seen
        status = seen[-1]
        # THE SENTENCE ITSELF: it was another table's, with a placeholder nobody filled
        assert status["text"] == voice.queued_status(language="pt-BR")
        assert "{" not in status["text"] and "/" not in status["text"]
        # …AND IN THE LANGUAGE OF THE MESSAGE, as the answer will be
        ana.send_json({"kind": "say", "id": "m-queued-2",
                       "text": "and what happens after that, please?"})
        seen = until(ana, lambda f: f["kind"] == "status" and f.get("turn") == "m-queued-2")
        assert seen[-1]["text"] == voice.queued_status(language="en")
