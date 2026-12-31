"""The list of projects reads each project's box, and a read may not come back in time: a git
fetch, a docker call, a sync another process holds. The list answers within a limit, tells that
project's box as `unknown`, and starts no second read of a box while one is out.

The real route, with the box's health read replaced by one a case can hold."""

from __future__ import annotations

import logging
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from beeverforge.api import app as app_module
from tests.test_a_credential_is_confined_to_projects import _write_registry

PROJECTS = ("alpha", "beta", "gamma")
LIMIT = 0.5
PROVEN = {"state": "proven", "gate": "", "detail": "", "image": "box:1", "at": "today"}
#: Far above the limit and far below "never": what a case waits before it calls an answer missing.
PATIENCE = 8.0


class Boxes:
    """The box reads of a deployment: the ones named in `held` do not return until `release`."""

    def __init__(self) -> None:
        self.held: set[str] = set()
        self.release = threading.Event()
        self.asked: list[str] = []

    def health(self, project) -> dict:
        self.asked.append(project.name)
        if project.name in self.held:
            self.release.wait(30)
        return dict(PROVEN)


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    registry = tmp_path / "registry.yaml"
    _write_registry(registry, PROJECTS, tmp_path)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(registry))
    for name in ("BEEVERFORGE_IDENTITY", "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                 "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS",
                 "BEEVERFORGE_BOARD_TOKEN", "BEEVERFORGE_BOARD_TOKENS"):
        monkeypatch.delenv(name, raising=False)
    boxes = Boxes()
    monkeypatch.setattr(app_module, "_box_health", boxes.health)
    monkeypatch.setattr(app_module, "_BOX_READ_LIMIT_S", LIMIT, raising=False)
    yield SimpleNamespace(client=TestClient(app_module.app), boxes=boxes)
    boxes.release.set()
    _settled()


def _settled() -> None:
    until = time.monotonic() + PATIENCE
    while any(t.name.startswith("box-read-") for t in threading.enumerate()):
        assert time.monotonic() < until, "a box read outlived its release"
        time.sleep(0.01)


def _ask_together(client, times: int) -> list:
    """`times` requests for the list at once; an answer that does not come is `None`."""
    answers: list = [None] * times

    def ask(at: int) -> None:
        answers[at] = client.get("/api/v1/projects")

    threads = [threading.Thread(target=ask, args=(at,), daemon=True) for at in range(times)]
    for thread in threads:
        thread.start()
    until = time.monotonic() + PATIENCE
    for thread in threads:
        thread.join(max(0.0, until - time.monotonic()))
    return answers


def _states(response) -> dict[str, str]:
    assert response is not None, "the list of projects did not answer"
    assert response.status_code == 200, response.text
    return {row["name"]: row["box"]["state"] for row in response.json()}


def _gave_up_on(caplog, name: str) -> list:
    return [r for r in caplog.records
            if r.levelno == logging.WARNING and "gave up" in r.getMessage()
            and name in r.getMessage()]


def test_a_box_that_does_not_answer_is_told_as_unknown_and_the_others_as_they_are(
        deployment, caplog):
    deployment.boxes.held = {"beta"}
    with caplog.at_level(logging.WARNING):
        answer = _ask_together(deployment.client, 1)[0]
    assert _states(answer) == {"alpha": "proven", "beta": "unknown", "gamma": "proven"}
    rows = {row["name"]: row["box"] for row in answer.json()}
    assert rows["alpha"] == PROVEN
    assert set(rows["beta"]) == {"state", "detail", "gate", "image", "at"}
    assert len(_gave_up_on(caplog, "beta")) == 1
    assert not _gave_up_on(caplog, "alpha") and not _gave_up_on(caplog, "gamma")


def test_several_boxes_that_do_not_answer_cost_one_limit_and_not_one_each(deployment, monkeypatch):
    monkeypatch.setattr(app_module, "_BOX_READ_LIMIT_S", 2.0, raising=False)
    deployment.boxes.held = set(PROJECTS)
    began = time.monotonic()
    answer = _ask_together(deployment.client, 1)[0]
    assert _states(answer) == dict.fromkeys(PROJECTS, "unknown")
    assert time.monotonic() - began < 4.0


def test_requests_that_arrive_while_a_box_is_being_read_start_no_second_read_of_it(
        deployment, caplog):
    deployment.boxes.held = {"beta"}
    with caplog.at_level(logging.WARNING):
        answers = _ask_together(deployment.client, 12)
        later = _ask_together(deployment.client, 3)
    for answer in answers + later:
        assert _states(answer)["beta"] == "unknown"
    assert deployment.boxes.asked.count("beta") == 1
    assert len(_gave_up_on(caplog, "beta")) == 1


def test_a_box_that_answers_at_last_is_read_again_and_told_as_it_is(deployment):
    deployment.boxes.held = {"beta"}
    assert _states(_ask_together(deployment.client, 1)[0])["beta"] == "unknown"
    deployment.boxes.held = set()
    deployment.boxes.release.set()
    _settled()
    assert _states(_ask_together(deployment.client, 1)[0])["beta"] == "proven"
    assert deployment.boxes.asked.count("beta") == 2


def test_the_stream_does_not_remember_a_box_it_gave_up_on(deployment):
    deployment.boxes.held = {"beta"}
    first = app_module._stream_snapshot("")["projects"]
    assert {r["name"]: r["box"]["state"] for r in first}["beta"] == "unknown"
    deployment.boxes.held = set()
    deployment.boxes.release.set()
    _settled()
    second = app_module._stream_snapshot("")["projects"]
    assert {r["name"]: r["box"]["state"] for r in second}["beta"] == "proven"
    # the two that answered are remembered, the one given up on was asked again
    assert sorted(deployment.boxes.asked) == ["alpha", "beta", "beta", "gamma"]


def test_a_box_forgotten_while_its_read_is_out_is_read_again_after_it(deployment):
    """A proof or an edit forgets the box: what a read begun before it says is not the answer."""
    deployment.boxes.held = {"beta"}
    first = threading.Thread(target=_ask_together, args=(deployment.client, 1), daemon=True)
    first.start()
    until = time.monotonic() + PATIENCE
    while "beta" not in deployment.boxes.asked:
        assert time.monotonic() < until
        time.sleep(0.01)
    app_module._forget_box("beta")
    deployment.boxes.held = set()
    threading.Timer(0.1, deployment.boxes.release.set).start()
    assert _states(_ask_together(deployment.client, 1)[0])["beta"] == "proven"
    first.join(PATIENCE)
    assert deployment.boxes.asked.count("beta") == 2
