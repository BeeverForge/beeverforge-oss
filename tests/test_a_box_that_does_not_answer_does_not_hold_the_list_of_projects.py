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


class NumberedReads:
    """Reads of `beta`'s box that each say which they are (`read 1`, `read 2`) and each return when
    the case opens its own gate, and every wait the product makes for one of them."""

    def __init__(self, others, wait) -> None:
        self._others, self._wait = others, wait
        self._changed = threading.Condition()
        self.gates = [threading.Event(), threading.Event()]
        self.begun = 0
        self.out = 0
        self.most_out = 0
        self._waited_on: list = []

    def health(self, project) -> dict:
        if project.name != "beta":
            return self._others(project)
        with self._changed:
            self.begun += 1
            number = self.begun
            self.out += 1
            self.most_out = max(self.most_out, self.out)
        if number <= len(self.gates):
            self.gates[number - 1].wait(30)
        with self._changed:
            self.out -= 1
        return dict(PROVEN, image=f"read {number}")

    def wait(self, futures, timeout=None):
        read = app_module._box_reads.get("beta")
        if read is not None and read.answer in futures:
            with self._changed:
                self._waited_on.append(read.answer)
                self._changed.notify_all()
        return self._wait(futures, timeout=timeout)

    def until_waited_for(self, number: int, by: int) -> None:
        """Returns once `by` requests wait for the `number`-th read that anybody waited for."""
        def reached() -> bool:
            reads = list(dict.fromkeys(self._waited_on))
            return len(reads) >= number and self._waited_on.count(reads[number - 1]) >= by

        with self._changed:
            assert self._changed.wait_for(reached, PATIENCE), f"nobody waits for read {number}"


@pytest.fixture
def numbered(deployment, monkeypatch):
    reads = NumberedReads(deployment.boxes.health, app_module.wait_for_futures)
    monkeypatch.setattr(app_module, "_box_health", reads.health)
    monkeypatch.setattr(app_module, "wait_for_futures", reads.wait)
    # these cases order the requests themselves: no read is to be given up on in between
    monkeypatch.setattr(app_module, "_BOX_READ_LIMIT_S", PATIENCE)
    yield reads
    for gate in reads.gates:
        gate.set()


def _ask_apart(client) -> tuple[threading.Thread, list]:
    """One request for the list, on its way; its answer is in the list once the thread ends."""
    answers: list = []
    thread = threading.Thread(target=lambda: answers.extend(_ask_together(client, 1)), daemon=True)
    thread.start()
    return thread, answers


def _beta_read_by(answers: list) -> str:
    assert _states(answers[0])["beta"] == "proven"
    return {row["name"]: row["box"]["image"] for row in answers[0].json()}["beta"]


def test_a_box_forgotten_while_its_read_is_out_is_read_again_after_it(deployment, numbered):
    """A proof or an edit forgets the box: what a read begun before it says is not the answer."""
    first, _ = _ask_apart(deployment.client)
    numbered.until_waited_for(1, by=1)
    app_module._forget_box("beta")
    later, answered = _ask_apart(deployment.client)
    numbered.until_waited_for(1, by=2)
    numbered.gates[1].set()
    numbered.gates[0].set()
    later.join(PATIENCE)
    first.join(PATIENCE)
    assert _beta_read_by(answered) == "read 2"
    assert numbered.begun == 2


def test_a_box_forgotten_before_a_request_comes_to_wait_for_it_answers_from_a_later_read(
        deployment, numbered, monkeypatch):
    """The request began the read, and the forget came before it got to waiting for it."""
    arrived, go_on = threading.Event(), threading.Event()
    bounded = app_module._bounded_box_health

    def held_back(project) -> dict:
        if project.name == "beta" and not arrived.is_set():
            arrived.set()
            go_on.wait(PATIENCE)
        return bounded(project)

    monkeypatch.setattr(app_module, "_bounded_box_health", held_back)
    first, first_answered = _ask_apart(deployment.client)
    assert arrived.wait(PATIENCE)
    app_module._forget_box("beta")
    go_on.set()
    later, later_answered = _ask_apart(deployment.client)
    numbered.until_waited_for(1, by=2)
    numbered.gates[0].set()
    numbered.until_waited_for(2, by=2)
    numbered.gates[1].set()
    first.join(PATIENCE)
    later.join(PATIENCE)
    assert _beta_read_by(first_answered) == "read 2"
    assert _beta_read_by(later_answered) == "read 2"
    assert numbered.begun == 2
    assert numbered.most_out == 1
