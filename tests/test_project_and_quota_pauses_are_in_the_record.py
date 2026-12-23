"""Pickup switches and vendor-quota pauses are readable in the record (#510).

The record said what happened to a card and nothing about the factory standing still: turning a
project's pickup off or on, and a vendor quota pausing the poller and letting it go, left no
`card_transition` row, so a reader of the journal could not tell an idle hour from a paused one.

The rules held here:

  · turning pickup off and on records one `pickup_off` and one `pickup_on`, each carrying the
    person's id in `by`; a repeated call that changes nothing records nothing;
  · a vendor quota's pause and its end record `paused` and `resumed` once each per episode,
    however many ticks the episode spans, `by` being `quota`;
  · readers that do not know these events ignore them instead of breaking;
  · the record's reference names every new event and says how a reader that does not know one
    behaves;
  · no test waits on the clock: fixed values and repeated calls only.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EVENTS = ("pickup_off", "pickup_on", "paused", "resumed")


def _sink():
    from beeverforge.lifecycle import record

    return record.keyed_sink()


def _rows(project: str = "acme") -> list[dict]:
    from beeverforge.lifecycle import record

    return _sink().records_under(project, record.PROJECT_PREFIX)


def _events(project: str = "acme") -> list[tuple[str, str]]:
    return [(str((row.get("extra") or {}).get("event") or ""),
             str((row.get("extra") or {}).get("by") or ""))
            for row in _rows(project)]


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().add(Project(
        name="acme", repo_path=str(tmp_path), language="en",
        tracker=ProviderRef(kind="local", repo="acme", options={}),
        forge=ProviderRef(kind="local", repo="acme", options={})))
    from beeverforge.runtime.temporal import schedule

    async def _scheduled(*_a, **_k):
        return []

    monkeypatch.setattr(schedule, "schedule_project_rounds", _scheduled)
    return tmp_path


def _enable(enabled: bool):
    from beeverforge import actions
    from beeverforge.actions.base import Actor

    return asyncio.run(actions.perform(
        "enable", project="acme", enabled=enabled,
        by=Actor(id="ana@acme.example", display="Ana", via="panel", admin=True)))


def _budget(state: str, *projects: str, kind: str = "github") -> dict:
    return {"kind": kind, "projects": list(projects), "state": state, "vendor": "GitHub",
            "resource": "graphql", "remaining": 12 if state == "low" else 5000,
            "limit": 5000, "reset_epoch": 0, "floor": 200}


# ── pickup off and on ───────────────────────────────────────────────────────────────────────────

def test_turning_pickup_off_and_on_records_one_event_each_with_the_person(deployment):
    assert _enable(False).ok
    assert _enable(True).ok

    assert _events() == [("pickup_off", "ana@acme.example"),
                         ("pickup_on", "ana@acme.example")]


def test_a_repeated_call_that_changes_nothing_records_nothing(deployment):
    assert _enable(True).ok
    assert _enable(True).ok
    assert _events() == []

    assert _enable(False).ok
    assert _enable(False).ok
    assert _events() == [("pickup_off", "ana@acme.example")]


# ── vendor quota pause and resume ───────────────────────────────────────────────────────────────

def _one_tick(monkeypatch, state: str, projects: tuple[str, ...] = ("acme",)):
    from beeverforge.floor import reading
    from beeverforge.runtime.temporal import activities

    monkeypatch.setattr(reading, "budgets", lambda *_a, **_k: [_budget(state, *projects)])
    return asyncio.run(activities.tracker_budgets())


def test_a_quota_pause_and_its_end_record_once_each_across_ticks(deployment, monkeypatch):
    for _ in range(3):
        _one_tick(monkeypatch, "low")
    assert _events() == [("paused", "quota")]

    for _ in range(3):
        _one_tick(monkeypatch, "ok")
    assert _events() == [("paused", "quota"), ("resumed", "quota")]

    _one_tick(monkeypatch, "low")
    assert _events() == [("paused", "quota"), ("resumed", "quota"), ("paused", "quota")]


def test_an_ordinary_tick_records_no_pause(deployment, monkeypatch):
    _one_tick(monkeypatch, "ok")

    assert _events() == []


# ── readers that do not know the events ─────────────────────────────────────────────────────────

def test_a_reader_that_does_not_know_the_new_events_ignores_them():
    from beeverforge.lifecycle import record, story

    history = record.History(rows=(
        record.Row(card="12", seq=1, event_id="a", event="filed", by="ana",
                   after="backlog", ts="2026-12-20T10:00:00+00:00"),
        record.Row(card="12", seq=2, event_id="b", event="pickup_off", by="ana"),
        record.Row(card="12", seq=3, event_id="c", event="paused", by="quota"),
    ))

    told = story.story(history, card="12")
    assert told.filed is not None and told.stopped == ()
    filed_only = record.History(rows=history.rows[:1])
    assert story.account(history, card="12") == story.account(filed_only, card="12")


def test_the_card_histories_skip_the_projects_own_rows():
    from beeverforge.lifecycle import record

    rows = [{"sk": "project#00000001", "ticket": "", "extra": {"event": "pickup_off"}},
            {"sk": "project#00000002", "ticket": "", "extra": {"event": "paused"}}]

    assert record.histories(rows) == {}


# ── the record's reference ──────────────────────────────────────────────────────────────────────

def test_the_records_reference_names_the_new_events_and_how_unknown_ones_are_read():
    import re

    text = (ROOT / "docs" / "reference" / "metrics.md").read_text()
    compact = " ".join(text.split())

    assert "`project#<seq:08d>`" in compact
    for event in EVENTS:
        assert re.search(rf"^\| `{event}` \|", text, re.M), (
            f"the record's reference omits the row for {event}")
    assert "ignored" in compact.lower()
    assert "| `paused` |" in text and "| `quota` |" in text


def test_a_record_that_cannot_be_read_back_after_a_pause_does_not_fail_the_tick(
        deployment, monkeypatch):
    from beeverforge.floor import reading
    from beeverforge.lifecycle import project as project_record
    from beeverforge.runtime.temporal import activities

    real = project_record.record.read_events
    reads = {"n": 0}

    def flaky(sink, project):
        reads["n"] += 1
        if reads["n"] >= 3:
            raise RuntimeError("the store could not be read back after the write")
        return real(sink, project)

    monkeypatch.setattr(project_record.record, "read_events", flaky)
    monkeypatch.setattr(reading, "budgets", lambda *_a, **_k: [_budget("low", "acme")])

    rows = asyncio.run(activities.tracker_budgets())

    assert rows and rows[0]["state"] == "low"
    monkeypatch.setattr(project_record.record, "read_events", real)
    assert _events() == [("paused", "quota")]


def test_a_store_that_cannot_be_built_costs_neither_the_switch_nor_the_tick(monkeypatch):
    from beeverforge.lifecycle import project as project_record
    from beeverforge.lifecycle import record

    def broken():
        raise ValueError("unknown metrics sink")

    monkeypatch.setattr(record, "keyed_sink", broken)

    assert project_record.pickup("demo", enabled=False, by="ana") is False
    project_record.for_budgets([{"kind": "github", "state": "low", "projects": ["demo"]}])
    assert project_record.events("demo") == ()
