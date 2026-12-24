"""On the product chat's socket, every frame about a conversation names it (#239), so a client that
follows several routes each one without keeping which subscription it came after."""

# ruff: noqa: F811 — `chat` is a fixture, imported by name

from __future__ import annotations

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
        say(ana, "qual é o estado")
        then = until(ana, answered("qual é o estado"))

    frames = opened + then
    assert {"subscribed", "history", "ack", "reply"} <= {f["kind"] for f in frames}
    assert {f["conversation"] for f in frames} == {"person:ana"}
    for at, frame in enumerate(frames):
        events.validate(events.from_frame("/api/product/stream", frame, id=str(at),
                                          at="2026-01-01T00:00:00+00:00",
                                          product=frame.get("product")
                                          or ("books" if frame["kind"] in events.PRODUCT_KINDS
                                              else None)))
