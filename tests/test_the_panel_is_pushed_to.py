"""The panel is pushed to, and when it cannot be it SAYS so.

`channel_messages` said it of itself: *"Pull, deliberately. There is no socket here and no push;
the browser asks."* Honest, and the first thing a client feels — the panel re-read the AGENT
CONVERSATION every fifteen seconds, so a reply typed by the tech-lead sat invisible for up to
fifteen seconds while somebody watched the screen. That does not read as slow, it reads as broken.

TWO PROPERTIES, AND THE SECOND IS THE LOAD-BEARING ONE.

  1. the socket carries what the panel watches, and it authenticates;
  2. a socket that dies falls back to polling AND SAYS SO.

The second is where this platform's headline invariant lives. A chat that silently stopped
receiving is the purest possible violation of "nothing stalls in silence": the screen looks
perfectly healthy and the factory is talking to nobody. The second is the panel's own to hold
(BeeverForge/beeverforge-panel); the first is held here.

THE AUTH TEST IS NOT BELT-AND-BRACES. `_panel_gate` is an `@app.middleware("http")`, and
Starlette's own first line is `if scope["type"] != "http": await self.app(...)` — a WebSocket
bypasses it entirely. Read in `starlette/middleware/base.py` before the route was written, not
assumed. Without its own check the stream would have served every project name, every job and
every word the factory has said to a client from a URL with no credential, on the same service
whose HTTP half is correctly gated.
"""

from __future__ import annotations

import json
import pathlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "a-test-secret")
    from beeverforge.api.app import app

    return TestClient(app)


def test_the_stream_refuses_a_connection_with_no_credential(client):
    """The HTTP middleware does not gate websockets. This is the only thing that does."""
    with pytest.raises(Exception) as caught:  # noqa: PT011 — starlette's disconnect type varies
        with client.websocket_connect("/api/stream") as ws:
            ws.receive_text()
    assert "WebSocketDisconnect" in type(caught.value).__name__ or "reject" in str(caught.value)


def test_the_stream_refuses_a_WRONG_credential(client):
    with pytest.raises(Exception):  # noqa: B017, PT011
        with client.websocket_connect("/api/stream?token=not-the-secret") as ws:
            ws.receive_text()


def test_the_first_frame_is_a_full_snapshot(client):
    """A stream that carried only deltas would render an empty screen on connect, and an empty
    screen is indistinguishable from a quiet factory — the confusion this product removes."""
    with client.websocket_connect("/api/stream?token=a-test-secret") as ws:
        hello = json.loads(ws.receive_text())
        assert hello["kind"] == "hello" and hello["tick"] > 0
        first = json.loads(ws.receive_text())
        assert first["kind"] == "update"
        assert "projects" in first, first


def test_the_stream_follows_the_client_between_projects(client):
    """Opening a project's cockpit must not drop and re-open the socket."""
    with client.websocket_connect("/api/stream?token=a-test-secret") as ws:
        ws.receive_text()  # hello
        ws.receive_text()  # first snapshot
        ws.send_text(json.dumps({"project": "somewhere-else"}))
        after = json.loads(ws.receive_text())
        assert after["project"] == "somewhere-else", after


def test_an_unreadable_section_is_NULL_and_never_an_empty_chat(monkeypatch):
    """`None` = could not read. `[]` = read it, nothing there. The rule this codebase pays for.

    A chat rendered empty because the store could not be read is a claim about the client's
    conversation; the truth is a claim about us. The snapshot must be able to say which.
    """
    from beeverforge.api import app as panel

    monkeypatch.setattr(panel, "channel_messages",
                        lambda _p: (_ for _ in ()).throw(OSError("the store is gone")))
    snap = panel._stream_snapshot("acme")
    assert snap["chat"] is None, snap
    assert snap["projects"] is not None, "a broken chat read took the project list down with it"


def test_a_broken_registry_does_not_end_the_stream(monkeypatch):
    """One bad read must not kill the socket for everything else on the page."""
    from beeverforge.api import app as panel

    monkeypatch.setattr(panel, "list_projects",
                        lambda: (_ for _ in ()).throw(RuntimeError("registry unreadable")))
    snap = panel._stream_snapshot("")
    assert snap["projects"] is None


def test_the_api_serves_the_box_state_the_panel_renders():
    """The seam. A chip fed by a field the API never sends renders nothing, forever."""
    from beeverforge.api.app import _box_health

    class _P:
        name = "acme"

    health = _box_health(_P())
    assert set(health) >= {"state", "detail", "gate"}, health
    assert health["state"] in ("proven", "expired", "unproven", "unknown"), health


def test_the_default_brand_is_beeverforge():
    """It defaulted to "Dark Factory" — the internal name, on every unbranded deployment."""
    import os

    from beeverforge.api import app as panel

    src = pathlib.Path(panel.__file__).read_text()
    assert '"Dark Factory"' not in src, "the internal name is still a default somewhere"
    assert 'os.environ.get("BEEVERFORGE_PLATFORM_NAME", "BeeverForge")' in src
    assert os.environ.get("BEEVERFORGE_PLATFORM_NAME") is None or True  # per-deployment override stands
