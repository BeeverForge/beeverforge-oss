"""A client follows the factory through one typed, resumable event stream (#529).

`GET /api/v1/events` is one server-sent stream of the envelope `docs/reference/events.schema.json`
describes: `kind`, `id`, `at`, `project`, `product` when one applies, and `data` — every kind the
four streams push today. Its `id` is the number the client hands back as `Last-Event-ID` (or
`cursor=`) on a reconnect: every event after it arrives in order, none lost and none repeated.
`?product=<key>` narrows to one product, `?card=<project>/<ref>` to one card's run, and the four
existing streams keep working.

The cases drive the real app over ASGI with a driver that reads a chunk at a time and no real
waits: the stream's tick yields to the event loop, so publishing an event and reading it is one
handover.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_a_stream_ends_when_its_credential_does import Stream

ROOT = Path(__file__).resolve().parents[1]
EVENTS = "/api/v1/events"


@pytest.fixture
def open_panel(monkeypatch, tmp_path):
    """The app with its door open, its journal clean, and the two source readers idle: the cases
    below publish the events they read."""
    from beeverforge.api import app as api
    from beeverforge.api import event_feed

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS",
                "BEEVERFORGE_BOARD_TOKEN", "BEEVERFORGE_BOARD_TOKENS",
                "BEEVERFORGE_IDENTITY"):
        monkeypatch.delenv(var, raising=False)
    event_feed.feed().reset()

    async def _nothing(*_args, **_kw):
        return None

    monkeypatch.setattr(api, "_event_temporal_once", _nothing)
    monkeypatch.setattr(api, "_event_card_once", _nothing)
    real_sleep = api.asyncio.sleep

    async def _tick(_seconds):
        await real_sleep(0)

    monkeypatch.setattr(api.asyncio, "sleep", _tick)
    yield event_feed.feed()
    event_feed.feed().reset()


def _frame(chunk: object) -> tuple[str, dict] | None:
    if not isinstance(chunk, str) or "data: " not in chunk:
        return None
    lines = chunk.strip().splitlines()
    data = next((line[6:] for line in lines if line.startswith("data: ")), None)
    if data is None or chunk.startswith("event: "):
        return None
    event_id = next((line[4:] for line in lines if line.startswith("id: ")), "")
    return event_id, json.loads(data)


async def _until(stream: Stream, *, count: int | None = None, last_id: str | None = None):
    """Frames read from `stream` until `count` of them or one carrying `last_id` (bounded)."""
    got: list[tuple[str, dict]] = []
    for _ in range(400):
        chunk = await stream.chunk()
        if chunk is Stream.END:
            break
        made = _frame(chunk)
        if made is None:
            continue
        got.append(made)
        if count is not None and len(got) >= count:
            break
        if last_id is not None and made[0] == last_id:
            break
    return got


# ── every emitter of the four streams publishes what it pushes ─────────────────────────────────

def _function(tree, name):
    import ast

    found = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
             and n.name == name]
    assert len(found) == 1, f"expected one function {name!r}, found {len(found)}"
    return found[0]


def _calls_named(node, *names):
    import ast

    return [c for c in ast.walk(node) if isinstance(c, ast.Call)
            and (getattr(c.func, "attr", None) in names
                 or getattr(c.func, "id", None) in names)]


def test_every_frame_the_four_streams_push_is_published_to_the_feed():
    """THE CLAIM IS EVERY FRAME, not one sample: each outbound send/yield of the four emitters has
    its publish beside it, read from the source of the emitter the route holds."""
    from tests.the_tree_read_once import parsed

    app = parsed(ROOT / "beeverforge" / "api" / "app.py")
    chat = parsed(ROOT / "beeverforge" / "api" / "product_chat.py")

    floor = _function(app, "stream")
    sent = _calls_named(floor, "send_text")
    published = _calls_named(floor, "publish", "publish_floor")
    assert sent and len(published) == len(sent), (
        "the floor socket sends a frame without publishing it to the event feed",
        len(sent), len(published))

    served = _function(chat, "serve")
    sends = _calls_named(served, "send_json")
    told = _calls_named(served, "_published")
    assert sends and len(told) == len(sends), (
        "the product chat sends a frame without publishing it to the event feed",
        len(sends), len(told))
    assert _calls_named(served, "publish"), "the product chat publishes to no feed"

    assert _calls_named(_function(app, "temporal_stream"), "publish_temporal"), (
        "the temporal stream yields a jobs frame without publishing it")
    assert _calls_named(_function(app, "job_stream"), "publish_log"), (
        "a run's log stream yields a line without publishing it")


# ── one envelope, every source ──────────────────────────────────────────────────────────────────

async def test_every_source_arrives_as_an_envelope_its_schema_accepts(open_panel):
    from beeverforge.api import events
    from beeverforge.api.app import app

    feed = open_panel
    async with Stream(app, EVENTS) as stream:
        await stream.read(1)
        feed.publish_floor({"kind": "update", "project": "acme", "projects": []})
        feed.publish("/api/product/stream",
                     {"kind": "presence", "state": "idle", "ahead": 0},
                     project="acme", product="project:acme")
        feed.publish_temporal({"connected": True, "address": "a", "ui_base": "",
                               "ui_hint": "", "jobs": [], "intake": {"known": True},
                               "build": {}}, force=True)
        feed.publish_log("acme", "7", {"kind": "note", "message": "the run began"})

        got = await _until(stream, count=4)

    assert len(got) == 4, got
    kinds = [frame["kind"] for _id, frame in got]
    assert kinds == ["update", "presence", "jobs", "log"], kinds
    for event_id, frame in got:
        assert event_id == frame["id"] and frame["id"].isdigit()
        typed = events.validate(frame)
        assert typed.id == frame["id"]
    assert got[1][1]["product"] == "project:acme" and got[1][1]["project"] == "acme"
    assert got[3][1]["project"] == "acme"


# ── resume: every event after the last id, in order, none lost and none repeated ──────────────

async def test_a_client_resumes_after_a_reconnect_with_none_lost_and_none_repeated(open_panel):
    from beeverforge.api.app import app

    feed = open_panel
    async with Stream(app, EVENTS) as first:
        await first.read(1)
        feed.publish_floor({"kind": "update", "project": "acme",
                            "projects": [{"name": "one"}]})
        feed.publish_floor({"kind": "update", "project": "acme",
                            "projects": [{"name": "two"}]})
        feed.publish_floor({"kind": "update", "project": "acme",
                            "projects": [{"name": "three"}]})
        got = await _until(first, count=3)
    assert [frame["id"] for _id, frame in got] == ["1", "2", "3"], got
    last_seen = got[-1][1]["id"]

    # disconnected: events keep happening
    feed.publish_floor({"kind": "update", "project": "acme",
                        "projects": [{"name": "four"}]})
    feed.publish_floor({"kind": "update", "project": "acme",
                        "projects": [{"name": "five"}]})

    second = Stream(app, EVENTS)
    second.scope["headers"].append((b"last-event-id", last_seen.encode()))
    async with second as stream:
        resumed = await _until(stream, last_id="5")
        feed.publish_floor({"kind": "update", "project": "acme",
                            "projects": [{"name": "six"}]})
        later = await _until(stream, last_id="6")

    assert [frame["id"] for _id, frame in resumed] == ["4", "5"], resumed
    assert [frame["id"] for _id, frame in later] == ["6"], later
    seen = [frame["id"] for _id, frame in resumed + later]
    assert len(seen) == len(set(seen)), seen
    for _id, frame in resumed + later:
        assert _id == frame["id"]


async def test_a_fresh_client_starts_at_the_next_event(open_panel):
    from beeverforge.api.app import app

    feed = open_panel
    feed.publish_floor({"kind": "update", "project": "acme",
                        "projects": [{"name": "before"}]})

    async with Stream(app, EVENTS) as stream:
        first = await stream.read(1)
        assert all(_frame(chunk) is None for chunk in first), (
            f"a fresh client was handed an event from before it connected: {first}")
        feed.publish_floor({"kind": "update", "project": "acme",
                            "projects": [{"name": "after"}]})
        got = await _until(stream, count=1)

    assert [frame["kind"] for _id, frame in got] == ["update"]
    assert got[0][1]["id"] == "2", got


# ── narrowing ───────────────────────────────────────────────────────────────────────────────────

async def test_the_stream_narrows_to_one_product(open_panel):
    from beeverforge.api.app import app

    feed = open_panel
    async with Stream(app, EVENTS, query="product=project:acme") as stream:
        await stream.read(1)
        feed.publish_floor({"kind": "update", "project": "acme", "projects": []})
        feed.publish("/api/product/stream",
                     {"kind": "presence", "state": "idle", "ahead": 0},
                     project="other", product="project:other")
        feed.publish("/api/product/stream",
                     {"kind": "presence", "state": "idle", "ahead": 0},
                     project="acme", product="project:acme")
        got = await _until(stream, count=1)

    assert len(got) == 1, got
    assert got[0][1]["kind"] == "presence" and got[0][1]["product"] == "project:acme"


async def test_the_stream_narrows_to_one_card_by_its_clean_reference(open_panel):
    from beeverforge.api.app import app

    feed = open_panel
    async with Stream(app, EVENTS, query="card=acme/%231") as stream:
        await stream.read(1)
        feed.publish_log("acme", "2", {"kind": "note", "message": "not this card"})
        feed.publish_log("acme", "1", {"kind": "note", "message": "this card"})
        got = await _until(stream, count=1)

    assert len(got) == 1, got
    frame = got[0][1]
    assert frame["kind"] == "log" and frame["project"] == "acme"
    assert frame["data"]["ticket_id"] == "1" and frame["data"]["message"] == "this card"


async def test_a_cursor_or_card_this_stream_did_not_give_is_a_400():
    from beeverforge.api.app import app

    for query in ("cursor=abc", "card=nowhere", "card=acme/bad%20ref"):
        async with Stream(app, EVENTS, query=query) as stream:
            chunks = await stream.read(2)
        assert stream.status == 400, (query, stream.status, chunks)
        assert any("detail" in chunk for chunk in chunks if isinstance(chunk, str)), chunks


# ── shipped in the description and the contract ────────────────────────────────────────────────

def test_the_stream_is_in_the_openapi_description_and_the_contract():
    described = json.loads((ROOT / "docs" / "reference" / "openapi.json").read_text(encoding="utf-8"))
    assert "/api/v1/events" in described["paths"]
    assert "get" in described["paths"]["/api/v1/events"]

    text = (ROOT / "docs" / "reference" / "the-front-end-api.md").read_text(encoding="utf-8")
    rows = text.split("<!-- routes:start -->")[1].split("<!-- routes:end -->")[0]
    assert "| GET | `/api/v1/events` |" in rows
    said = " ".join(text.split())
    for word in ("Last-Event-ID", "cursor", "product", "card", "events.schema.json"):
        assert word in said, f"the contract does not describe {word}"
