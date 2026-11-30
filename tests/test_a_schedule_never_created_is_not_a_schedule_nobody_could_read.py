"""#692: a round whose schedule was never created is said as not created, with the command that
creates it — a different fact from an engine that could not be read.

The engine answers `workflow not found for ID: temporal-sys-scheduler:beeverforge-techlead-watch-
<project>` for a schedule that does not exist, and every page said "it could not read whether the
techlead-watch-<project> round is running". `beeverforge act enable -p <project>` creates the
project's rounds (the same action the panel's switch performs).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from beeverforge import floor
from beeverforge.runtime.temporal import view as tv

NOW = datetime(2026, 9, 24, 8, 41, tzinfo=UTC)
SID = "beeverforge-techlead-watch-acme"
COMMAND = "beeverforge act enable -p acme"
NOT_FOUND = ("workflow not found for ID: temporal-sys-scheduler:" + SID)


class _Raises:
    def __init__(self, message: str):
        self.message = message

    def get_schedule_handle(self, _id):
        message = self.message

        async def describe():
            raise RuntimeError(message)

        return type("H", (), {"describe": staticmethod(describe)})()


def _read(message: str) -> dict:
    return asyncio.run(tv.intake(_Raises(message)))


@pytest.fixture(autouse=True)
def _one_watcher(monkeypatch):
    monkeypatch.setattr(tv, "_watcher_schedule_ids", lambda: [SID])


def test_a_schedule_the_engine_does_not_have_is_read_as_not_created_with_its_command():
    got = _read(NOT_FOUND)["watchers"][SID]
    assert got["known"] is False
    assert got["state"] == "not_created", got
    assert got["command"] == COMMAND, got


def test_an_engine_that_cannot_be_read_is_still_unreadable():
    got = _read("connection refused")["watchers"][SID]
    assert got["known"] is False
    assert got.get("state") != "not_created", got
    assert not got.get("command"), got


def _inputs(watcher: dict) -> floor.FloorInputs:
    intake = {"known": True, "on": True, "note": "", "every_s": 180, "fired_ago_s": 60,
              "next_in_s": 120, "num_actions": 100, "created_ago_s": 90000,
              "fired_at": "2026-09-24T08:40:16Z", "next_at": "2026-09-24T08:43:16Z",
              "watchers": {SID: watcher}}
    return floor.FloorInputs(
        jobs=[], intake=intake, inbox=None, budget={"state": "ok"},
        projects=[{"name": "acme", "enabled": True,
                   "box": {"state": "proven", "gate": "", "detail": ""}}],
        connected=True, engine_address="engine:7233", now=NOW)


def _said(state) -> str:
    return " | ".join([state.line, *(c["clause"] for c in state.also)])


def test_the_panel_text_says_not_created_and_names_the_command():
    watcher = _read(NOT_FOUND)["watchers"][SID]
    said = _said(floor.state(_inputs(watcher), "acme"))
    assert "not created" in said and COMMAND in said, said
    assert "could not read whether the techlead-watch-acme" not in said, said


def test_the_panel_text_for_an_unreadable_engine_keeps_the_unreadable_wording():
    watcher = _read("connection refused")["watchers"][SID]
    said = _said(floor.state(_inputs(watcher), "acme"))
    assert "it could not read whether the techlead-watch-acme round is running" in said, said
    assert "not created" not in said, said
