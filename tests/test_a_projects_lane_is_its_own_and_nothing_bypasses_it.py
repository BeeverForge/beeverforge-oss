"""A project's lane is its own, and nothing starts a card beyond it (#1031; #473, ADR-0007).

THE DEFECT. The lane was one number for the whole deployment (`BEEVERFORGE_JOBS_PER_PROJECT`), unset
meant no lane (the floor alone), and a card started by name read neither the floor nor the lane. A
project could not say how many of its cards run together, the default let every card of a project
start at once, and one call to `start` ran a second card beside the first.

NOW:
  * the lane is `Project.lane`, else the environment, else ONE;
  * `0` and below are refused when the project loads, never read as "unlimited";
  * the poller, the manual scan and a start by name keep to it; the start by name waits and says
    which card it waits behind, and an admin may force it (`force=yes`), which is said in the answer
    and recorded (`BEEVERFORGE_LANE_FORCED`). The floor still holds a forced start;
  * with a lane above one, a card is not started beside the card it `depends_on`;
  * the floor read carries, per project, the lane, how many run, what waits behind what, and the
    parked card that holds the lane. The sentences are in a voice table, en and pt-BR.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.runtime import lanes
from beeverforge.runtime.lanes import lane_of
from beeverforge.runtime.temporal import activities as act
from tests.test_a_card_waits_for_the_cards_it_depends_on import _floor as _the_floors_free
from tests.test_a_card_waits_for_the_cards_it_depends_on import _scan as _scan_dsk
from tests.test_a_card_waits_for_the_cards_it_depends_on import _world as _a_board_with_dependencies
from tests.test_the_action_layer import _AsyncReturns, _FakeTemporalClient

LANE = "BEEVERFORGE_JOBS_PER_PROJECT"
FLOOR = "BEEVERFORGE_MAX_CONCURRENT_JOBS"


@pytest.fixture(autouse=True)
def _a_state_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv(LANE, raising=False)


def _project(name: str = "tar", **more) -> Project:
    return Project(name=name, repo_path="/tmp/" + name,
                   tracker=ProviderRef(kind="github", repo=f"o/{name}"), **more)


# ── which lane ──────────────────────────────────────────────────────────────────────────────────

def test_a_project_that_says_nothing_runs_one_card_at_a_time():
    assert lane_of(_project()) == 1


def test_the_deployments_lane_is_the_default_of_a_project_that_says_nothing(monkeypatch):
    monkeypatch.setenv(LANE, "3")

    assert lane_of(_project()) == 3


def test_a_projects_own_lane_beats_the_environment(monkeypatch):
    monkeypatch.setenv(LANE, "3")

    assert lane_of(_project(lane=2)) == 2
    assert lane_of(_project(lane=1)) == 1


@pytest.mark.parametrize("value", [0, -1, "0", "-4"])
def test_a_lane_of_zero_or_below_is_refused_when_the_project_loads(value):
    with pytest.raises(ValueError) as refused:
        _project(lane=value)

    assert "lane must be 1 or more" in str(refused.value)
    assert "not 'unlimited'" in str(refused.value)


@pytest.mark.parametrize("value", [True, 1.5, "many", [2]])
def test_a_lane_that_is_not_a_whole_number_is_refused_when_the_project_loads(value):
    with pytest.raises(ValueError, match="lane must be a whole number"):
        _project(lane=value)


def test_a_lane_a_registry_writes_as_text_is_read_as_a_number():
    assert _project(lane="2").lane == 2 and _project(lane="").lane is None


def test_a_wide_lane_is_a_large_number_the_floor_bounds(monkeypatch):
    """Unlimited is not `0`: it is a number the floor, which cuts after the lane, then bounds."""
    assert lane_of(_project(lane=99)) == 99


# ── the cut: floor 3, two projects at lane 1 and one at lane 2 ──────────────────────────────────

NAMES = {"tar": 1, "web": 1, "api": 2}


@pytest.fixture
def factory(monkeypatch):
    """A floor of three; `tar` and `web` at lane 1, `api` at lane 2; the engine lists `running`."""
    projects = [SimpleNamespace(name=n, lane=v, language="en") for n, v in NAMES.items()]

    def _set(running: list[str]):
        class _Engine:
            async def list_workflows(self, query: str):
                for wf in running:
                    yield SimpleNamespace(id=wf)

        monkeypatch.setattr(act, "engine_client", lambda: _Engine())
        monkeypatch.setattr(act, "ProjectRegistry", lambda: SimpleNamespace(
            list=lambda: projects, get=lambda n: next(p for p in projects if p.name == n)))
        monkeypatch.setenv(FLOOR, "3")
    return _set


def _cut(project: str, admitted: list[str]) -> list[str]:
    return asyncio.run(act._within_the_projects_lane(project, admitted))


def test_each_project_keeps_to_its_own_lane_on_a_floor_of_three(factory):
    factory(["beeverforge-tar-1", "beeverforge-api-7"])

    assert _cut("tar", ["2", "3"]) == []            # lane 1, one running
    assert _cut("web", ["4", "5"]) == ["4"]         # lane 1, none running
    assert _cut("api", ["8", "9"]) == ["8"]         # lane 2, one running: room for one


def test_a_lane_of_two_starts_two_on_an_idle_project(factory):
    factory([])

    assert _cut("api", ["1", "2", "3"]) == ["1", "2"]


def test_what_waits_is_left_for_the_board_with_the_card_it_waits_behind(factory):
    factory(["beeverforge-tar-56"])

    assert _cut("tar", ["58"]) == []

    assert lanes.recorded("tar") == {"58": ["56"]}


def test_a_waiting_card_that_starts_is_not_left_waiting_for_the_board(factory):
    factory(["beeverforge-tar-56"])
    _cut("tar", ["58"])
    factory([])

    assert _cut("tar", []) == []
    assert lanes.recorded("tar") == {}


# ── a start by name waits its turn ──────────────────────────────────────────────────────────────

class _Engine(_FakeTemporalClient):
    pass


@pytest.fixture
def start(monkeypatch):
    """`start --durable` on a project `tar`, its engine listing `running`, a floor of `floor`."""
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import start_scope

    monkeypatch.setattr(start_scope, "refusal", lambda project, ref: "")

    def _set(running: list[str], *, lane: int | None = None, floor: int = 3, language: str = "en"):
        project = _project(lane=lane, language=language)
        monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
        monkeypatch.setattr(ProjectRegistry, "list", lambda self: [project])
        monkeypatch.setattr("beeverforge.factory.resolve_box_image",
                            lambda *_a, **_kw: "beeverforge-python")
        monkeypatch.setenv(FLOOR, str(floor))
        monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
        client = _Engine(running=running)
        monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                            lambda: _AsyncReturns(client))
        return client
    return _set


async def _start(issue: str, *, by=actions.SYSTEM, **more):
    return await actions.perform("start", by=by, project="tar", issue=issue, durable=True,
                                 sandbox="container", **more)


async def test_a_start_by_name_with_the_lane_free_starts(start):
    client = start([])

    out = await _start("58")

    assert out.ok and [wf for wf, _ in client.launched] == ["beeverforge-tar-58"]
    assert out.data["forced"] is False


async def test_a_start_by_name_waits_behind_the_card_that_holds_the_lane(start):
    client = start(["beeverforge-tar-56"])

    out = await _start("58")

    assert out.code == actions.CONFLICT
    assert out.message.startswith("tar runs one card at a time; #58 is waiting behind #56."), \
        out.message
    assert "force=yes" in out.message
    assert out.data["waiting_behind"] == ["56"]
    assert client.launched == []


async def test_a_start_by_name_says_it_in_the_projects_language(start):
    start(["beeverforge-tar-56"], language="pt-BR")

    out = await _start("58")

    assert "tar roda um cartão por vez; #58 está esperando atrás de #56." in out.message


async def test_another_projects_job_does_not_hold_this_projects_lane(start):
    client = start(["beeverforge-web-56"])

    out = await _start("58")

    assert out.ok and len(client.launched) == 1


async def test_a_lane_of_two_lets_a_second_card_start_by_name(start):
    client = start(["beeverforge-tar-56"], lane=2)

    out = await _start("58")

    assert out.ok and len(client.launched) == 1


async def test_a_card_whose_job_runs_is_the_engines_to_refuse_not_the_lanes(start):
    client = start(["beeverforge-tar-56"])
    client._fail_started = {"56"}  # the engine's own refusal of a second job under one id

    out = await _start("56")

    assert out.code == actions.CONFLICT and "already running" in out.message


# ── an admin may force it, and it is recorded ───────────────────────────────────────────────────

ADMIN = actions.Actor(id="cli", via="cli", admin=True)


async def test_an_admin_forces_a_start_beyond_the_lane_and_it_is_recorded(start, caplog):
    client = start(["beeverforge-tar-56"])

    with caplog.at_level("WARNING", logger="beeverforge.actions"):
        out = await _start("58", by=ADMIN, force="yes")

    assert out.ok and [wf for wf, _ in client.launched] == ["beeverforge-tar-58"]
    assert out.data["forced"] is True
    assert "#58 was started beyond tar's lane of 1 because" in out.message
    assert "BEEVERFORGE_LANE_FORCED tar #58" in caplog.text


async def test_a_forced_start_that_needed_no_force_says_nothing_of_it(start, caplog):
    start([])

    with caplog.at_level("WARNING", logger="beeverforge.actions"):
        out = await _start("58", by=ADMIN, force="yes")

    assert out.ok and out.data["forced"] is False
    assert "BEEVERFORGE_LANE_FORCED" not in caplog.text


async def test_someone_who_is_no_admin_of_the_product_cannot_force(start, monkeypatch):
    client = start(["beeverforge-tar-56"])
    nobody = actions.Actor(id="U9", via="slack", admin=True, roles=frozenset({"admin"}))
    monkeypatch.setattr("beeverforge.product.module.may_act", lambda *a, **k: False)

    out = await _start("58", by=nobody, force="yes")

    assert out.code == actions.DENIED and client.launched == []


async def test_the_floor_still_holds_a_forced_start(start, caplog):
    client = start(["beeverforge-tar-56", "beeverforge-web-1", "beeverforge-api-2"], floor=3)

    out = await _start("58", by=ADMIN, force="yes")

    assert out.code == actions.CONFLICT and "floor is full" in out.message
    assert client.launched == []
    assert "BEEVERFORGE_LANE_FORCED" not in caplog.text


async def test_the_floor_holds_a_start_by_name_that_the_lane_would_allow(start):
    client = start(["beeverforge-web-1"], floor=1)

    out = await _start("58")

    assert out.code == actions.CONFLICT and "floor is full" in out.message
    assert client.launched == []


# ── the command line keeps to the lane and to the floor (review of #1053, F10) ──────────────────

@pytest.mark.parametrize("ids,lane,slots,held", [
    ([], 1, 3, ""),
    (["beeverforge-acme-56"], 1, 3, "lane"),
    (["beeverforge-acme-56"], 2, 3, ""),
    (["beeverforge-web-1"], 1, 1, "floor"),
    (["beeverforge-acme-56", "beeverforge-web-1"], 1, 2, "floor"),
    (["beeverforge-acme-58"], 1, 1, ""),
    (["beeverforge-web-1"], 1, 0, ""),
])
def test_what_holds_a_start_by_name_is_one_answer_for_every_door(ids, lane, slots, held):
    got, _mine = lanes.holds_a_start(ids, "acme", "58", ["acme", "web"], lane=lane, slots=slots)
    assert got == {"": "", "lane": lanes.LANE_FULL, "floor": lanes.FLOOR_FULL}[held]


class _Handle:
    result_run_id = "run-1"

    async def result(self):
        return SimpleNamespace(model_dump_json=lambda indent=2: "{}")


class _CommandLineEngine(_FakeTemporalClient):
    async def start_workflow(self, workflow_type, params, *, id, task_queue):  # noqa: A002
        await super().start_workflow(workflow_type, params, id=id, task_queue=task_queue)
        return _Handle()


@pytest.fixture
def command_line(monkeypatch):
    """`python -m beeverforge.runtime.temporal.starter acme <argv>`, its engine listing `running`,
    a floor of `floor`."""
    from beeverforge.runtime.temporal import starter

    def _set(running: list[str], *, argv: list[str], lane: int | None = None, floor: int = 3):
        project = _project(name="acme", lane=lane)
        registry = SimpleNamespace(get=lambda name: project, list=lambda: [project])
        monkeypatch.setattr(starter, "ProjectRegistry", lambda: registry)
        monkeypatch.setattr(starter, "resolve_box_image", lambda *_a, **_kw: "beeverforge-python")
        monkeypatch.setattr(starter, "shared_board", lambda project: False)
        monkeypatch.setattr(starter, "load_dotenv", lambda *_a, **_kw: None)
        monkeypatch.setenv(FLOOR, str(floor))
        client = _CommandLineEngine(running=running)
        monkeypatch.setattr(starter, "connect_at_birth", lambda: _AsyncReturns(client))
        monkeypatch.setattr("sys.argv", ["starter", "acme", *argv])
        return client
    return _set


def _run_the_command_line():
    from beeverforge.runtime.temporal import starter

    asyncio.run(starter.main())


def test_the_command_line_keeps_to_the_floor(command_line):
    client = command_line(["beeverforge-web-1"], argv=["58"], floor=1)

    with pytest.raises(SystemExit) as stopped:
        _run_the_command_line()

    assert "floor is full" in str(stopped.value), stopped.value
    assert client.launched == []


def test_force_on_the_command_line_never_lifts_the_floor(command_line, caplog):
    client = command_line(["beeverforge-acme-56", "beeverforge-web-1"], argv=["58", "--force"],
                          floor=2)

    with caplog.at_level("WARNING"), pytest.raises(SystemExit) as stopped:
        _run_the_command_line()

    assert "floor is full" in str(stopped.value), stopped.value
    assert client.launched == [] and "BEEVERFORGE_LANE_FORCED" not in caplog.text


def test_the_command_line_waits_behind_the_card_that_holds_the_lane(command_line):
    client = command_line(["beeverforge-acme-56"], argv=["58"])

    with pytest.raises(SystemExit) as stopped:
        _run_the_command_line()

    assert "#58 is waiting behind #56" in str(stopped.value) and "--force" in str(stopped.value)
    assert client.launched == []


def test_force_on_the_command_line_starts_beyond_the_lane_and_is_recorded(command_line, caplog):
    client = command_line(["beeverforge-acme-56"], argv=["58", "--force"])

    with caplog.at_level("WARNING"):
        _run_the_command_line()

    assert [wf for wf, _ in client.launched] == ["beeverforge-acme-58"]
    assert "BEEVERFORGE_LANE_FORCED" in caplog.text


def test_the_command_line_starts_what_the_lane_and_the_floor_let_through(command_line):
    client = command_line(["beeverforge-web-1"], argv=["58"], floor=2)

    _run_the_command_line()

    assert [wf for wf, _ in client.launched] == ["beeverforge-acme-58"]


# ── the detached start keeps to the lane too (review of #1053, F1) ───────────────────────────────

@pytest.fixture
def spawned(monkeypatch, tmp_path):
    """The detached `beeverforge run`, spied: what `start` without `durable` would have spawned."""
    import subprocess

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    argvs: list = []
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **_kw: argvs.append(argv))
    return argvs


async def _start_detached(issue: str, *, by=actions.SYSTEM, **more):
    return await actions.perform("start", by=by, project="tar", issue=issue, durable=False,
                                 sandbox="container", **more)


async def test_a_detached_start_waits_behind_the_card_that_holds_the_lane(start, spawned):
    start(["beeverforge-tar-56"])

    out = await _start_detached("58")

    assert out.code == actions.CONFLICT and "waiting behind #56" in out.message
    assert spawned == [], "nothing was spawned beyond the lane"


async def test_a_detached_start_with_the_lane_free_starts(start, spawned):
    start([])

    out = await _start_detached("58")

    assert out.ok and len(spawned) == 1


async def test_an_admin_forces_a_detached_start_beyond_the_lane(start, spawned, caplog):
    start(["beeverforge-tar-56"])

    with caplog.at_level("WARNING", logger="beeverforge.actions"):
        out = await _start_detached("58", by=ADMIN, force="yes")

    assert out.ok and len(spawned) == 1 and "BEEVERFORGE_LANE_FORCED" in caplog.text


async def test_a_detached_start_the_floor_would_refuse_is_refused(start, spawned):
    start(["beeverforge-web-1"], floor=1)

    out = await _start_detached("58")

    assert out.code == actions.CONFLICT and "floor is full" in out.message and spawned == []


async def test_a_detached_start_with_no_engine_to_ask_says_the_lane_was_not_checked(
        start, spawned, monkeypatch, caplog):
    """A local install may run with no engine: the start goes on, but it says what was not
    checked, in the answer and in the log, never in silence."""
    start([])

    async def _down():
        raise ConnectionError("no engine")

    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", _down)

    with caplog.at_level("WARNING", logger="beeverforge.actions"):
        out = await _start_detached("58")

    assert out.ok and len(spawned) == 1
    assert "not checked" in out.message and "BEEVERFORGE_LANE_UNCHECKED" in caplog.text


def test_a_project_the_registry_lost_between_two_reads_keeps_to_the_default_lane(
        factory, monkeypatch, caplog):
    """The activity must not retry for ever on a project that is gone (review F5): it keeps the
    default lane and says so."""
    factory([])

    def _gone(name):
        raise KeyError(f"project not registered: {name!r}")

    monkeypatch.setattr(act, "ProjectRegistry", lambda: SimpleNamespace(
        list=lambda: [SimpleNamespace(name="tar", lane=1, language="en")], get=_gone))

    with caplog.at_level("WARNING"):
        assert _cut("gone", ["7", "8"]) == ["7"]

    assert "BEEVERFORGE_LANE_PROJECT_UNKNOWN" in caplog.text


def test_the_hint_for_a_refused_card_does_not_say_where_it_is(monkeypatch):
    """The refused card may not be in TO-DO: the hint says to put it there (review F3)."""
    assert "put it in to-do" in lanes.said_how_to_go_on(language="en").lower()
    assert "coloque" in lanes.said_how_to_go_on(language="pt-BR").lower()


# ── with a lane above one, cards that depend on each other do not run together ──────────────────

def test_at_lane_two_a_card_does_not_start_beside_the_card_it_depends_on(monkeypatch, tmp_path):
    _a_board_with_dependencies(monkeypatch, tmp_path, cards=[("1", []), ("2", ["1"]), ("3", [])],
                               lane=2)
    _the_floors_free(monkeypatch, 3)

    assert _scan_dsk() == ["1", "3"]     # #2 waits on #1; #3 is free to run beside it


def test_at_lane_two_a_card_waits_while_the_card_it_depends_on_runs(monkeypatch, tmp_path):
    _a_board_with_dependencies(monkeypatch, tmp_path, cards=[("2", ["1"]), ("3", [])],
                               running=["1"], lane=2)
    _the_floors_free(monkeypatch, 3)

    assert _scan_dsk() == ["3"]


def test_at_lane_two_a_card_whose_prerequisite_is_delivered_starts_beside_another(monkeypatch,
                                                                                 tmp_path):
    _a_board_with_dependencies(monkeypatch, tmp_path,
                               cards=[("2", ["1"]), ("3", []), ("1", [])], closed=("1",), lane=2)
    _the_floors_free(monkeypatch, 3)

    assert _scan_dsk() == ["2", "3"]


# ── the board says it ───────────────────────────────────────────────────────────────────────────

def _job(issue: str, *, project: str = "tar", parked: bool = False, status: str = "running"):
    return {"project": project, "issue": issue, "status": status, "attention": parked,
            "wedged": False}


def test_the_board_carries_the_lane_the_running_count_and_the_card_a_waiting_card_waits_behind():
    row = lanes.reading("tar", 1, [_job("56")], {"58": ["56"]})

    assert row["lane"] == 1 and row["running"] == 1 and row["cards"] == ["56"]
    assert row["waiting"] == [{
        "card": "58", "behind": ["56"],
        "said": "tar runs one card at a time; #58 is waiting behind #56."}]
    assert row["parked"] == []


def test_the_board_says_in_portuguese_what_it_says_in_english():
    row = lanes.reading("tar", 2, [_job("56"), _job("57")], {"58": ["56", "57"]}, language="pt-BR")

    assert row["waiting"][0]["said"] == "tar roda 2 cartões por vez; #58 está esperando atrás de " \
                                        "#56, #57."


def test_a_parked_card_that_holds_the_lane_says_so():
    row = lanes.reading("tar", 1, [_job("56", parked=True)], {"58": ["56"]})

    assert row["parked"] == [{"card": "56",
                              "said": "#56 is parked and holds tar's lane until somebody "
                                      "answers it."}]
    assert row["running"] == 1


def test_another_projects_jobs_and_closed_jobs_are_not_counted():
    row = lanes.reading("tar", 1, [_job("1", project="web"), _job("2", status="completed")], {})

    assert row["running"] == 0 and row["waiting"] == [] and row["cards"] == []


def test_a_card_that_has_since_started_is_no_longer_waiting():
    row = lanes.reading("tar", 2, [_job("56"), _job("58")], {"58": ["56"]})

    assert row["waiting"] == []


def test_the_floors_per_project_read_carries_the_lane():
    """The existing read the board uses (`/api/floor`): `per_project[name]["lane"]`."""
    from beeverforge.floor import ladder

    inputs = ladder.FloorInputs(
        jobs=[_job("56")], connected=True, slots=3,
        projects=[{"name": "tar", "enabled": True, "box": {"state": "ok"}, "lane": 1,
                   "lane_waits": {"58": ["56"]}, "language": "en"}])

    per, _census = ladder._walk(inputs)

    assert per["tar"]["lane"]["lane"] == 1 and per["tar"]["lane"]["running"] == 1
    assert per["tar"]["lane"]["waiting"][0]["behind"] == ["56"]


def test_a_floor_whose_jobs_were_not_read_claims_no_running_count():
    from beeverforge.floor import ladder

    inputs = ladder.FloorInputs(jobs=None, projects=[{"name": "tar", "enabled": True,
                                                      "box": {"state": "ok"}, "lane": 1}])

    per, _census = ladder._walk(inputs)

    assert "lane" not in per["tar"]


def test_the_floors_project_read_carries_each_projects_lane_and_what_waits(monkeypatch):
    """The slow read of the floor (`reading._projects`) is what hands the ladder the lane."""
    from beeverforge.floor import reading
    from beeverforge.registry import ProjectRegistry

    wide, plain = _project("tar", lane=2), _project("web")
    monkeypatch.setattr(ProjectRegistry, "list", lambda self: [wide, plain])
    monkeypatch.setattr("beeverforge.box_prove.health", lambda p: {"state": "ok"})
    lanes.record("tar", {"58": ["56"]})

    rows = {r["name"]: r for r in reading._projects()}

    assert rows["tar"]["lane"] == 2 and rows["tar"]["lane_waits"] == {"58": ["56"]}
    assert rows["web"]["lane"] == 1 and rows["web"]["lane_waits"] == {}


# ── the button holds a card for what it depends on, as the poller does ─────────────────────────

@pytest.fixture
def button(monkeypatch):
    """"Scan TO-DO now" on `demo`: `todo` is its column, `waits` what each card depends on,
    `running` the engine's running job ids, `lane` the project's own."""
    from beeverforge.registry import ProjectRegistry
    from tests.test_the_action_layer import _CardsThatWaitOn, _FakeBoard, _scan_project

    def _set(todo: list[str], *, waits: dict[str, list[str]] | None = None,
             running: list[str] = (), lane: int = 2):
        project = _scan_project()
        project.lane = lane
        monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
        monkeypatch.setattr(ProjectRegistry, "list", lambda self: [project])
        monkeypatch.setattr("beeverforge.credentials.tracker_token", lambda: "tok")
        monkeypatch.setattr("beeverforge.factory.resolve_box_image",
                            lambda *_a, **_kw: "beeverforge-python")
        monkeypatch.setattr("beeverforge.runtime.temporal.max_concurrent_jobs", lambda: 5)
        monkeypatch.setattr("beeverforge.adapters.board.build_board",
                            lambda *_a, **_kw: _FakeBoard(todo))
        monkeypatch.setattr(act, "_tracker_for", lambda p: _CardsThatWaitOn(waits))
        client = _FakeTemporalClient(running=list(running))
        monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                            lambda: _AsyncReturns(client))
        return client
    return _set


async def _press() -> actions.Outcome:
    return await actions.perform("scan", by=actions.SYSTEM, project="demo")


async def test_at_lane_two_the_button_never_starts_a_card_beside_the_card_it_depends_on(button):
    client = button(["1", "2", "3"], waits={"2": ["1"]})

    out = await _press()

    assert out.data["started"] == ["1", "3"] and out.data["skipped"] == ["2"]
    assert [wf for wf, _ in client.launched] == ["beeverforge-demo-1", "beeverforge-demo-3"]


async def test_the_button_holds_a_card_while_its_prerequisite_runs(button):
    client = button(["2", "3"], waits={"2": ["1"]}, running=["beeverforge-demo-1"])

    out = await _press()

    assert out.data["started"] == ["3"] and out.data["skipped"] == ["2"]
    assert [wf for wf, _ in client.launched] == ["beeverforge-demo-3"]


async def test_the_button_holds_a_card_whose_prerequisite_comes_later_in_the_column(button):
    """On a lane of one the board's first card is a dependent one: it does not take the lane."""
    button(["1", "2"], waits={"1": ["2"]}, lane=1)

    out = await _press()

    assert out.data["started"] == ["2"] and out.data["skipped"] == ["1"]


async def test_the_button_starts_cards_that_wait_on_nothing_together(button):
    button(["1", "2", "3"])

    out = await _press()

    assert out.data["started"] == ["1", "2"] and out.data["skipped"] == ["3"]
