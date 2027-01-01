"""A client of `GET /api/v1/events` alone is told what the four streams push, and a client narrowed
to one product is told that product's floor, jobs and logs, and nothing of another (#529).

The cases drive the real app over ASGI. Nobody opens one of the four streams: what arrives was read
by the event stream's own follower."""

# ruff: noqa: F811 — `chat` is a fixture, imported by name

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from dataclasses import replace

import pytest

from beeverforge import actions
from beeverforge.api import event_feed, event_follow, events
from beeverforge.paths import events_file
from beeverforge.registry import ProjectRegistry
from tests.test_the_panel_is_a_chat import ANA, BRUNO, chat  # noqa: F401
from tests.the_stream_driver import Stream

EVENTS = "/api/v1/events"


@pytest.fixture
def floor(chat, monkeypatch, tmp_path):
    """Two projects of two products (`books`, `shop`), a running job in each with its journal, and
    every clock of the streams shortened."""
    from beeverforge.api import app as api

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(api, "_box_health", lambda _p: {"state": "proven", "gate": "",
                                                        "detail": ""})
    monkeypatch.setattr(api, "_stream_box_health", api._box_health)
    monkeypatch.setattr(api, "_STREAM_TICK", 0.01)
    monkeypatch.setattr(api, "EVENT_STREAM_TICK", 0.01)
    jobs = [_job("books", "7"), _job("shop", "8")]
    reads = {"jobs": 0}

    async def _engine_frame(_self):
        reads["jobs"] += 1
        return {"connected": True, "address": "a", "ui_base": "", "ui_hint": "",
                "jobs": [dict(job) for job in jobs], "intake": {"known": True}, "build": {}}

    monkeypatch.setattr(api._EngineFrames, "next", _engine_frame)
    _write("books", "7", "books began")
    _write("shop", "8", "shop began")
    event_feed.feed().reset()
    chat.jobs, chat.reads = jobs, reads
    yield chat
    event_feed.feed().reset()


def _job(project: str, issue: str, status: str = "running") -> dict:
    return {"workflow_id": f"beeverforge-{project}-{issue}", "project": project, "issue": issue,
            "status": status}


def _write(project: str, issue: str, message: str) -> None:
    path = events_file(ProjectRegistry().get(project), issue)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps({"ts": f"2026-01-01T00:00:{time.monotonic() % 60:09.6f}Z",
                              "kind": "note", "message": message}) + "\n")


def _stream(token: str = ANA, query: str = "", last: str = "") -> Stream:
    from beeverforge.api.app import app

    stream = Stream(app, EVENTS, cookie=token, query=query)
    if last:
        stream.scope["headers"].append((b"last-event-id", last.encode()))
    return stream


async def _until(stream: Stream, wanted, *, got: list | None = None) -> list[dict]:
    """Every envelope up to the one after which `wanted(all of them)` is true."""
    got = [] if got is None else got
    deadline = time.monotonic() + 8
    while not wanted(got):
        assert time.monotonic() < deadline, f"it never came: {got}"
        chunk = await stream.chunk()
        assert chunk is not Stream.END
        if chunk.startswith("id: "):
            got.append(json.loads(chunk.split("data: ", 1)[1].strip()))
    return got


async def _quiet(stream: Stream, ticks: int = 8) -> list[dict]:
    """What arrives in the next `ticks` chunks."""
    got = []
    for _ in range(ticks):
        chunk = await stream.chunk()
        if chunk.startswith("id: "):
            got.append(json.loads(chunk.split("data: ", 1)[1].strip()))
    return got


async def _nobody_follows() -> None:
    deadline = time.monotonic() + 8
    while event_follow.follower()._task is not None:
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


def _messages(got: list[dict]) -> list[str]:
    return [e["data"]["message"] for e in got if e["kind"] == "log"]


def _replies(got: list[dict]) -> list[str]:
    return [e["data"]["text"] for e in got if e["kind"] == "reply"]


async def _say(text: str, *, person: str = "bruno", thread: str = "books") -> None:
    by = actions.Actor(id=person, display=person, via="panel", admin=True,
                       conversation=f"person:{person}")
    outcome = await actions.perform("product_say", by=by, project="books", message=text,
                                    thread=thread, wait="false", mentioned="true",
                                    message_id=f"m-{abs(hash(text)):020d}")
    assert outcome.ok, outcome.message


async def test_a_reader_of_this_stream_alone_is_told_the_floor_the_jobs_the_logs_and_the_chat(
        floor):
    async with _stream() as stream:
        got = await _until(stream, lambda got: {"update", "jobs", "log"} <= {e["kind"]
                                                                             for e in got})
        await _say("quando sai?")
        await _until(stream, lambda got: _replies(got), got=got)

    for envelope in got:
        events.validate(envelope)
    assert {"books began", "shop began"} <= set(_messages(got))
    assert any(e["kind"] == "said" and e["data"]["text"] == "quando sai?" for e in got)
    assert len(_replies(got)) == 1
    updates = [e for e in got if e["kind"] == "update"]
    assert {e["project"] for e in updates if "chat" in e["data"]} == {"books", "shop"}
    assert [r["name"] for e in updates for r in e["data"].get("projects", [])] == ["books", "shop"]


async def test_a_private_conversation_is_followed_for_its_person_alone(floor):
    async with _stream(ANA) as ana, _stream(BRUNO) as bruno:
        await _until(ana, lambda got: got)
        await _until(bruno, lambda got: got)
        await _quiet(ana)  # both readers' conversations are followed
        await _say("segredo do bruno", thread="person:bruno")
        theirs = await _until(bruno, _replies)
        others = await _quiet(ana, 20)

    assert any("segredo do bruno" in text for text in _replies(theirs))
    assert "segredo" not in json.dumps(others)


async def test_one_follower_reads_for_every_reader_and_stops_with_the_last(floor):
    follower = event_follow.follower()
    async with _stream(ANA) as one:
        await _until(one, lambda got: got)
        task = follower._task
        async with _stream(BRUNO) as two:
            await _until(two, lambda got: got)
            assert follower._task is task and len(follower._readers) == 2
        assert follower._task is task and not task.done(), "one reader left: still followed"

    deadline = time.monotonic() + 8
    while not task.done() and time.monotonic() < deadline:
        await asyncio.sleep(0.01)
    assert task.done() and follower._task is None and not follower._readers
    read = floor.reads["jobs"]
    for _ in range(10):
        await asyncio.sleep(0.01)
    assert floor.reads["jobs"] == read, "the engine was read with nobody listening"
    from beeverforge.api import product_chat
    assert not product_chat.hub()._watches, "a conversation was still read with nobody listening"
    assert event_feed.feed().publish_temporal({"connected": False, "jobs": None}), (
        "with no follower, what a stream reads is kept again")


async def test_a_follower_that_missed_its_cancel_stops_at_the_next_tick(floor, monkeypatch):
    reading = asyncio.Event()

    async def swallows():
        if not reading.is_set():
            reading.set()
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.sleep(60)
        return [{"kind": "update", "projects": []}]

    monkeypatch.setattr(event_follow, "read_floor", swallows)
    follower = event_follow.Follower()
    follower.join("one", None, None)
    task = follower._task
    await reading.wait()
    follower.leave("one")
    await asyncio.wait_for(asyncio.wait([task]), 8)
    assert task.done()
    assert not any(event_feed.feed()._sources.values()), "a source nobody reads is still claimed"


async def test_what_happened_while_nobody_listened_is_told_on_the_reconnect_once(floor):
    async with _stream() as stream:
        got = await _until(stream, lambda got: "books began" in _messages(got))
        await _say("antes")
        await _until(stream, _replies, got=got)
    last = got[-1]["id"]
    await _nobody_follows()

    _write("books", "7", "while away")
    await _say("entretanto")

    async with _stream(last=last) as stream:
        resumed = await _until(stream, lambda got: "while away" in _messages(got)
                               and any("entretanto" in t for t in _replies(got)))
        resumed += await _quiet(stream)

    assert _messages(resumed) == ["while away"], resumed
    assert len(_replies(resumed)) == 1, resumed
    ids = [int(e["id"]) for e in resumed]
    assert ids == sorted(set(ids)) and ids[0] > int(last)


async def test_what_was_said_while_only_a_chat_socket_listened_is_told_on_the_reconnect(floor):
    """The socket's reader is past it by then, and the stream's own place is what counts."""
    from beeverforge.api import product_chat

    async with _stream(BRUNO) as stream:
        got = await _until(stream, lambda got: got)
        await _say("antes", thread="person:bruno")
        await _until(stream, _replies, got=got)
    await _nobody_follows()
    await _say("entretanto", thread="person:bruno")

    hub, product = product_chat.hub(), next(e["product"] for e in got if e["kind"] == "reply")
    left_at = event_feed.feed().chat_cursor(product, "person:bruno")
    socket = product_chat.Subscriber(
        person="bruno", own="person:bruno", product=product, project="books",
        conversation="person:bruno", may_read_room=True, held=None, frames=asyncio.Queue())
    deadline = time.monotonic() + 8
    await hub.subscribe(socket)
    while hub.cursor(product, "person:bruno") <= left_at:
        assert time.monotonic() < deadline, (product, left_at)
        await asyncio.sleep(0.01)
    async with _stream(BRUNO, last=got[-1]["id"]) as stream:
        resumed = await _until(stream, lambda got: any("entretanto" in t for t in _replies(got)))
        resumed += await _quiet(stream)
    hub.unsubscribe(socket)

    assert sum("entretanto" in t for t in _replies(resumed)) == 1, resumed
    assert not any("antes" in t for t in _replies(resumed)), resumed


async def test_a_second_reader_is_told_how_the_floor_stands_and_a_resuming_one_is_not(floor):
    async with _stream() as first:
        seen = await _until(first, lambda got: {"books began", "shop began"}
                            <= set(_messages(got)))
        async with _stream(BRUNO) as second:
            got = await _until(second, lambda got: {e["project"] for e in got
                                                    if "chat" in e["data"]} == {"books", "shop"})
        async with _stream(BRUNO, last=seen[-1]["id"]) as resumed:
            later = await _quiet(resumed)

    assert any("projects" in e["data"] for e in got)
    assert "update" not in {e["kind"] for e in later}, later


async def test_a_narrowed_stream_is_told_its_products_floor_jobs_and_logs_and_no_other(floor):
    async with _stream(query="product=repo:acme/books-docs") as stream:
        got = await _until(stream, lambda got: {"update", "jobs", "log"} <= {e["kind"]
                                                                             for e in got})
        got += await _quiet(stream)
        # another product's job, floor row and log: nothing of it, not even a repeated frame
        floor.jobs[1]["status"] = "completed"
        _write("shop", "8", "shop ended")
        event_feed.feed().publish_log("shop", "8", {"kind": "note", "message": "shop again"})
        after = await _quiet(stream, 20)
        floor.jobs[0]["status"] = "completed"
        _write("books", "7", "books ended")
        after += await _until(stream, lambda got: "books ended" in _messages(got)
                              and any(e["kind"] == "jobs" for e in got))

    for envelope in got + after:
        events.validate(envelope)
    assert "shop" not in json.dumps(got + after), got + after
    assert [e["kind"] for e in after].count("jobs") == 1, after
    assert not [e for e in after if e["kind"] == "update"], after
    assert [r["name"] for e in got if e["kind"] == "update"
            for r in e["data"].get("projects") or []] == ["books"]
    assert {e["project"] for e in got if "chat" in e["data"]} == {"books"}


async def test_a_narrowed_stream_passes_nothing_while_the_registry_cannot_be_read(
        floor, monkeypatch):
    real = event_follow.members_of
    broken = [True]

    def members(product):
        if broken[0]:
            raise OSError("unreadable")
        return real(product)

    monkeypatch.setattr(event_follow, "members_of", members)
    async with _stream(query="product=repo:acme/books-docs") as stream:
        assert await _quiet(stream) == []
        broken[0] = False
        got = await _until(stream, lambda got: _messages(got))

    assert _messages(got) == ["books began"]


def test_a_cut_frame_keeps_no_other_project_in_its_envelope_chat_or_intake():
    members = frozenset({"books"})
    update = {"envelope": {"kind": "update", "project": "shop", "data": {
        "projects": [{"name": "books"}, {"name": "shop"}], "chat": {"project": "shop"}}}}
    cut = event_follow.narrowed(update, "p", members)
    assert cut == {"kind": "update", "project": None, "data": {"projects": [{"name": "books"}]}}
    jobs = {"envelope": {"kind": "jobs", "project": None, "data": {
        "connected": True, "jobs": [{"project": "shop"}],
        "intake": {"note": "shop is paused", "watchers": {}}}}}
    assert "shop" not in json.dumps(event_follow.narrowed(jobs, "p", members))
    assert event_follow.narrowed(jobs, "p", frozenset()) is None
    assert event_follow.narrowed(update, "p", frozenset()) is None


async def test_only_running_jobs_logs_are_followed_up_to_the_bound_and_to_their_end(
        floor, monkeypatch):
    monkeypatch.setattr(event_follow, "LOGS_FOLLOWED", 1)
    async with _stream() as stream:
        got = await _until(stream, lambda got: _messages(got))
        got += await _quiet(stream)
        assert _messages(got) == ["books began"], "the second running job is past the bound"
        floor.jobs[0]["status"] = "completed"
        _write("books", "7", "the last line")
        got = await _until(stream, lambda got: {"the last line", "shop began"}
                           <= set(_messages(got)))
        _write("books", "7", "after the end")
        got += await _quiet(stream, 20)

    assert "after the end" not in _messages(got)


async def test_a_running_jobs_long_log_brings_its_last_lines_only(floor):
    for n in range(event_follow.FOLLOW_BACKFILL + 5):
        _write("books", "7", f"line {n}")
    async with _stream() as stream:
        got = await _until(stream, lambda got: "shop began" in _messages(got))

    books = [e for e in got if e["kind"] == "log" and e["project"] == "books"]
    assert len(books) == event_follow.FOLLOW_BACKFILL


async def test_a_card_named_by_a_reader_is_followed_though_it_does_not_run(floor):
    _write("books", "9", "an old run")
    async with _stream(query="card=books/9") as stream:
        got = await _until(stream, lambda got: "an old run" in _messages(got))
        _write("books", "9", "one more")
        got = await _until(stream, lambda got: "one more" in _messages(got), got=got)

    assert _messages(got) == ["an old run", "one more"]


async def test_a_remote_box_is_read_through_its_tail(floor, monkeypatch):
    from beeverforge.api import app as api

    floor.jobs[:] = [_job("books", "11")]
    lines = [{"kind": "note", "message": "far away"}]

    class Tail:
        def fetch_new(self):
            new, lines[:] = list(lines), []
            return new

    monkeypatch.setattr(api, "_boxes_are_remote", lambda: True)
    monkeypatch.setattr(api, "_remote_tail", lambda *_a, **_k: Tail())
    async with _stream() as stream:
        got = await _until(stream, lambda got: _messages(got))
        lines.append({"kind": "note", "message": "farther"})
        got = await _until(stream, lambda got: "farther" in _messages(got), got=got)

    assert _messages(got) == ["far away", "farther"]


def test_what_a_stream_relays_of_a_followed_source_is_not_kept_twice():
    feed = event_feed.EventFeed()
    feed.reading("floor", 1)
    feed.reading("jobs", 1)
    frame = {"kind": "update", "project": "books", "chat": None}
    jobs = {"connected": False, "jobs": None}
    assert feed.publish_floor(frame) is None and feed.publish_temporal(jobs) is None
    assert feed.publish_floor(frame, shared=True) and feed.publish_temporal(jobs, shared=True)
    assert feed.publish_floor({"kind": "refused", "why": "no"}), "an answer is no floor reading"
    feed.reading("floor", -1)
    feed.reading("jobs", -1)
    assert feed.publish_floor(frame) is None, "told already"
    assert feed.publish_floor({**frame, "chat": {"project": "books", "messages": [],
                                                 "pending": []}})


def test_a_room_or_a_restricted_conversation_handed_to_two_readers_is_told_once():
    from beeverforge.api import product_chat
    from tests.test_a_client_follows_the_factory_through_one_event_stream import _said, _sub

    event_feed.feed().reset()
    for restricted in (False, True):
        conversation = f"room:{restricted}"
        for _ in range(2):
            sub = _sub("ana", conversation, restricted=restricted)
            product_chat.publish(sub, _said(1, "once", "ana"))
            product_chat.publish(sub, {"kind": "presence", "state": "idle", "ahead": 0,
                                       "conversation": conversation})

    kinds = [r["envelope"]["kind"] for r in event_feed.feed().after(0)[0]]
    assert kinds == ["said", "presence", "said", "presence"], kinds
    event_feed.feed().reset()


async def test_the_followed_conversations_are_the_room_ones_own_and_the_latest_up_to_the_bound(
        floor, monkeypatch):
    from beeverforge.actions import base

    async def listed(name, **kw):
        assert name == "product_sessions"
        return base.done("", shared=[{"thread": "room:aaaa", "last_ts": "2"}],
                         sessions=[{"session": "", "last_ts": "9"},
                                   {"session": "k3f9a2", "last_ts": "3"},
                                   {"session": "zzzz11", "last_ts": "1"}])

    monkeypatch.setattr(event_follow.actions, "read_unrecorded", listed)
    monkeypatch.setattr(event_follow, "CHATS_PER_PRODUCT", 4)
    ana = actions.Actor(id="ana", display="Ana", via="panel", conversation="person:ana",
                        projects=frozenset({"books"}))

    got = await event_follow.conversations_of(ana)

    assert [key for _project, _product, key in got] == [
        "books", "person:ana", "person:ana~k3f9a2", "room:aaaa"]
    assert {project for project, _product, _key in got} == {"books"}


async def test_listing_what_a_reader_follows_leaves_no_audit_record(floor, monkeypatch):
    """The follower lists every half minute: the trail says what a person asked for."""
    recorded = []
    monkeypatch.setattr(actions, "_record", lambda key, **kw: recorded.append(key))
    ana = actions.Actor(id="ana", display="Ana", via="panel", conversation="person:ana")

    assert ("books", "person:ana") in {(p, key) for p, _product, key
                                       in await event_follow.conversations_of(ana)}
    assert recorded == []
    refused = await actions.read_unrecorded(
        "product_sessions", by=replace(ana, scopes=frozenset({"floor"})), project="books")
    assert not refused.ok and refused.data["reason"] == actions.OUT_OF_SCOPE
    with pytest.raises(ValueError):
        await actions.read_unrecorded("product_say", by=ana, project="books")


async def test_a_reader_that_loses_the_product_area_is_told_no_more_of_it(floor, monkeypatch):
    from beeverforge.api import app as api

    clock = [1000.0]
    monkeypatch.setattr(api, "_stream_clock", lambda: clock[0])
    async with _stream(ANA) as ana:
        await _until(ana, lambda got: got)
        await _say("antes")
        await _until(ana, _replies)
        monkeypatch.setattr(api, "_scopes_of", lambda _subject: frozenset({"floor"}))
        clock[0] += api._STREAM_RECHECK_S + 1
        await _quiet(ana, 3)
        await _say("depois")
        after = await _quiet(ana, 20)

    assert "depois" not in json.dumps(after)


async def test_a_reader_without_the_product_area_has_no_conversation_followed(floor, monkeypatch):
    async def listed(_actor):
        raise AssertionError("listed for nobody")

    monkeypatch.setattr(event_follow, "conversations_of", listed)
    follower = event_follow.Follower()
    follower.join("token", None, None)
    try:
        await follower._follow_chats()
    finally:
        follower.leave("token")
    assert not follower._chats


async def test_a_fresh_narrowed_reader_is_told_its_section_once_though_another_product_changed_it(
        floor, monkeypatch):
    async def nothing(*_args):
        return None

    async def empty(*_args):
        return []

    monkeypatch.setattr(event_follow, "read_floor", empty)
    monkeypatch.setattr(event_follow, "read_jobs", nothing)
    monkeypatch.setattr(event_follow, "read_lines", empty)
    monkeypatch.setattr(event_follow, "conversations_of", empty)
    feed = event_feed.feed()

    def floor_of(shop: str) -> None:
        feed.publish_floor({"kind": "update",
                            "projects": [{"name": "books"}, {"name": "shop", "rounds": shop}]})

    floor_of("on")  # told before this reader connected
    async with _stream(query="product=repo:acme/books-docs") as stream:
        await _quiet(stream, 2)
        floor_of("off")
        got = await _until(stream, lambda got: got)
        floor_of("on")
        got += await _quiet(stream)

    assert [e["data"] for e in got] == [{"projects": [{"name": "books"}]}]


async def test_what_was_said_before_a_chat_sockets_reader_first_read_is_told_on_the_reconnect(
        floor, monkeypatch):
    """A socket whose reader has not read yet has no place to compare with the stream's."""
    from beeverforge.api import product_chat
    from beeverforge.product import door

    async with _stream(BRUNO) as stream:
        got = await _until(stream, lambda got: got)
        await _say("antes", thread="person:bruno")
        await _until(stream, _replies, got=got)
    await _nobody_follows()
    await _say("entretanto", thread="person:bruno")

    hub, product = product_chat.hub(), next(e["product"] for e in got if e["kind"] == "reply")
    socket = product_chat.Subscriber(
        person="bruno", own="person:bruno", product=product, project="books",
        conversation="person:bruno", may_read_room=True, held=None, frames=asyncio.Queue())
    reading, followed_too = asyncio.Event(), asyncio.Event()
    watch, subscribe = door.watch, hub.subscribe

    async def held_first_read(client, wid, cursor, **how):
        if not reading.is_set() and wid == door.workflow_id(product, "person:bruno"):
            reading.set()
            await followed_too.wait()
        return await watch(client, wid, cursor, **how)

    async def noted(sub, *, since=None):
        if sub is not socket and sub.conversation == "person:bruno":
            followed_too.set()
        await subscribe(sub, since=since)

    monkeypatch.setattr(door, "watch", held_first_read)
    monkeypatch.setattr(hub, "subscribe", noted)
    opening = asyncio.create_task(hub.subscribe(socket))
    await asyncio.wait_for(reading.wait(), 8)
    async with _stream(BRUNO, last=got[-1]["id"]) as stream:
        resumed = await _until(stream, lambda got: any("entretanto" in t for t in _replies(got)))
        resumed += await _quiet(stream)
    await opening
    hub.unsubscribe(socket)

    assert sum("entretanto" in t for t in _replies(resumed)) == 1, resumed


@pytest.mark.parametrize("source", ["floor", "jobs"])
async def test_an_older_read_of_the_follower_is_not_kept_after_a_newer_frame_of_another_stream(
        floor, monkeypatch, source):
    def frame(state: str) -> dict:
        if source == "floor":
            return {"kind": "update", "projects": [{"name": state}]}
        return {"connected": True, "jobs": [{"project": state}]}

    reads, kinds = [], {"floor": "update", "jobs": "jobs"}

    async def read(*_args):
        reads.append(1)
        state = "older" if len(reads) == 1 else "newer"
        if len(reads) == 1:  # another stream reads later and tells first
            if source == "floor":
                event_feed.feed().publish_floor(frame("newer"))
            else:
                event_feed.feed().publish_temporal(frame("newer"))
        return [frame(state)] if source == "floor" else frame(state)

    monkeypatch.setattr(event_follow, "read_floor" if source == "floor" else "read_jobs", read)

    def told() -> list[str]:
        key, field = ("projects", "name") if source == "floor" else ("jobs", "project")
        return [row[field] for r in event_feed.feed().after(0)[0]
                if r["envelope"]["kind"] == kinds[source] and key in r["envelope"]["data"]
                for row in r["envelope"]["data"][key] if row[field] in ("older", "newer")]

    follower = event_follow.follower()
    follower.join("one", None, None)
    try:
        deadline = time.monotonic() + 8
        while "newer" not in told() or len(reads) < 3:
            assert time.monotonic() < deadline, told()
            await asyncio.sleep(0.01)
    finally:
        follower.leave("one")

    assert told() == ["older", "newer"]


async def test_a_follower_that_never_read_leaves_the_other_streams_to_tell(floor, monkeypatch):
    tried = []

    async def fails(*_args):
        tried.append(1)
        raise OSError("unreadable")

    monkeypatch.setattr(event_follow, "read_floor", fails)
    monkeypatch.setattr(event_follow, "read_jobs", fails)
    follower = event_follow.follower()
    follower.join("one", None, None)
    try:
        deadline = time.monotonic() + 8
        while len(tried) < 4:
            assert time.monotonic() < deadline
            await asyncio.sleep(0.01)
        # between two reads nothing is claimed
        while any(event_feed.feed()._sources.values()):
            assert time.monotonic() < deadline
            await asyncio.sleep(0)
        assert event_feed.feed().publish_floor({"kind": "update", "projects": []})
        assert event_feed.feed().publish_temporal({"connected": False, "jobs": None})
    finally:
        follower.leave("one")


async def test_a_listing_that_fails_for_one_reader_costs_the_others_nothing(floor, monkeypatch):
    ana = actions.Actor(id="ana", display="Ana", via="panel", conversation="person:ana")
    bruno = actions.Actor(id="bruno", display="Bruno", via="panel", conversation="person:bruno")
    failing = {"ana"}

    async def listed(actor):
        if actor.id in failing:
            raise OSError("unreadable")
        return [("books", "repo:acme/books-docs", f"person:{actor.id}")]

    monkeypatch.setattr(event_follow, "conversations_of", listed)
    follower = event_follow.Follower()
    follower._readers = {"a": (ana, None), "b": (bruno, None)}
    follower._chats = {}

    def followed() -> set[str]:
        return {key[2] for key in follower._chats}

    try:
        await follower._follow_chats()
        assert followed() == {"person:bruno"}
        failing.clear()
        await follower._follow_chats()
        assert followed() == {"person:ana", "person:bruno"}
        failing.add("ana")  # what is followed for her stays so
        kept = dict(follower._chats)
        await follower._follow_chats()
        assert follower._chats == kept
    finally:
        follower._readers = {}
        follower.leave("a")
        from beeverforge.api import product_chat

        for sub in follower._chats.values():
            product_chat.hub().unsubscribe(sub)
