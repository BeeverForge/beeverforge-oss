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
from temporalio.service import RPCError, RPCStatusCode

from beeverforge import floor
from beeverforge.runtime.temporal import view as tv

NOW = datetime(2026, 9, 24, 8, 41, tzinfo=UTC)
SID = "beeverforge-techlead-watch-acme"
COMMAND = "beeverforge act enable -p acme"
NOT_FOUND = ("workflow not found for ID: temporal-sys-scheduler:" + SID)


class _Raises:
    """The engine's answer to `describe`: an `RPCError` with `status`, as temporalio raises it, or
    a plain error (a connection that failed before the engine said anything)."""

    def __init__(self, message: str, status=None):
        self.message, self.status = message, status

    def get_schedule_handle(self, _id):
        message, status = self.message, self.status

        async def describe():
            if status is None:
                raise RuntimeError(message)
            raise RPCError(message, status, b"")

        return type("H", (), {"describe": staticmethod(describe)})()


def _read(message: str, status=None) -> dict:
    return asyncio.run(tv.intake(_Raises(message, status)))


@pytest.fixture(autouse=True)
def _one_watcher(monkeypatch):
    monkeypatch.setattr(tv, "_watcher_schedule_ids", lambda: [SID])


def test_a_schedule_the_engine_does_not_have_is_read_as_not_created_with_its_command():
    got = _read(NOT_FOUND, RPCStatusCode.NOT_FOUND)["watchers"][SID]
    assert got["known"] is False
    assert got["state"] == "not_created", got
    assert got["command"] == COMMAND, got


def test_the_words_not_found_under_another_status_are_still_unreadable():
    """The status decides, not the text: an UNAVAILABLE engine whose message happens to read
    "workflow not found" has not said the schedule is missing."""
    got = _read(NOT_FOUND, RPCStatusCode.UNAVAILABLE)["watchers"][SID]
    assert got.get("state") != "not_created", got
    got = _read(NOT_FOUND)["watchers"][SID]
    assert got.get("state") != "not_created", got


def test_a_missing_namespace_is_not_a_schedule_never_created():
    """NOT_FOUND about the namespace means the engine is not the one meant, and `act enable` would
    not help: still unreadable, as `actions.catalog._running` reads it."""
    from temporalio.api.common.v1 import GrpcStatus
    from temporalio.api.errordetails.v1 import NamespaceNotFoundFailure

    status = GrpcStatus()
    status.details.add().Pack(NamespaceNotFoundFailure(namespace="nope"))

    class _Gone(_Raises):
        def get_schedule_handle(self, _id):
            async def describe():
                raise RPCError("namespace nope is not found", RPCStatusCode.NOT_FOUND,
                               status.SerializeToString())

            return type("H", (), {"describe": staticmethod(describe)})()

    got = asyncio.run(tv.intake(_Gone("")))["watchers"][SID]
    assert got.get("state") != "not_created", got
    assert not got.get("command"), got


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
    watcher = _read(NOT_FOUND, RPCStatusCode.NOT_FOUND)["watchers"][SID]
    said = _said(floor.state(_inputs(watcher), "acme"))
    assert "not created" in said and COMMAND in said, said
    assert "could not read whether the techlead-watch-acme" not in said, said


def test_the_panel_text_for_an_unreadable_engine_keeps_the_unreadable_wording():
    watcher = _read("connection refused")["watchers"][SID]
    said = _said(floor.state(_inputs(watcher), "acme"))
    assert "it could not read whether the techlead-watch-acme round is running" in said, said
    assert "not created" not in said, said


def test_the_command_it_names_creates_the_round_of_a_project_already_enabled(tmp_path, monkeypatch):
    """The remedy is said exactly where the project is enabled and its round is missing, so it is
    proven there: `beeverforge act enable -p <project>` (the `enable` action with only `project`,
    as the CLI passes it) creates the missing rounds of an enabled project, never "already enabled".
    """
    import asyncio

    from beeverforge import actions
    from beeverforge.actions.base import Actor
    from beeverforge.runtime.temporal import schedule
    from tests.test_a_project_s_rounds_follow_its_enabled_switch import _Engine, _register, _rounds

    fake = _Engine()

    async def _connect(*_a, **_k):
        return fake

    monkeypatch.setattr(schedule, "connect", _connect)
    _register(tmp_path, monkeypatch, enabled=True, name="acme")

    outcome = asyncio.run(asyncio.wait_for(actions.perform(
        "enable", by=Actor(id="t", via="test", admin=True), project="acme"), timeout=10))

    assert outcome.ok, outcome.message
    assert fake.existing == _rounds("acme"), fake.events
