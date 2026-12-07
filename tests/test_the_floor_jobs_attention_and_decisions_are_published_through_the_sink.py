"""The floor, jobs, attention and decisions read models are published through the sink (#641).

WHAT WAS MISSING: the panel's reports were read only by asking, so a deployment answered 185 panel
requests in a quiet hour with nobody on the board page, and the floor answered 504 under load. Each
changes when something HAPPENS, so each is now published through the sink — when it changed, at most
once per the board's `poll_seconds`, with a content hash, and nothing for an unchanged read.

WHAT IS HELD HERE, with a fake clock and a fake sink (no test waits on real time), for each of the
four models:
  · an unchanged read publishes nothing;
  · a changed read publishes once, with a hash;
  · a burst of rounds inside one cadence reads and publishes once;
  · `None` ("could not be read") is the marker, never an empty body — and `[]` is an empty one;
  · a sink without the capability is given nothing, and nothing is read for it;
and across them: a core action publishes once and not once per caller, one model's publication
reads no other model, the published body is the panel route's body, and the cadence is the
board's own.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from beeverforge import actions
from beeverforge.observability import panel_models
from beeverforge.observability.panel_models import (
    ATTENTION,
    DECISIONS,
    FLOOR,
    JOBS,
    MODELS,
    PanelModel,
    PanelPublisher,
)
from beeverforge.observability.publication import Publication, content_hash

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
CADENCE = 3

BODIES = {
    FLOOR: {"scope": "all", "word": "working", "level": "ok"},
    JOBS: [{"project": "acme", "issue": "7", "state": "running"}],
    ATTENTION: [{"project": "acme", "issue": "8", "state": "on_hold"}],
    DECISIONS: [{"project": "acme", "issue": "9", "decision": {"question": "which?"}}],
}
CHANGED = {
    FLOOR: {"scope": "all", "word": "stopped", "level": "bad"},
    JOBS: [{"project": "acme", "issue": "7", "state": "merged"}],
    ATTENTION: [],
    DECISIONS: [{"project": "acme", "issue": "9", "decision": {"question": "which one?"}}],
}


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def tick(self, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)


class Sink:
    """Takes the models it is built with, and remembers every publication it was given."""

    def __init__(self, models=MODELS) -> None:
        self.models = set(models)
        self.given: list[Publication] = []

    def takes(self, model: str) -> bool:
        return model in self.models

    def publish(self, publication: Publication) -> bool:
        self.given.append(publication)
        return True

    def of(self, model: str) -> list[Publication]:
        return [p for p in self.given if p.model == model]


class World:
    """What each model reads right now, and how often each was read."""

    def __init__(self) -> None:
        self.bodies: dict[str, object] = dict(BODIES)
        self.reads = {m: 0 for m in MODELS}

    def model(self, name: str) -> PanelModel:
        async def read():
            self.reads[name] += 1
            await asyncio.sleep(0)  # a read takes a turn of the loop, as one from the engine does
            return self.bodies[name]
        return PanelModel(name, read)


def build(tmp_path, *, sink=None, world=None, clock=None, cadence=CADENCE):
    world = world or World()
    clock = clock or Clock()
    sink = sink if sink is not None else Sink()
    publisher = PanelPublisher([world.model(m) for m in MODELS], sink=lambda: sink,
                               state_dir=tmp_path, clock=clock, cadence_seconds=lambda: cadence)
    return publisher, world, sink, clock


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("model", MODELS)
def test_an_unchanged_read_publishes_nothing(tmp_path, model):
    publisher, world, sink, clock = build(tmp_path)
    run(publisher.round())
    clock.tick(CADENCE + 1)
    run(publisher.round())
    assert world.reads[model] == 2
    assert len(sink.of(model)) == 1


@pytest.mark.parametrize("model", MODELS)
def test_a_changed_read_publishes_once_with_its_hash(tmp_path, model):
    publisher, world, sink, clock = build(tmp_path)
    run(publisher.round())
    world.bodies[model] = CHANGED[model]
    clock.tick(CADENCE + 1)
    run(publisher.round())
    clock.tick(CADENCE + 1)
    run(publisher.round())
    given = sink.of(model)
    assert len(given) == 2
    row = given[-1].rows[0]
    assert row.body == CHANGED[model] and row.hash == content_hash(CHANGED[model])
    assert not given[-1].unreadable


@pytest.mark.parametrize("model", MODELS)
def test_a_burst_inside_one_cadence_reads_and_publishes_once(tmp_path, model):
    publisher, world, sink, clock = build(tmp_path)
    run(publisher.round())
    world.bodies[model] = CHANGED[model]
    for _ in range(5):
        clock.tick(0)
        run(publisher.round())
    clock.tick(CADENCE - 1)
    run(publisher.round())
    assert world.reads[model] == 1
    assert len(sink.of(model)) == 1


@pytest.mark.parametrize("model", MODELS)
def test_none_is_the_marker_and_is_not_empty(tmp_path, model):
    publisher, world, sink, clock = build(tmp_path)
    world.bodies[model] = None
    run(publisher.round())
    unread = sink.of(model)[0]
    assert unread.unreadable and unread.rows == [] and unread.header()["readable"] is False

    # a read that found nothing is a readable body of its own, published as a row
    world.bodies[model] = [] if isinstance(BODIES[model], list) else {}
    clock.tick(CADENCE + 1)
    run(publisher.round())
    empty = sink.of(model)[-1]
    assert not empty.unreadable and empty.header()["readable"] is True
    assert [r.body for r in empty.rows] == [world.bodies[model]]


@pytest.mark.parametrize("model", MODELS)
def test_a_sink_without_the_capability_gets_nothing_and_nothing_is_read(tmp_path, model):
    class OldSink:
        def __init__(self):
            self.recorded = []

        def record(self, record):
            self.recorded.append(record)
            return True

    for sink in (OldSink(), Sink(models=[m for m in MODELS if m != model])):
        publisher, world, _, _ = build(tmp_path, sink=sink)
        run(publisher.round())
        run(publisher.changed())
        assert world.reads[model] == 0
        assert not getattr(sink, "recorded", []) and not sink_publications(sink, model)


def sink_publications(sink, model):
    return sink.of(model) if isinstance(sink, Sink) else []


def test_a_reader_that_raises_is_unreadable_and_never_raises(tmp_path):
    async def boom():
        raise RuntimeError("engine down")

    sink = Sink()
    publisher = PanelPublisher([PanelModel(FLOOR, boom)], sink=lambda: sink, state_dir=tmp_path,
                               clock=Clock(), cadence_seconds=lambda: CADENCE)
    run(publisher.round())
    assert sink.of(FLOOR)[0].unreadable


def test_a_sink_that_did_not_take_it_is_offered_it_again_inside_the_cadence(tmp_path):
    class Refusing(Sink):
        def publish(self, publication):
            self.given.append(publication)
            return False

    publisher, world, sink, clock = build(tmp_path, sink=Refusing())
    run(publisher.round())
    run(publisher.round())
    assert len(sink.of(JOBS)) == 2


def test_a_core_action_publishes_what_it_changed_once_inside_the_cadence(tmp_path):
    publisher, world, sink, clock = build(tmp_path)
    run(publisher.round())
    world.bodies[JOBS] = CHANGED[JOBS]
    run(publisher.changed())
    assert len(sink.of(JOBS)) == 2
    # the models the action did not change publish nothing
    assert all(len(sink.of(m)) == 1 for m in (FLOOR, ATTENTION, DECISIONS))


def test_a_burst_of_actions_shares_the_read_that_follows_the_first(tmp_path):
    """A read that began before an action may not show its change, so one caller may ask again; the
    callers queued behind a read that began after they asked are served by it — never one read
    each."""
    publisher, world, sink, clock = build(tmp_path)

    async def three():
        await asyncio.gather(publisher.changed(), publisher.changed(), publisher.changed())

    run(three())
    assert all(1 <= world.reads[m] <= 2 for m in MODELS)
    assert all(len(sink.of(m)) == 1 for m in MODELS)


def test_the_publication_of_one_model_reads_no_other(tmp_path):
    publisher, world, sink, clock = build(tmp_path)
    run(publisher.round(only=JOBS))
    assert world.reads[JOBS] == 1
    assert [world.reads[m] for m in MODELS if m != JOBS] == [0, 0, 0]
    run(publisher.changed(only=FLOOR))
    assert world.reads[FLOOR] == 1 and world.reads[JOBS] == 1


def test_a_restart_remembers_what_was_published(tmp_path):
    publisher, world, sink, clock = build(tmp_path)
    run(publisher.round())
    again, _, _, _ = build(tmp_path, sink=sink, world=world, clock=clock)
    clock.tick(CADENCE + 1)
    run(again.round())
    assert all(len(sink.of(m)) == 1 for m in MODELS)


# ── the wiring: the panel's own bodies, at the board's own cadence, after the core's own actions ──

def test_the_published_body_is_the_panel_routes_body(monkeypatch):
    from beeverforge.api import app as panel

    async def floor(project: str = ""):
        return {"scope": "all", "word": "working", "census": {"running": 1}}

    async def decisions():
        return [{"project": "acme", "issue": "9", "decision": {"question": "q"}}]

    jobs = [{"project": "acme", "issue": "7", "state": "running", "cost_usd": None}]
    monkeypatch.setattr(panel, "floor_state", floor)
    monkeypatch.setattr(panel, "list_jobs", lambda: jobs)
    monkeypatch.setattr(panel, "decisions", decisions)

    held = [{"project": "acme", "issue": "8", "state": "on_hold"}]

    async def attention():
        return held
    monkeypatch.setattr(panel, "attention", attention)

    models = {m.name: m for m in panel.panel_models_to_publish()}
    assert set(models) == set(MODELS)
    assert run(models[FLOOR].read()) == {"scope": "all", "word": "working",
                                         "census": {"running": 1}}
    assert run(models[JOBS].read()) == jobs
    assert run(models[ATTENTION].read()) == held
    assert run(models[DECISIONS].read()) == [
        {"project": "acme", "issue": "9", "decision": {"question": "q"}}]


def test_a_route_that_refuses_is_a_read_that_could_not_be_made(monkeypatch):
    from beeverforge.api import app as panel

    async def decisions():
        raise HTTPException(status_code=503, detail="durable engine unreachable")

    monkeypatch.setattr(panel, "decisions", decisions)
    models = {m.name: m for m in panel.panel_models_to_publish()}
    assert run(models[DECISIONS].read()) is None


def test_the_cadence_is_the_boards_own_poll_seconds():
    class Watched:
        def poll_seconds(self):
            return 5

    class Quick(Watched):
        def poll_seconds(self):
            return 3

    class Unwatched:
        pass

    assert panel_models.cadence([Watched(), Quick(), Unwatched(), None]) == 3
    assert panel_models.cadence([Unwatched(), None]) == panel_models.UNWATCHED_SECONDS
    assert panel_models.cadence([]) == panel_models.UNWATCHED_SECONDS


def test_a_successful_action_tells_its_listener_and_a_refused_one_does_not(monkeypatch):
    told: list[str] = []
    monkeypatch.setattr(actions, "_listeners", [])
    actions.on_performed(told.append)

    actions.announce("anything", actions.done("fine"))
    actions.announce("anything", actions.refused(actions.CONFLICT, "no", reason="conflict"))
    assert told == ["anything"]

    def boom(name):
        raise RuntimeError("listener broke")

    actions.on_performed(boom)
    actions.announce("again", actions.done("fine"))  # a listener that raises is never the failure
    assert told == ["anything", "again"]


def test_perform_announces_the_action_it_ran(monkeypatch):
    import dataclasses

    from beeverforge.actions import catalog

    told: list[str] = []
    monkeypatch.setattr(actions, "_listeners", [])
    actions.on_performed(told.append)

    async def ran(**_kw):
        return actions.done("fine")

    async def refused(**_kw):
        return actions.refused(actions.CONFLICT, "no", reason="conflict")

    for row, expected in ((ran, ["resume"]), (refused, ["resume"])):
        monkeypatch.setattr(catalog, "CATALOG", {
            "resume": dataclasses.replace(catalog.CATALOG["resume"], run=row)})
        run(actions.perform("resume", by=actions.SYSTEM, project="demo", issue="1"))
        assert told == expected


def test_the_panel_is_told_of_actions_only_while_it_serves(monkeypatch):
    from beeverforge.api import app as panel

    async def idle():
        await asyncio.sleep(3600)

    monkeypatch.setattr(panel, "_publish_the_panel_models", idle)
    monkeypatch.setattr(actions, "_listeners", [])

    async def serving():
        assert actions._listeners == []
        async with panel.app.router.lifespan_context(panel.app):
            assert panel._publish_after in actions._listeners
        assert actions._listeners == []

    run(serving())


def test_a_list_body_is_kept_by_the_sqlite_store_as_the_list_it_was(tmp_path):
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    store = SqliteMetricsSink(tmp_path / "metrics.db")
    publisher, world, _sink, clock = build(tmp_path / "state", sink=store)
    run(publisher.round(only=JOBS))
    rows = store.publications("*", JOBS)
    assert [r["body"] for r in rows if r["key"] == "read"] == [BODIES[JOBS]]


def test_an_action_on_another_thread_publishes_on_the_loop_the_panel_serves_on(monkeypatch):
    import threading

    from beeverforge.api import app as panel

    called = threading.Event()

    class Fake:
        async def changed(self):
            called.set()

    monkeypatch.setattr(panel, "the_panel_publisher", lambda: Fake())

    async def serving():
        monkeypatch.setattr(panel, "_panel_loop", asyncio.get_running_loop())
        threading.Thread(target=panel._publish_after, args=("x",)).start()
        for _ in range(200):
            if called.is_set():
                return
            await asyncio.sleep(0.01)

    run(serving())
    assert called.is_set()


def test_an_action_with_no_panel_serving_publishes_nothing(monkeypatch):
    from beeverforge.api import app as panel

    monkeypatch.setattr(panel, "_panel_loop", None)
    panel._publish_after("x")  # no loop, no panel: no error, nothing scheduled
