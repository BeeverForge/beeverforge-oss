"""The trigger axis: "project P changed" is the contract, polled or pushed (#273)."""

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


def test_the_axis_is_born_with_poll_and_http_and_defaults_to_poll(monkeypatch):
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


def test_poll_is_today_s_behaviour_no_receiver_and_next_tick_scans(monkeypatch, scanned):
    from beeverforge.adapters.trigger.registry import build_trigger

    _configure(monkeypatch, kind="poll")
    trigger = build_trigger()
    assert trigger.receiver is False
    outcome = asyncio.run(trigger.project_changed("shop"))
    assert outcome.ok and outcome.data["trigger"] == "poll" and outcome.data["project"] == "shop"
    assert "next tick" in outcome.message and scanned == []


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


def test_the_receiver_takes_project_changed_and_starts_the_same_scan(
        monkeypatch, scanned, caplog):
    _configure(monkeypatch, kind="http", token="trigger-s3cret-value")
    with caplog.at_level(logging.DEBUG):
        answer = _client().post("/hooks/project-changed", json={"project": "shop"},
                                headers={"Authorization": "Bearer trigger-s3cret-value"})
    assert answer.status_code == 200, answer.text
    said = answer.json()
    assert said["ok"] is True and said["trigger"] == "http" and said["project"] == "shop"
    assert said["started"] == ["7"] and "Started 1 job(s)" in said["message"]
    assert len(scanned) == 1 and scanned[0]["name"] == "scan"
    assert scanned[0]["params"] == {"project": "shop"}
    assert scanned[0]["by"].via == "http" and scanned[0]["by"].credential == ""
    assert "trigger-s3cret-value" not in caplog.text and "trigger-s3cret-value" not in answer.text


def test_a_caller_without_the_receivers_credential_is_refused(monkeypatch, scanned, caplog):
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
    assert "trigger-s3cret-value" not in caplog.text and "wrong-secret" not in caplog.text


def test_an_unauthorised_caller_is_refused_before_the_body_is_read(monkeypatch, scanned):
    """No credential is a 401 whatever the body is: a caller cannot learn the body's shape or
    reach the parser by sending nothing, malformed JSON or a vendor's event."""
    _configure(monkeypatch, kind="http", token="trigger-s3cret-value")
    client = _client()
    for kwargs in ({"json": {}}, {"json": {"event": "push"}},
                   {"content": b"not json", "headers": {"Content-Type": "application/json"}}):
        answer = client.post("/hooks/project-changed", **kwargs)
        assert answer.status_code == 401, (kwargs, answer.text)
        assert answer.json()["detail"] == "unauthorized"
    assert scanned == []


def test_a_non_ascii_credential_is_refused_rather_than_raising(monkeypatch, scanned):
    """A credential is bytes to compare: a non-ASCII Bearer header is a refusal (401), never a
    TypeError into a 500, and a configured non-ASCII token refuses an ASCII caller the same way."""
    from beeverforge.adapters.trigger.http import HttpTrigger

    _configure(monkeypatch, kind="http", token="trigger-s3cret-value")
    assert HttpTrigger(token="trigger-s\u00e9cret").authorised("wrong") is False
    assert HttpTrigger(token="trigger-s3cret-value").authorised("\u00e9") is False
    answer = _client().post(
        "/hooks/project-changed", content=b'{"project": "shop"}',
        headers={b"content-type": b"application/json", b"authorization": b"Bearer \xe9"})
    assert answer.status_code == 401, answer.text
    assert scanned == []


def test_the_receivers_actor_can_run_the_scan_action(monkeypatch):
    """The real action layer accepts the trigger's actor: `scan` needs an admin actor, so an
    actor built without that is refused `not_admin` before the scan begins."""
    from beeverforge import actions
    from beeverforge.adapters.trigger.http import HttpTrigger
    from beeverforge.registry import ProjectRegistry

    def missing(self, name):
        raise KeyError(name)

    monkeypatch.setattr(ProjectRegistry, "get", missing)
    monkeypatch.setattr(ProjectRegistry, "list", lambda self: [])
    outcome = asyncio.run(HttpTrigger(token="trigger-s3cret-value").project_changed("shop"))
    assert outcome.code != actions.DENIED, outcome.message
    assert outcome.code == actions.NOT_FOUND, outcome.message


def test_the_receiver_is_absent_with_the_default_poll_trigger(monkeypatch, scanned):
    _configure(monkeypatch, kind="poll", token="trigger-s3cret-value")
    answer = _client().post("/hooks/project-changed", json={"project": "shop"},
                            headers={"Authorization": "Bearer trigger-s3cret-value"})
    assert answer.status_code == 404 and scanned == []


def test_a_trigger_nobody_installed_is_an_answer_and_starts_nothing(monkeypatch, scanned):
    _configure(monkeypatch, kind="push", token="trigger-s3cret-value")
    answer = _client().post("/hooks/project-changed", json={"project": "shop"},
                            headers={"Authorization": "Bearer trigger-s3cret-value"})
    assert answer.status_code == 503 and scanned == []


def test_a_vendor_s_event_shape_is_not_the_contract(monkeypatch, scanned):
    _configure(monkeypatch, kind="http", token="trigger-s3cret-value")
    answer = _client().post("/hooks/project-changed",
                            json={"event": "push", "repository": {"name": "shop"}},
                            headers={"Authorization": "Bearer trigger-s3cret-value"})
    assert answer.status_code == 422 and scanned == []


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
