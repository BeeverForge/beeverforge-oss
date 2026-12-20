"""The trigger axis: 'project P changed' is the one contract, pushed or polled (#273).

Two rows on the axis, both in the open tree: `poll` (the default, and today's three-minute
schedule) and `http` (an authenticated HTTP receiver that takes `{"project": "P"}` and starts the
same `scan` action the poller's work is started through). Polling stays the fallback when the HTTP
receiver is configured, and a caller without the receiver's credential is refused.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

CALLS: list[dict] = []


def _configure(monkeypatch, *, kind: str = "http", token: str | None = "trigger-secret"):
    monkeypatch.setenv("BEEVERFORGE_TRIGGER", kind)
    if token is None:
        monkeypatch.delenv("BEEVERFORGE_TRIGGER_TOKEN", raising=False)
    else:
        monkeypatch.setenv("BEEVERFORGE_TRIGGER_TOKEN", token)


@pytest.fixture
def scanned(monkeypatch):
    """The `scan` action, recorded and answered as the real one does for one started card."""
    from beeverforge import actions

    CALLS.clear()

    async def fake(name, /, *, by, **params):
        CALLS.append({"name": name, "by": by, "params": params})
        return actions.done("Started 1 job(s): #7", started=["7"], skipped=[], todo=["7"],
                            running=[])

    monkeypatch.setattr(actions, "perform", fake)
    yield CALLS
    CALLS.clear()


def _client():
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    return TestClient(app)


# ── the axis exists, is born with two, and defaults to the poll ─────────────────────────────────

def test_the_trigger_axis_is_born_with_poll_and_http_and_defaults_to_poll(monkeypatch):
    from beeverforge.adapters.trigger.base import Trigger
    from beeverforge.adapters.trigger.http import HttpTrigger
    from beeverforge.adapters.trigger.poll import PollTrigger
    from beeverforge.adapters.trigger.registry import TRIGGERS, build_trigger, kind

    assert {"poll", "http"} <= set(TRIGGERS)
    monkeypatch.delenv("BEEVERFORGE_TRIGGER", raising=False)
    assert kind() == "poll"
    default = build_trigger()
    assert isinstance(default, PollTrigger) and isinstance(default, Trigger)
    assert isinstance(build_trigger("http"), HttpTrigger)
    assert default.receiver is False and default.polling_fallback is True
    assert build_trigger("http").polling_fallback is True


def test_an_unknown_trigger_kind_raises_naming_the_rows(monkeypatch):
    from beeverforge.adapters.trigger.registry import build_trigger

    monkeypatch.setenv("BEEVERFORGE_TRIGGER", "push")
    with pytest.raises(ValueError, match="unknown trigger") as raised:
        build_trigger()
    assert "poll" in str(raised.value) and "http" in str(raised.value)


def test_poll_is_today_s_behaviour_no_receiver_and_the_poller_picks_the_project_up_next_tick(
        monkeypatch, scanned):
    from beeverforge.adapters.trigger.registry import build_trigger

    _configure(monkeypatch, kind="poll")
    trigger = build_trigger()
    assert trigger.receiver is False
    outcome = asyncio.run(trigger.project_changed("shop"))
    assert outcome.ok and outcome.data["trigger"] == "poll" and outcome.data["project"] == "shop"
    assert "next tick" in outcome.message
    assert scanned == []


def test_polling_stays_the_fallback_when_the_http_receiver_is_configured(monkeypatch):
    from beeverforge.runtime.temporal import schedule

    _configure(monkeypatch, kind="http")
    created: list[tuple[str, object]] = []

    class _Client:
        async def create_schedule(self, sid, sched):
            created.append((sid, sched))

    async def _connect():
        return _Client()

    monkeypatch.setattr(schedule, "connect", _connect)
    asyncio.run(schedule.ensure_poller())
    assert [sid for sid, _ in created] == [schedule.SCHEDULE_ID]
    assert created[0][1].action.id == "beeverforge-poll"


# ── the receiver takes "project P changed" and starts the same scan ─────────────────────────────

def test_the_http_receiver_takes_project_changed_and_starts_the_same_scan(
        monkeypatch, scanned, caplog):
    _configure(monkeypatch, kind="http", token="trigger-s3cret-value")
    with caplog.at_level(logging.DEBUG):
        answer = _client().post("/hooks/project-changed", json={"project": "shop"},
                                headers={"Authorization": "Bearer trigger-s3cret-value"})

    assert answer.status_code == 200, answer.text
    said = answer.json()
    assert said["ok"] is True and said["trigger"] == "http" and said["project"] == "shop"
    assert said["started"] == ["7"] and "Started 1 job(s)" in said["message"]
    assert len(scanned) == 1
    call = scanned[0]
    assert call["name"] == "scan" and call["params"] == {"project": "shop"}
    assert call["by"].via == "http" and call["by"].credential == ""
    assert "trigger-s3cret-value" not in caplog.text
    assert "trigger-s3cret-value" not in answer.text


def test_a_caller_without_the_receivers_credential_is_refused_and_nothing_is_scanned(
        monkeypatch, scanned, caplog):
    _configure(monkeypatch, kind="http", token="trigger-s3cret-value")
    client = _client()
    with caplog.at_level(logging.DEBUG):
        for headers in ({}, {"Authorization": "Bearer wrong-secret"},
                        {"Authorization": "Bearer "}, {"Authorization": "Basic dXNlcjpwYXNz"}):
            answer = client.post("/hooks/project-changed", json={"project": "shop"},
                                 headers=headers)
            assert answer.status_code == 401, (headers, answer.text)
            assert answer.json()["detail"] == "unauthorized"
    assert scanned == []
    assert "trigger-s3cret-value" not in caplog.text
    assert "wrong-secret" not in caplog.text


def test_the_receiver_is_absent_with_the_default_poll_trigger(monkeypatch, scanned):
    _configure(monkeypatch, kind="poll", token="trigger-s3cret-value")
    answer = _client().post("/hooks/project-changed", json={"project": "shop"},
                            headers={"Authorization": "Bearer trigger-s3cret-value"})
    assert answer.status_code == 404
    assert scanned == []


def test_a_vendor_s_event_shape_is_not_the_contract(monkeypatch, scanned):
    _configure(monkeypatch, kind="http", token="trigger-s3cret-value")
    answer = _client().post("/hooks/project-changed",
                            json={"event": "push", "repository": {"name": "shop"}},
                            headers={"Authorization": "Bearer trigger-s3cret-value"})
    assert answer.status_code == 422
    assert scanned == []


def test_the_receivers_credential_is_resolved_through_the_credential_store(
        monkeypatch, scanned, tmp_path):
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700, exist_ok=True)
    directory.chmod(0o700)
    secret = directory / "BEEVERFORGE_TRIGGER_TOKEN"
    secret.write_text("file-trigger-secret", encoding="utf-8")
    secret.chmod(0o600)
    _configure(monkeypatch, kind="http", token=None)
    monkeypatch.setenv("BEEVERFORGE_CREDENTIAL_STORE", "file")
    monkeypatch.setenv("BEEVERFORGE_CREDENTIAL_DIR", str(directory))

    answer = _client().post("/hooks/project-changed", json={"project": "shop"},
                            headers={"Authorization": "Bearer file-trigger-secret"})
    assert answer.status_code == 200, answer.text
    assert [c["params"] for c in scanned] == [{"project": "shop"}]

    monkeypatch.setenv("BEEVERFORGE_CREDENTIAL_STORE", "env")
    monkeypatch.delenv("BEEVERFORGE_TRIGGER_TOKEN", raising=False)
    refused = _client().post("/hooks/project-changed", json={"project": "shop"},
                             headers={"Authorization": "Bearer file-trigger-secret"})
    assert refused.status_code == 401
