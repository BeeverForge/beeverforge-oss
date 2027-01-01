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

import asyncio
import json
from collections import deque
from pathlib import Path

import pytest

from tests.the_stream_driver import Stream

ROOT = Path(__file__).resolve().parents[1]
EVENTS = "/api/v1/events"


@pytest.fixture
def open_panel(monkeypatch, tmp_path):
    """The app with its door open, its journal clean, and the two source readers idle: the cases
    below publish the events they read."""
    from beeverforge.api import app as api
    from beeverforge.api import event_feed, event_follow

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

    async def _none(*_args, **_kw):
        return []

    monkeypatch.setattr(event_follow, "read_floor", _none)
    monkeypatch.setattr(event_follow, "read_jobs", _nothing)
    monkeypatch.setattr(event_follow, "read_lines", _none)
    monkeypatch.setattr(event_follow, "conversations_of", _none)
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
                     {"kind": "presence", "state": "idle", "ahead": 0,
                      "conversation": "acme"},
                     project="acme", product="project:acme")
        feed.publish_temporal({"connected": True, "address": "a", "ui_base": "",
                               "ui_hint": "", "jobs": [], "intake": {"known": True},
                               "build": {}})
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


async def test_a_cursor_from_before_a_restart_resyncs_with_a_valid_frame(open_panel):
    from beeverforge.api import events
    from beeverforge.api.app import app

    feed = open_panel
    for name in ("one", "two", "three"):
        feed.publish_floor({"kind": "update", "project": "acme",
                            "projects": [{"name": name}]})
    assert feed.latest() == 3
    feed.reset()  # the process restarted; its journal numbers from one again

    second = Stream(app, EVENTS)
    second.scope["headers"].append((b"last-event-id", b"3"))
    async with second as stream:
        resynced = await _until(stream, count=1)
        feed.publish_floor({"kind": "update", "project": "acme",
                            "projects": [{"name": "after"}]})
        later = await _until(stream, count=1)

    assert len(resynced) == 1, resynced
    resync = resynced[0][1]
    assert resync["kind"] == "resync" and resync["id"] == "0", resync
    assert resync["product"] and events.validate(resync).product == resync["product"]
    assert [frame["id"] for _id, frame in later] == ["1"], later
    assert later[0][1]["id"] != resync["id"]


async def test_an_event_published_while_the_resync_is_sent_is_not_lost(open_panel, monkeypatch):
    from beeverforge.api.app import app

    feed = open_panel
    original = feed.resync_frame

    def resync_then_an_event(product=""):
        made = original(product)
        feed.publish_floor({"kind": "update", "project": "acme",
                            "projects": [{"name": "during the resync"}]})
        return made

    monkeypatch.setattr(feed, "resync_frame", resync_then_an_event)
    second = Stream(app, EVENTS)
    second.scope["headers"].append((b"last-event-id", b"1"))
    async with second as stream:
        resynced = await _until(stream, count=1)
        later = await _until(stream, count=1)

    assert len(resynced) == 1 and resynced[0][1]["kind"] == "resync", resynced
    assert [frame["id"] for _id, frame in later] == ["1"], (
        "an event published while the resync was sent was lost", later)


def test_an_evicted_cursor_gets_a_schema_valid_resync():
    from beeverforge.api import event_feed, events

    feed = event_feed.EventFeed(history=2)
    feed.reset()
    for name in ("one", "two", "three"):
        feed.publish_floor({"kind": "update", "project": "acme",
                            "projects": [{"name": name}]})

    records, expired = feed.after(0)

    assert expired is True
    assert [record["seq"] for record in records] == [2, 3]
    assert events.validate(feed.resync_frame("project:acme")).product == "project:acme"
    assert events.validate(feed.resync_frame()).product == event_feed.ALL_PRODUCTS


def test_a_journal_row_is_published_once_and_an_old_row_is_filled():
    from beeverforge.api import event_feed, events

    feed = event_feed.EventFeed()
    line = {"ts": "2026-01-01T00:00:00+00:00", "job_id": "acme-1", "ticket_id": "#1",
            "kind": "state", "message": "picked up", "data": {}}
    first = feed.publish_log("acme", "1", line)
    assert first is not None and first["envelope"]["kind"] == "log"
    assert feed.publish_log("acme", "1", line) is None, "the same row was published twice"
    assert feed.publish_log("acme", "1", json.dumps(line)) is None
    assert feed.publish_log_lines("acme", "1", [line]) == [], (
        "a card filter reading the row the log stream pushed published it again")

    plain = feed.publish_log("acme", "1", "a plain line an older worker left")
    assert plain is not None, "a plain journal line was dropped"
    assert plain["envelope"]["data"]["message"] == "a plain line an older worker left"
    old = feed.publish_log("acme", "1", {
        "ts": None, "job_id": None, "ticket_id": None, "kind": "legacy_kind",
        "message": None, "data": None})
    assert old is not None, "an old journal row with missing fields was dropped"
    typed = events.validate(old["envelope"])
    assert typed.data.kind == "note" and typed.data.ticket_id == "1"
    assert typed.data.job_id.startswith("beeverforge-acme-") and typed.data.data == {}

    missing_ts = {"job_id": "acme-2", "ticket_id": "#1", "kind": "note",
                  "message": "an older row without a timestamp", "data": {}}
    assert feed.publish_log("acme", "1", missing_ts) is not None, (
        "an old journal row without a timestamp was dropped")
    assert feed.publish_log("acme", "1", missing_ts) is None, (
        "an old journal row without a timestamp was published twice")
    numeric = feed.publish_log("acme", "1", "123")
    assert numeric is not None, "a plain journal line that reads as a number was dropped"
    assert numeric["envelope"]["data"]["message"] == "123"
    assert [record["envelope"]["kind"] for record in feed.after(0)[0]] == ["log"] * 5


def test_an_unchanged_floor_is_not_told_again_in_a_large_deployment():
    from beeverforge.api import event_feed

    feed = event_feed.EventFeed()
    frames = [{"kind": "update", "projects": [{"name": "p0"}]},
              *({"kind": "update", "project": f"p{n}", "chat": {"project": f"p{n}"}}
                for n in range(5000))]
    assert all([feed.publish_floor(frame) for frame in frames])

    assert [frame for frame in frames if feed.publish_floor(frame)] == []


def test_a_narrowed_stream_is_told_of_messages_that_changed_beside_another_products_rows():
    from beeverforge.api import event_feed, event_follow

    feed = event_feed.EventFeed()

    def floor_of(other: str, said: str) -> dict:
        return feed.publish_floor({"kind": "update", "project": "acme",
                                   "projects": [{"name": "acme"}, {"name": other}],
                                   "chat": {"project": said}})

    floor_of("one", "before")
    record = floor_of("two", "after")

    cut = event_follow.narrowed(record, "project:acme", frozenset({"acme"}))
    assert cut["data"]["chat"] == {"project": "after"}


# ── narrowing ───────────────────────────────────────────────────────────────────────────────────

async def test_the_stream_narrows_to_one_product(open_panel):
    from beeverforge.api.app import app

    feed = open_panel
    async with Stream(app, EVENTS, query="product=project:acme") as stream:
        await stream.read(1)
        feed.publish_floor({"kind": "update", "project": "acme", "projects": []})
        feed.publish("/api/product/stream",
                     {"kind": "presence", "state": "idle", "ahead": 0,
                      "conversation": "acme"},
                     project="other", product="project:other")
        feed.publish("/api/product/stream",
                     {"kind": "presence", "state": "idle", "ahead": 0,
                      "conversation": "acme"},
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


async def test_private_words_reach_only_their_person_and_rooms_reach_every_reader(
        open_panel, monkeypatch):
    import asyncio

    from beeverforge.api import product_chat
    from beeverforge.api.app import app
    from beeverforge.api.product_chat import Subscriber

    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", "tok-ana:ana:Ana,tok-bruno:bruno:Bruno")

    def sub(person, own, conversation):
        return Subscriber(person=person, own=own, product="project:acme", project="acme",
                          conversation=conversation, may_read_room=True,
                          frames=asyncio.Queue())

    def said(seq, text, speaker):
        return {"kind": "said", "seq": seq, "id": f"m{seq}", "text": text,
                "speaker": speaker, "mine": False, "overheard": False, "conversation": "acme"}

    async with Stream(app, EVENTS, cookie="tok-ana") as ana, \
            Stream(app, EVENTS, cookie="tok-bruno") as bruno:
        await ana.read(1)
        await bruno.read(1)
        product_chat.publish(sub("", "visitor:abc12345", "visitor:abc12345"),
                             said(1, "visitor secret", ""))
        product_chat.publish(sub("ana", "person:ana", "person:ana"),
                             said(2, "ana secret", "ana"))
        product_chat.publish(sub("ana", "person:ana", "room:shared1"),
                             said(3, "room words", "ana"))
        ana_got = await _until(ana, count=2)
        bruno_got = await _until(bruno, count=1)

    assert [frame["data"]["text"] for _id, frame in ana_got] == ["ana secret", "room words"]
    assert [frame["data"]["text"] for _id, frame in bruno_got] == ["room words"]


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


def _said(seq, text, speaker):
    return {"kind": "said", "seq": seq, "id": f"m{seq}", "text": text, "speaker": speaker,
            "mine": False, "overheard": False, "conversation": "acme"}


def _sub(person, conversation, *, restricted=False):
    import asyncio

    from beeverforge.api.product_chat import Subscriber

    return Subscriber(person=person, own=f"person:{person}", product="project:acme",
                      project="acme", conversation=conversation, may_read_room=True,
                      frames=asyncio.Queue(), restricted=restricted)


async def test_events_after_a_restart_are_not_lost_to_an_older_processes_cursor(open_panel):
    """The new process has already published more events than the old cursor counted."""
    from beeverforge.api import event_feed
    from beeverforge.api.app import app

    before = event_feed.EventFeed()
    for name in ("one", "two", "three"):
        before.publish_floor({"kind": "update", "project": "acme",
                              "projects": [{"name": name}]})
    feed = open_panel
    after = event_feed.EventFeed()
    feed.reset(origin=after.latest())
    for name in ("four", "five", "six", "seven", "eight"):
        feed.publish_floor({"kind": "update", "project": "acme",
                            "projects": [{"name": name}]})

    stream = Stream(app, EVENTS)
    stream.scope["headers"].append((b"last-event-id", str(before.latest()).encode()))
    async with stream:
        got = await _until(stream, count=1)

    assert got[0][1]["kind"] == "resync", got


async def test_two_sockets_of_one_room_journal_what_was_said_once_and_mine_is_the_readers(
        open_panel, monkeypatch):
    from beeverforge.api import product_chat
    from beeverforge.api.app import app

    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", "tok-ana:ana:Ana,tok-bruno:bruno:Bruno")

    async with Stream(app, EVENTS, cookie="tok-ana") as ana, \
            Stream(app, EVENTS, cookie="tok-bruno") as bruno:
        await ana.read(1)
        await bruno.read(1)
        for person in ("ana", "bruno"):
            product_chat.publish(_sub(person, "acme"), _said(1, "room words", "ana"))
        product_chat.publish(_sub("ana", "acme"), {"kind": "ack", "id": "m1", "ahead": 0, "ok": True, "text": "",
                                                   "product": "project:acme"})
        product_chat.publish(_sub("bruno", "acme"), _said(2, "after", "bruno"))
        ana_got = await _until(ana, count=3)
        bruno_got = await _until(bruno, count=2)

    assert [f["kind"] for _id, f in ana_got] == ["said", "ack", "said"]
    assert [f["data"]["mine"] for _id, f in ana_got if f["kind"] == "said"] == [True, False]
    assert [(f["kind"], f["data"]["mine"]) for _id, f in bruno_got] == [
        ("said", False), ("said", True)]


def test_words_of_a_conversation_not_everybody_opens_stay_with_who_opened_it(open_panel):
    from beeverforge.api import product_chat

    product_chat.publish(_sub("ana", "room:action", restricted=True), _said(1, "action", "ana"))

    [record] = open_panel.after(0)[0]
    assert record["only_person"] == "person:ana"


async def test_the_opening_jobs_snapshot_is_told_to_the_stream_that_opened_only(open_panel):
    frame = {"connected": True, "address": "a", "ui_base": "", "error": "", "jobs": [],
             "build": {}}
    first = open_panel.publish_temporal(frame, opening_for="first")
    second = open_panel.publish_temporal(frame, opening_for="second")

    assert first["only_reader"] is None, "a change is everybody's"
    assert second["only_reader"] == "second"
    assert open_panel.publish_temporal(frame) is None


def test_a_card_followed_for_the_first_time_brings_a_bounded_part_of_its_journal(open_panel):
    from beeverforge.api import event_feed

    lines = [{"kind": "note", "message": str(n)} for n in range(event_feed.BACKFILL + 50)]

    made = open_panel.publish_log_lines("acme", "7", lines)

    assert len(made) == event_feed.BACKFILL
    assert made[-1]["envelope"]["data"]["message"] == str(len(lines) - 1)


async def test_the_stream_ends_when_the_token_that_opened_it_is_rotated(open_panel, monkeypatch):
    from beeverforge.api import app as api

    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "the-old-token")
    clock = [1000.0]
    monkeypatch.setattr(api, "_stream_clock", lambda: clock[0])
    async with Stream(api.app, EVENTS, query="token=the-old-token") as stream:
        await stream.read(2)
        monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "the-new-token")
        clock[0] += api._STREAM_RECHECK_S + 1
        rest = await stream.read(12)

    assert any(isinstance(c, str) and c.startswith("event: ended") for c in rest), rest
    assert rest[-1] is Stream.END


async def test_a_status_line_that_comes_back_or_is_cleared_again_reaches_the_stream(open_panel):
    from beeverforge.api import product_chat

    hub = product_chat.ProductChat()
    ana, bruno = _sub("ana", "acme"), _sub("bruno", "acme")
    for sub in (ana, bruno):
        sub.held, sub.frames = None, asyncio.Queue()
        hub._subs.add(sub)
    watch = product_chat._Watch(hub, "project:acme", "acme")

    for turn, stage in (("t1", "reading"), ("t1", "board"), ("t1", "reading"), ("t1", ""),
                        ("t1", "board"), ("t1", "")):
        watch._stream({"turn": turn, "stage": stage})
    for sub in (ana, bruno):
        while not sub.frames.empty():
            product_chat.publish(sub, product_chat.in_conversation(sub.frames.get_nowait()[1],
                                                                   sub.conversation))

    said = [record["envelope"]["data"]["text"] for record in open_panel.after(0)[0]]
    assert said == ["reading", "board", "reading", "", "board", ""]


async def test_a_second_expiry_on_one_connection_is_said_too(open_panel, monkeypatch):
    from beeverforge.api.app import app

    monkeypatch.setattr(open_panel, "_history", deque(maxlen=1))

    def lose_some(name):
        for n in range(3):
            open_panel.publish_floor({"kind": "update", "project": "acme",
                                      "projects": [{"name": f"{name}{n}"}]})

    async with Stream(app, EVENTS) as stream:
        await stream.read(1)
        lose_some("first")
        first = await _until(stream, count=1)
        lose_some("second")
        second = await _until(stream, count=1)

    assert [frame["kind"] for _id, frame in first + second] == ["resync", "resync"]


def test_the_floors_goodbye_publishes_no_exception_text(open_panel, monkeypatch):
    from fastapi.testclient import TestClient

    from beeverforge.api import app as panel

    def broken(_project):
        raise RuntimeError("/srv/secret/path token=abc123")

    monkeypatch.setattr(panel, "_stream_snapshot", broken)
    with TestClient(panel.app).websocket_connect("/api/stream") as ws:
        while ws.receive_json()["kind"] != "bye":
            pass

    [bye] = [r["envelope"] for r in open_panel.after(0)[0]
             if "abc123" in json.dumps(r) or r["envelope"]["kind"] == "ended"
             or r["envelope"]["kind"] == "bye"]
    assert "abc123" not in json.dumps(bye) and "secret" not in json.dumps(bye)
