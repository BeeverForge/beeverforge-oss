"""#689: a project registered from the panel's form ends with a board a card can be placed on.

`POST /api/projects` registered the project and did nothing else, so on a fresh install the first
card filed from the panel answered "Not everything landed yet (place:backlog: failed …)", the board
read answered `"columns": []`, and the project page could not read whether its tech-lead round ran.
`beeverforge project init` makes all three. The add route now runs the catalogue's project-init
steps (`catalog._project_init_steps`, the one copy) and its own schedules step, says each step, and
leaves the project registered whatever a step came to.

Through the API test client, on a one-machine deployment: the local board is a file under the test's
own directory and the scheduler is a fake. No Docker, no network.
"""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from beeverforge.registry import ProjectRegistry
from tests import one_machine as om


@pytest.fixture
def scheduled(monkeypatch):
    """The scheduler, faked: the names whose rounds were asked for."""
    from beeverforge.runtime.temporal import schedule

    asked: list[str] = []

    async def schedule_project_rounds(name: str) -> list[str]:
        asked.append(name)
        return [f"created {name}"]

    monkeypatch.setattr(schedule, "schedule_project_rounds", schedule_project_rounds)
    return asked


@pytest.fixture
def panel(tmp_path, monkeypatch, scheduled):
    from beeverforge.api.app import app as api

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "")
    om.a_deployment(tmp_path, monkeypatch=monkeypatch)
    return TestClient(api)


def _register(panel, repo) -> dict:
    r = panel.post("/api/projects", json={"name": "myapp", "repo_path": str(repo)})
    assert r.status_code == 200, r.text
    return r.json()


def _columns(root) -> list[str]:
    with sqlite3.connect(root / "board.db") as db:
        return [
            name
            for (name,) in db.execute(
                "SELECT name FROM columns WHERE project = 'myapp' ORDER BY position"
            )
        ]


def _steps(answer: dict) -> dict[str, dict]:
    return {s["step"]: s for s in answer["steps"]}


def test_a_registered_local_project_has_the_platforms_columns_a_manifest_and_its_schedules(
    panel, tmp_path, scheduled
):
    repo = om.a_repository(tmp_path)

    answer = _register(panel, repo)

    assert answer["ok"] is True, answer
    assert _columns(tmp_path)[:2] == ["Backlog", "TO-DO"], _columns(tmp_path)
    assert (repo / ".beeverforge" / "project.yaml").exists(), "no manifest was scaffolded"
    assert scheduled == ["myapp"], "the project's rounds were not scheduled"
    assert {"board", "manifest", "schedules"} <= set(_steps(answer))


def test_a_card_filed_right_after_lands_in_backlog(panel, tmp_path):
    repo = om.a_repository(tmp_path)
    _register(panel, repo)

    code, out = om.cli(
        "act",
        "card_create",
        "-p",
        "myapp",
        "-P",
        "title=First card",
        "-P",
        "body=filed right after the form",
    )
    assert code == 0, out
    assert "Not everything landed" not in out, out

    board = panel.get("/api/board/myapp").json()
    assert [c["column"] for c in board["cards"]] == ["Backlog"], board


def test_the_add_route_runs_the_catalogues_own_project_init_steps(panel, tmp_path, monkeypatch):
    from beeverforge.actions import catalog

    ran: list[str] = []
    real = catalog._project_init_steps

    def spy(name, **kw):
        ran.append(name)
        return real(name, **kw)

    monkeypatch.setattr(catalog, "_project_init_steps", spy)

    _register(panel, om.a_repository(tmp_path))

    assert ran == ["myapp"], "the add route did not reach the catalogue's project-init steps"


def test_a_step_that_fails_is_named_and_the_project_stays_registered(
    panel, tmp_path, scheduled, monkeypatch
):
    from beeverforge.runtime.temporal import schedule

    async def refuse(name: str) -> list[str]:
        raise RuntimeError("the engine is down")

    monkeypatch.setattr(schedule, "schedule_project_rounds", refuse)

    answer = _register(panel, om.a_repository(tmp_path))

    assert answer["ok"] is False
    assert answer["failed"] == ["schedules"], answer
    assert "schedules" in answer["message"] and "the engine is down" in answer["message"]
    assert "beeverforge project init myapp" in answer["message"], answer["message"]
    assert ProjectRegistry().get("myapp") is not None, "the project was not kept"
    assert _steps(answer)["board"]["state"] != "failed", "the failed step took the others down"


def test_a_board_step_that_fails_is_named_too(panel, tmp_path, monkeypatch):
    from beeverforge.adapters.board_setup.base import BoardSetupError
    from beeverforge.adapters.board_setup.local import LocalBoardSetup

    def refuse(self, **_kw):
        raise BoardSetupError("the disk is full")

    monkeypatch.setattr(LocalBoardSetup, "create", refuse)

    answer = _register(panel, om.a_repository(tmp_path))

    assert answer["failed"] == ["board"], answer
    assert ProjectRegistry().get("myapp") is not None
    assert (tmp_path / "myapp" / ".beeverforge" / "project.yaml").exists(), (
        "the steps after the failed one did not run"
    )


def test_a_checkout_the_panel_cannot_reach_says_what_is_missing(panel, tmp_path):
    away = tmp_path / "not-mounted-here"

    answer = _register(panel, away)

    manifest = _steps(answer)["manifest"]
    assert manifest["state"] == "skipped", manifest
    assert str(away) in answer["message"] and "beeverforge project init myapp" in answer["message"]
    assert not away.exists(), "the route made a directory for a checkout it cannot reach"
    assert _columns(tmp_path)[:1] == ["Backlog"], "the board does not need the checkout"


def test_a_project_that_has_a_board_a_manifest_and_schedules_is_left_as_it_is(
    panel, tmp_path, scheduled
):
    repo = om.a_repository(tmp_path)
    _register(panel, repo)
    manifest = repo / ".beeverforge" / "project.yaml"
    manifest.write_text(manifest.read_text() + "\n# edited by a person\n")
    held = (manifest.read_text(), _columns(tmp_path), ProjectRegistry().get("myapp"))

    answer = _register(panel, repo)

    assert (manifest.read_text(), _columns(tmp_path), ProjectRegistry().get("myapp")) == held
    assert answer["changed"] is False
    assert {k: v["state"] for k, v in _steps(answer).items() if k in ("board", "manifest")} == {
        "board": "already",
        "manifest": "already",
    }


def test_a_board_with_no_columns_answers_a_sentence_naming_project_init(panel, tmp_path):
    _register(panel, om.a_repository(tmp_path))
    with sqlite3.connect(tmp_path / "board.db") as db:
        db.execute("DELETE FROM columns WHERE project = 'myapp'")

    board = panel.get("/api/board/myapp").json()

    assert board["columns"] is None and board["cards"] is None, board
    assert "project init" in board["why"] and "myapp" in board["why"], board


def test_a_board_with_columns_carries_no_sentence(panel, tmp_path):
    _register(panel, om.a_repository(tmp_path))

    board = panel.get("/api/board/myapp").json()

    assert board["columns"][0] == "Backlog" and not board.get("why"), board


# ── the review of #815 ──────────────────────────────────────────────────────────────────────────

def test_the_add_route_performs_the_project_init_row_with_its_audit(panel, tmp_path, monkeypatch):
    """Through the row, not around it: `project_init` brings its own scope check and audit line,
    and the panel asks it not to make a checkout it cannot see."""
    from beeverforge import actions

    performed: list[tuple[str, dict]] = []
    real = actions.perform

    async def spy(name, **kw):
        performed.append((name, kw))
        return await real(name, **kw)

    monkeypatch.setattr(actions, "perform", spy)

    _register(panel, om.a_repository(tmp_path))

    [(_, init)] = [(n, kw) for n, kw in performed if n == "project_init"]
    assert init["project"] == "myapp" and init["reach_only"] == "true", init


def test_a_step_left_to_the_person_is_named_in_left(panel, tmp_path):
    answer = _register(panel, tmp_path / "not-mounted-here")

    assert answer["left"] == ["manifest"], answer
    assert answer["ok"] is True, "a skipped step is not a failure"


def test_a_disabled_projects_rounds_are_scheduled_all_the_same(panel, tmp_path, scheduled):
    """A disabled project's rounds follow `rounds`, not its pickup (2026-12-13): they were skipped
    until its enable, and a held card of a project whose pickup is off was never answered."""
    repo = om.a_repository(tmp_path)
    _register(panel, repo)
    assert panel.post("/api/projects/myapp/enabled", json={"enabled": False}).status_code == 200
    scheduled.clear()

    answer = _register(panel, repo)

    schedules = _steps(answer)["schedules"]
    assert schedules["state"] == "done", schedules
    assert scheduled == ["myapp"]
    assert "schedules" not in answer["left"], answer


def test_a_projects_rounds_that_are_off_are_said_and_not_left(panel, tmp_path, scheduled):
    """A project whose rounds are off on this deployment gets none, said as skipped and never
    reported as work `project init` would complete."""
    repo = om.a_repository(tmp_path)
    _register(panel, repo)
    ProjectRegistry().set_rounds("myapp", "off")
    scheduled.clear()

    answer = _register(panel, repo)

    schedules = _steps(answer)["schedules"]
    assert schedules["state"] == "skipped" and "rounds are off" in schedules["said"], schedules
    assert scheduled == []
    assert "schedules" not in answer["left"], answer
    assert "completes what is left" not in answer["message"], answer["message"]


def _panel_code() -> str:
    import pathlib

    return (pathlib.Path(__file__).parent.parent / "beeverforge/api/panel.html").read_text()


def test_the_form_shows_the_sentence_when_a_step_is_left():
    """The finding of #815's review: a skipped step left `ok` true and the toast read 'project
    registered', so a panel that cannot see the checkout pointed nobody to `project init`."""
    code = _panel_code()
    handler = code[code.index('const r=await mfetch("/api/projects"'):code.index('"project registered","ok")')]
    assert 'd.left' in handler and 'd.message' in handler.split("d.left", 1)[1], handler[-400:]


def test_the_board_page_renders_the_columnless_sentence():
    code = _panel_code()
    assert "(d && d.why)" in code and "esc(d.why)" in code
