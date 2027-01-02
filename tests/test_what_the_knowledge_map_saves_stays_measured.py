"""What the knowledge map saves stays measured: a project may keep one ticket in every so many
without the map, and the cost read compares the two sides, net of what the map itself cost.

Each figure of the read is worked out by hand beside the rows it is expected of.
"""

import asyncio
import sys

import pytest
from pydantic import ValidationError

from beeverforge.adapters.agent.registry import HARNESSES
from beeverforge.api.metrics_view import cost_dashboard, dashboard
from beeverforge.contracts.project import Project
from beeverforge.knowledge.experiment import (
    ARM_ENV,
    CONTROLS,
    ENOUGH,
    INJECTED,
    OFF,
    TREATMENT,
    arm_for,
    control_one_in,
    env_for,
    standing_arm,
)
from beeverforge.observability.metrics import MetricRecord

sys.path.insert(0, "tests")
import one_machine as om  # noqa: E402


def _project(name="acme", **settings) -> Project:
    return Project(name=name, repo_path="/nowhere", **settings)


#: a number whose ticket runs without the map in `acme`, and one whose ticket runs with it, where
#: one in two does
def _a_ticket(given: bool, project: Project) -> str:
    return next(str(n) for n in range(1, 99) if standing_arm(project, str(n)) is given)


# ── which ticket runs without the map ───────────────────────────────────────────────────────────

def test_about_one_ticket_in_so_many_is_left_without_the_map():
    project = _project(knowledge_control_one_in=10)

    without = [n for n in range(1, 2001) if standing_arm(project, str(n)) is False]

    assert 150 <= len(without) <= 250          # 200 expected of 2000
    # spread over the board, not a block of it
    assert all(any(at <= n < at + 200 for n in without) for at in range(1, 2001, 200))


def test_a_ticket_keeps_its_side_however_often_and_however_it_is_asked():
    project = _project(knowledge_control_one_in=2)
    out = _a_ticket(False, project)

    assert {standing_arm(project, ref) for ref in (out, f"#{out}", f" {out} ")} == {False}


def test_by_default_no_ticket_is_chosen_and_the_project_says_it_measures_nothing():
    project = _project()

    assert standing_arm(project, "1") is None
    assert env_for(project, "1") == {}
    assert control_one_in(project) == 0


@pytest.mark.parametrize("one_in", [1, -1])
def test_a_setting_that_leaves_nothing_to_compare_is_refused(one_in):
    with pytest.raises(ValidationError, match="knowledge_control_one_in"):
        _project(knowledge_control_one_in=one_in)


@pytest.mark.parametrize("said, kept", [("20", 20), ("0", 0), ("1", None), ("-3", None),
                                        ("often", None)])
def test_the_operators_door_writes_a_number_it_can_measure_with_and_no_other(said, kept, tmp_path,
                                                                             monkeypatch):
    from beeverforge import actions
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    ProjectRegistry().add(_project(knowledge_control_one_in=7))

    out = asyncio.run(actions.perform(
        "project_set_knowledge_control", project="acme", one_in=said,
        by=actions.Actor(id="operator", via="cli", admin=True)))

    held = ProjectRegistry().get("acme").knowledge_control_one_in
    assert (out.code == actions.INVALID, held) == ((True, 7) if kept is None else (False, kept))


@pytest.mark.parametrize("window, measured", [(True, 2), (False, 0)])
def test_switching_the_control_off_says_what_an_open_window_still_leaves_out(window, measured,
                                                                             tmp_path,
                                                                             monkeypatch):
    from beeverforge import actions
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    ProjectRegistry().add(_project(knowledge_control_one_in=7, knowledge_experiment=window))

    out = asyncio.run(actions.perform(
        "project_set_knowledge_control", project="acme", one_in="0",
        by=actions.Actor(id="operator", via="cli", admin=True)))

    assert out.ok and control_one_in(ProjectRegistry().get("acme")) == measured
    assert ("knowledge_experiment" in out.message) is window


def test_a_project_with_an_open_window_keeps_the_sides_its_history_balances(monkeypatch):
    from beeverforge.knowledge import experiment

    monkeypatch.setattr(experiment, "recent_arms", lambda *a, **k: [INJECTED, INJECTED, OFF])
    project = _project(knowledge_experiment=True)

    assert arm_for(project) is False           # the side with fewer
    assert env_for(project, "1") == {}         # and nothing else tells the box another
    assert control_one_in(project) == 2


# ── a job, on one machine and on a machine of its own ───────────────────────────────────────────

@pytest.fixture
def side(tmp_path, monkeypatch):
    """`side(name, one_in, window)`: the arm the cost read gives the one card of a deployment that
    runs its jobs itself, and whether its agent was handed the map."""
    from beeverforge import own_work
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(own_work.VARIABLE, "1")
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.delenv(ARM_ENV, raising=False)
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **k: None)
    repo = om.a_repository(tmp_path)
    (repo / "app").mkdir()                  # code, for there to be a map of it
    (repo / "app" / "greeting.py").write_text('"""Says hello."""\n\n\ndef hello():\n    return 1\n')
    om.git(repo, "add", "-A")
    om.git(repo, "commit", "-qm", "the app")
    om.a_deployment(tmp_path, monkeypatch=monkeypatch)
    given: list[bool] = []

    class _Told(om.Scripted):
        def execute(self, **kw):
            given.append(bool(getattr(kw["context"], "knowledge_map", "")))
            return super().execute(**kw)

    def run(name: str, one_in: int | None = None, window: bool = False) -> tuple[str, list[bool]]:
        monkeypatch.setitem(HARNESSES, "scripted", lambda **_: _Told())
        assert om.cli("project", "init", name, str(repo))[0] == 0
        om.plug_the_project_in(repo, merge_policy="auto")
        if one_in is not None:
            assert om.cli("project", "set-knowledge-control", name, str(one_in))[0] == 0
        if window:
            held = ProjectRegistry().get(name)
            ProjectRegistry().remove(name)
            ProjectRegistry().add(held.model_copy(update={"knowledge_experiment": True}))
        om.cli("act", "card_create", "-p", name, "-P", "title=Add the feature",
               "-P", f"body={om.CARD_BODY}")
        om.cli("act", "card_move", "-p", name, "-i", "1", "-P", "column=TO-DO")
        code, out = om.cli("poll", name)
        assert code == 0, out
        (task,) = cost_dashboard(project=name)["tasks"]
        return task["knowledge"], given

    return run


@pytest.mark.parametrize("chosen_by", [{"one_in": 2}, {"window": True}])
def test_a_deployment_that_runs_its_own_jobs_leaves_a_chosen_ticket_without_the_map(chosen_by,
                                                                                    side):
    # the first card of the board is #1: a project's name in which that ticket is the one left out
    name = next(f"app{n}" for n in range(99)
                if standing_arm(_project(f"app{n}", knowledge_control_one_in=2), "1") is False)

    assert side(name, **chosen_by) == (OFF, [False])


def test_the_same_ticket_has_the_map_where_nothing_is_measured(side):
    name = next(f"app{n}" for n in range(99)
                if standing_arm(_project(f"app{n}", knowledge_control_one_in=2), "1") is False)

    assert side(name) == (INJECTED, [True])


@pytest.mark.parametrize("given, told", [(False, OFF), (True, INJECTED)])
def test_a_job_on_a_machine_of_its_own_is_told_its_side_at_every_launch(given, told, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.runtime.temporal import activities

    handed: list[dict] = []

    class _Runner:
        def launch(self, box, *, extra_env=None, **_):
            handed.append(extra_env)
            return SimpleNamespace(state="done")

    monkeypatch.setattr(activities, "remote_box", lambda kind: _Runner())
    monkeypatch.setattr(activities, "box_launch_credentials", lambda *a: ({}, {}))
    project = _project(knowledge_control_one_in=2)
    box = SimpleNamespace(issue=_a_ticket(given, project))

    activities._remote_launch(project, "a-box", lambda references: box, extra_env={"OTHER": "1"})

    assert handed == [{ARM_ENV: told, "OTHER": "1"}]


# ── the read ────────────────────────────────────────────────────────────────────────────────────

CONTROL = CONTROLS[0]


def _ticket(n: int, arm: str, tokens: int, usd: float, day="2030-01-05") -> list[dict]:
    key = {"project": "acme", "ticket": str(n), "ts": f"{day}T10:00:00"}
    return [MetricRecord(**key, kind="job", knowledge=arm).model_dump(exclude_none=True),
            MetricRecord(**key, role="executor", model="opus", harness="claude_code",
                         cost_usd=usd, input_tokens=tokens // 2, output_tokens=0,
                         cache_read_tokens=tokens - tokens // 2, cache_creation_tokens=0,
                         ).model_dump(exclude_none=True)]


def _map_pass(day: str, tokens: int | None, usd: float | None) -> dict:
    said = {} if tokens is None else {"cache_read_tokens": tokens, "cache_creation_tokens": 0}
    return MetricRecord(project="acme", ticket="backfill:web", ts=f"{day}T09:00:00",
                        role="backfill", harness="claude_code", cost_usd=usd, input_tokens=0,
                        output_tokens=0, **said).model_dump(exclude_none=True)


def _compared(treated=ENOUGH, control=ENOUGH) -> list[dict]:
    """Tickets with the map at 600 tokens and 2 dollars, and without it at 1,000 and 3."""
    rows = [row for n in range(treated) for row in _ticket(n, TREATMENT, 600, 2.0)]
    return rows + [row for n in range(control)
                   for row in _ticket(100 + n, CONTROL, 1000, 3.0, day="2030-01-09")]


def test_the_read_gives_the_saving_the_maps_own_cost_and_the_net():
    ab = dashboard([*_compared(treated=10), _map_pass("2030-01-05", 1500, 4.0),
                    _map_pass("2030-01-09", 500, 1.0),
                    _map_pass("2030-01-04", 9999, 99.0),      # before the first compared ticket
                    _map_pass("2030-01-10", 9999, 99.0)],     # and after the last
                   project="acme")["knowledge_ab"]

    # 10 tickets had the map, each 400 tokens and 1 dollar under the other side's median
    assert ab["saving"] == {
        "from": "2030-01-05", "to": "2030-01-09", "map_passes": 2,
        "tokens": {"spared": 4000, "map_cost": 2000, "net": 2000},
        "usd": {"spared": 10.0, "map_cost": 5.0, "net": 5.0}}
    assert ab["delta"]["tasks"] == {"control": ENOUGH, "treatment": 10}
    assert ab["delta"]["too_few"] is False
    assert ab["delta"]["measures"]["all_tokens"]["pct"] == -40.0


@pytest.mark.parametrize("treated, control", [(ENOUGH, ENOUGH - 1), (ENOUGH - 1, ENOUGH)])
def test_under_enough_tickets_on_either_side_no_percentage_is_given(treated, control):
    ab = dashboard(_compared(treated, control), project="acme")["knowledge_ab"]

    assert ab["delta"]["too_few"] is True and ab["delta"]["measures"] == {}
    assert ab["delta"]["tasks"] == {"control": control, "treatment": treated}
    assert ab["saving"] is None
    assert ab["arms"][CONTROL]["tasks"] == control      # the counts are there all the same


def test_a_map_pass_that_did_not_say_its_tokens_leaves_the_net_unknown():
    saving = dashboard([*_compared(), _map_pass("2030-01-06", None, None)],
                       project="acme")["knowledge_ab"]["saving"]

    assert saving["tokens"] == {"spared": 400 * ENOUGH, "map_cost": None, "net": None}
    assert saving["usd"] == {"spared": 1.0 * ENOUGH, "map_cost": None, "net": None}


def test_one_map_pass_without_a_price_leaves_the_dollars_unknown_and_not_short():
    saving = dashboard([*_compared(), _map_pass("2030-01-06", 1500, 4.0),
                        _map_pass("2030-01-07", 500, None)], project="acme")["knowledge_ab"]["saving"]

    assert saving["usd"] == {"spared": 1.0 * ENOUGH, "map_cost": None, "net": None}
    assert saving["tokens"]["map_cost"] == 2000


def test_a_map_that_cost_no_pass_in_those_days_is_all_saving():
    saving = dashboard(_compared(), project="acme")["knowledge_ab"]["saving"]

    assert saving["map_passes"] == 0
    assert saving["tokens"]["net"] == saving["tokens"]["spared"] == 400 * ENOUGH


@pytest.mark.parametrize("one_in, measuring", [(0, False), (20, True), (None, None)])
def test_the_read_says_whether_the_saving_is_being_measured(one_in, measuring, tmp_path,
                                                            monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))

    ab = cost_dashboard(project="acme", control_of=lambda name: one_in)["knowledge_ab"]

    assert (ab["control_one_in"], ab["measuring"]) == (one_in, measuring)


@pytest.mark.parametrize("settings, asked, said", [
    ({"knowledge_control_one_in": 20}, "acme", (20, True)),
    ({"knowledge_experiment": True}, "acme", (2, True)),
    ({}, "acme", (0, False)),
    ({}, "gone", (None, None))])
def test_the_api_reads_it_off_the_projects_own_entry(settings, asked, said, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from beeverforge.api import app as api
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    ProjectRegistry().add(_project(**settings))

    got = TestClient(api.app).get("/api/v1/metrics", params={"project": asked})

    assert got.status_code == 200, got.text
    ab = got.json()["knowledge_ab"]
    assert (ab["control_one_in"], ab["measuring"]) == said
