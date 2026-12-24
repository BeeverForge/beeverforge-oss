"""On the product chat's socket, every frame about a conversation names it (#239), so a client that
follows several routes each one without keeping which subscription it came after."""

# ruff: noqa: F811 — `chat` is a fixture, imported by name

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from beeverforge.api import events
from tests.test_the_panel_is_a_chat import (  # noqa: F401
    ANA,
    _open,
    answered,
    chat,
    say,
    subscribe,
    until,
)


def test_the_history_the_ack_and_the_reply_name_the_conversation(chat):
    from beeverforge.api import app as api

    with TestClient(api.app) as client, _open(client, ANA) as ana:
        opened = subscribe(ana, room=False)
        chat.engine.hold.clear()   # the reply comes after the acknowledgement is read
        say(ana, "qual é o estado")
        then = until(ana, lambda f: f["kind"] == "ack")
        chat.engine.hold.set()
        then += until(ana, answered("qual é o estado"))

    frames = opened + then
    assert {"subscribed", "history", "ack", "reply"} <= {f["kind"] for f in frames}
    assert {f["conversation"] for f in frames} == {"person:ana"}
    for at, frame in enumerate(frames):
        events.validate(events.from_frame("/api/product/stream", frame, id=str(at),
                                          at="2026-01-01T00:00:00+00:00",
                                          product=frame.get("product")
                                          or ("books" if frame["kind"] in events.PRODUCT_KINDS
                                              else None)))


def _required(kind: str) -> list[str]:
    """What the committed schema requires of `kind`'s data."""
    described = json.loads((Path(__file__).parent.parent / events.COMMITTED).read_text())
    return described["$defs"][events.DATA_MODELS[kind].__name__].get("required", [])


@pytest.mark.parametrize("kind", events.STREAMS["/api/product/stream"])
def test_the_schema_requires_the_conversation_where_it_is_always_written(kind):
    assert ("conversation" in _required(kind)) == (kind in events.PRODUCT_KINDS)
    field = events.DATA_MODELS[kind].model_fields.get("conversation")
    assert (field is not None) == (kind in (*events.PRODUCT_KINDS, *events.ANSWER_KINDS))


def test_an_answer_before_any_subscription_names_no_conversation(chat):
    from beeverforge.api import app as api

    with TestClient(api.app) as client, _open(client, ANA) as ana:
        ana.send_json({"kind": "say", "id": "m1", "text": "oi"})
        ana.send_json({"kind": "stop", "id": "m2"})
        ana.send_json({"kind": "subscribe", "project": "nothing"})
        frames = [ana.receive_json() for _ in range(4)]

    assert [f["kind"] for f in frames] == ["hello", "ack", "ack", "refused"]
    assert not any("conversation" in f for f in frames)
    for at, frame in enumerate(frames):
        events.validate(events.from_frame("/api/product/stream", frame, id=str(at),
                                          at="2026-01-01T00:00:00+00:00"))
