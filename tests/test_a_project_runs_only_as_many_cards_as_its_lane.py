"""A project runs only as many cards at once as its lane allows (`BEEVERFORGE_JOBS_PER_PROJECT`,
#473; the lane is now the project's own, and ONE unless it says otherwise: see
`test_a_projects_lane_is_its_own_and_nothing_bypasses_it.py`).

THE DEFECT. The floor (`BEEVERFORGE_MAX_CONCURRENT_JOBS`) is shared by every project, and the
poller takes TO-DO cards in board order until the floor is full. With a floor above 1, one
project's cards could take every slot, and cards of one project that build on each other (create a
record, then edit it, then delete it) started at the same time, each from a base where the earlier
ones were not merged yet. With a lane of 1 a project runs one card at a time and its others wait
in TO-DO, while another project's card still starts. No lane keeps the floor alone, as before.

The doubles are the engine's list of running jobs and, for the unit rows, the registry's names;
the cut is the shipped `_within_the_projects_lane`, and the last rows run the shipped `scan_todo`
over a real local board.

THE SCAN ALSO CUTS TO THE FLOOR'S FREE SLOTS (#614), after the lane. So the engine's double answers
the floor's count as well as the lane's, and each row that runs `scan_todo` names its floor: wide
enough that the lane is what cuts, or narrow enough that the floor is.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge.runtime.lanes import lane_of
from beeverforge.runtime.temporal import activities as act

LANE = "BEEVERFORGE_JOBS_PER_PROJECT"
FLOOR = "BEEVERFORGE_MAX_CONCURRENT_JOBS"
NAMES = ["web", "api", "shop", "shop-admin"]


class _Engine:
    """The engine's visibility list: the ids of the jobs running now. It answers the two counts a
    scan makes, the lane's (this project's jobs) and the floor's (#614: every job and box proof),
    and no other question.

    A QUESTION IT DOES NOT KNOW FAILS THE TEST, never the count: the floor's count is allowed to
    fail (`_no_more_than_the_floor_has_free` then leaves every card through), so an `assert` here
    was swallowed there, and the scan rows passed without the floor ever being counted.
    `pytest.fail` raises outside `Exception`, which that handler does not catch."""

    def __init__(self, running: list[str]) -> None:
        self.running = running

    async def list_workflows(self, query: str):
        the_lanes = 'WorkflowType = "JobWorkflow"' in query
        the_floors = 'WorkflowType IN ("JobWorkflow", "BoxProveWorkflow")' in query
        if not (the_lanes or the_floors) or 'ExecutionStatus = "Running"' not in query:
            pytest.fail(f"the engine was asked a count this double does not answer: {query}")
        for wid in self.running:
            yield SimpleNamespace(id=wid)


def _engine(monkeypatch, running: list[str]) -> None:
    monkeypatch.setattr(act, "engine_client", lambda: _Engine(running))


def _lane(monkeypatch, value: str | None) -> None:
    if value is None:
        monkeypatch.delenv(LANE, raising=False)
    else:
        monkeypatch.setenv(LANE, value)


def _floor(monkeypatch, slots: int) -> None:
    monkeypatch.setenv(FLOOR, str(slots))


@pytest.fixture(autouse=True)
def _the_state_directory(monkeypatch, tmp_path):
    """What the poller leaves for the board is written under the state directory."""
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))


@pytest.fixture
def world(monkeypatch):
    def _set(running: list[str], lane: str | None):
        _engine(monkeypatch, running)
        names = [SimpleNamespace(name=n, lane=None) for n in NAMES]
        monkeypatch.setattr(act, "ProjectRegistry",
                            lambda: SimpleNamespace(list=lambda: names,
                                                    get=lambda n: next(p for p in names
                                                                       if p.name == n)))
        _lane(monkeypatch, lane)
    return _set


def _cut(project: str, admitted: list[str]) -> list[str]:
    return asyncio.run(act._within_the_projects_lane(project, admitted))


def test_with_a_lane_of_one_a_busy_project_starts_nothing(world):
    world(["beeverforge-web-1"], "1")

    assert _cut("web", ["2", "3"]) == []


def test_with_a_lane_of_one_an_idle_project_starts_only_its_first_card(world):
    world([], "1")

    assert _cut("web", ["1", "2", "3"]) == ["1"]


def test_another_projects_running_card_does_not_take_this_projects_lane(world):
    world(["beeverforge-web-1", "beeverforge-other-74"], "1")

    assert _cut("api", ["1", "2"]) == ["1"]


def test_a_job_belongs_to_the_longest_project_name_that_prefixes_it(world):
    world(["beeverforge-shop-admin-7"], "1")

    assert _cut("shop", ["12"]) == ["12"]
    assert _cut("shop-admin", ["8"]) == []

    world(["beeverforge-shop-12"], "1")

    assert _cut("shop", ["13"]) == []
    assert _cut("shop-admin", ["8"]) == ["8"]


def test_a_ref_with_a_hyphen_is_still_its_projects_job(world):
    """A Jira ref carries a hyphen (`ADM-7`), so the id is split at a registered name, never at its
    last hyphen, which would file the job under a project called `shop-ADM`."""
    world(["beeverforge-shop-ADM-7"], "1")

    assert _cut("shop", ["ADM-8"]) == []


def test_a_job_picked_up_from_0_7_holds_its_projects_lane(world):
    """A job started by OpenFactory 0.7 keeps the id 0.7 gave it (`openfactory-<project>-<ref>`,
    #264) and is still that project's running job."""
    world(["openfactory-web-1"], "1")

    assert _cut("web", ["2"]) == []
    assert _cut("api", ["5"]) == ["5"]


def test_a_lane_that_cannot_be_counted_starts_nothing(world, monkeypatch):
    """The floor's cut may fail open, because the poller counted the floor before it scanned.
    Nobody else counts the lane: a list of running jobs the engine does not answer raises, the
    activity is retried, and no card starts on a count that was not made."""
    world([], "1")

    class _Silent:
        """The list is handed back and fails when it is read, as the engine's own does."""

        def list_workflows(self, query: str):
            return self

        def __aiter__(self):
            return self

        async def __anext__(self):
            raise RuntimeError("the engine does not answer")

    monkeypatch.setattr(act, "engine_client", lambda: _Silent())

    with pytest.raises(RuntimeError, match="does not answer"):
        _cut("web", ["1", "2"])


@pytest.mark.parametrize("lane", [None, "", " ", "0", "-1", "many"])
def test_without_a_lane_a_project_runs_one_card_at_a_time(world, lane):
    """A deployment that sets no lane, or one that is not a lane, gets ONE: the floor alone no
    longer decides (a deliberate change, ADR-0007 amended)."""
    world([], lane)

    assert _cut("web", ["3", "4"]) == ["3"]
    world(["beeverforge-web-1"], lane)
    assert _cut("web", ["3", "4"]) == []


@pytest.mark.parametrize("value", [None, "", " ", "0", "-1", "-7", "many"])
def test_a_lane_the_reference_calls_none_reads_as_one(monkeypatch, value):
    """What the configuration reference promises of the value itself: unset, empty, `0`, below `0`
    and not a whole number all read as `1`, never as a width a reader could compute with."""
    _lane(monkeypatch, value)

    assert lane_of(SimpleNamespace(lane=None)) == 1


def test_a_wider_lane_lets_that_many_run(world):
    world(["beeverforge-web-1"], "2")

    assert _cut("web", ["2", "3"]) == ["2"]


def test_a_card_whose_job_already_runs_takes_no_second_place_in_the_lane(world):
    """A card stays in TO-DO until its job moves it, and a parked job's card can be dragged back
    there. Its job is already counted among the running ones, so the card is not waiting: with a
    lane of two the next card starts beside it. Before, the cut answered the running card, the
    start skipped it as already started, and a lane of two ran as a lane of one."""
    world(["beeverforge-web-1"], "2")

    assert _cut("web", ["1", "2", "3"]) == ["2"]

    world(["beeverforge-web-1"], "3")
    assert _cut("web", ["1", "2", "3"]) == ["2", "3"]

    world(["beeverforge-web-1"], "1")
    assert _cut("web", ["1", "2"]) == []


def test_a_lane_that_holds_cards_back_says_so_in_the_log(world, caplog):
    world(["beeverforge-web-1"], "1")

    with caplog.at_level("INFO"):
        assert _cut("web", ["2", "3"]) == []

    assert "BEEVERFORGE_PROJECT_LANE web" in caplog.text


def test_a_lane_with_room_for_every_card_says_nothing(world, caplog):
    world(["beeverforge-web-1"], "3")

    with caplog.at_level("INFO"):
        assert _cut("web", ["2", "3"]) == ["2", "3"]

    assert "BEEVERFORGE_PROJECT_LANE" not in caplog.text


def test_a_lane_that_is_not_a_number_is_said_in_the_log(monkeypatch, caplog):
    _lane(monkeypatch, "many")

    with caplog.at_level("WARNING", logger="beeverforge.lanes"):
        assert lane_of(SimpleNamespace(lane=None)) == 1

    assert LANE in caplog.text and "many" in caplog.text


# ── the poller's own read ───────────────────────────────────────────────────────────────────────

QUEUE = "TO-DO"


def _a_project_with_three_cards_in_todo(monkeypatch, tmp_path, *, hotfix_first: str = "") -> None:
    """`shop` and `shop-admin` registered on the local row, `shop`'s #1–#3 in TO-DO. With
    `hotfix_first`, `shop` picks up cards labelled `hotfix` first (`pickup_priority`, #845) and
    that card carries the label."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    # A WORKTREE BOX HAS NOTHING TO PROVE (ADR-0037 D5), so no proof gates this pickup
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    registry = ProjectRegistry()
    for name in ("shop", "shop-admin"):
        # these rows are about the lane, not about areas: the cards carry none (#1163)
        registry.add(Project(name=name, repo_path=str(tmp_path), language="en", hold_overlap=False,
                             tracker=ProviderRef(kind="local", repo=name, options={}),
                             **({"pickup_priority": ["hotfix"]} if hotfix_first else {})))
    project = registry.get("shop")
    LocalBoardSetup().create(project=project, owner="", title="shop", token=None)
    tracker = build_tracker(project)
    cards = [tracker.create_ticket(title=t, body="x") for t in ("create", "edit", "delete")]
    assert cards == ["#1", "#2", "#3"]
    if hotfix_first:
        tracker.add_label(hotfix_first, "hotfix")
    board = build_board(project)
    for n in ("1", "2", "3"):
        assert board.set_column(issue=n, issue_url="", name=QUEUE) is True


def _scan() -> list[str]:
    from beeverforge.runtime.temporal.io import ScanInput

    return asyncio.run(act.scan_todo(ScanInput(project="shop", board_owner="", board_number="",
                                               pickup_status=QUEUE)))


def test_the_poller_reads_the_queue_through_the_lane(monkeypatch, tmp_path):
    _a_project_with_three_cards_in_todo(monkeypatch, tmp_path)
    _lane(monkeypatch, "1")
    _floor(monkeypatch, 4)  # three slots free beside the one job running: the lane is what cuts

    # a job of `shop-admin`, whose id `shop`'s prefix also starts, is not `shop`'s
    _engine(monkeypatch, ["beeverforge-shop-admin-9"])
    assert _scan() == ["1"]

    _engine(monkeypatch, ["beeverforge-shop-1"])
    assert _scan() == []


def test_without_a_lane_the_poller_starts_one_card(monkeypatch, tmp_path):
    _a_project_with_three_cards_in_todo(monkeypatch, tmp_path)
    _lane(monkeypatch, None)
    _floor(monkeypatch, 4)  # the floor has room for every card: the default lane of one cuts
    _engine(monkeypatch, [])

    assert _scan() == ["1"]

    _engine(monkeypatch, ["beeverforge-shop-1"])
    assert _scan() == []


def test_the_floors_free_slots_cut_what_the_lane_lets_through(monkeypatch, tmp_path):
    """The lane sits inside the floor. With room in `shop`'s lane for two cards and one slot free
    on the floor, one card starts; with the floor full, none does, whatever the lane has room for."""
    _a_project_with_three_cards_in_todo(monkeypatch, tmp_path)
    _lane(monkeypatch, "2")
    _floor(monkeypatch, 3)

    _engine(monkeypatch, ["beeverforge-web-1", "beeverforge-web-2"])
    assert _scan() == ["1"]

    _engine(monkeypatch, ["beeverforge-web-1", "beeverforge-web-2", "beeverforge-api-4"])
    assert _scan() == []


def test_the_lane_keeps_the_card_the_projects_pickup_priority_puts_first(monkeypatch, tmp_path):
    """The queue is ordered before it is cut (#845): with a lane of one and the last card of the
    board labelled `hotfix`, that card is the one that starts, never the board's first."""
    _a_project_with_three_cards_in_todo(monkeypatch, tmp_path, hotfix_first="#3")
    _lane(monkeypatch, "1")
    _floor(monkeypatch, 4)
    _engine(monkeypatch, [])

    assert _scan() == ["3"]

    _lane(monkeypatch, "2")
    assert _scan() == ["3", "1"]


def test_a_wide_lane_leaves_the_floor_to_cut_the_pollers_read(monkeypatch, tmp_path):
    """An explicit large lane is the way to say "as many as the floor allows"."""
    _a_project_with_three_cards_in_todo(monkeypatch, tmp_path)
    _lane(monkeypatch, "99")
    _floor(monkeypatch, 3)
    _engine(monkeypatch, ["beeverforge-shop-9"])

    assert _scan() == ["1", "2"]


# ── the panel's "Scan TO-DO now" button holds the same lane (#480) ──────────────────────────────
#
# The button (`actions/catalog.py::_scan`, `POST /api/projects/{project}/scan`) counted the floor
# alone, so pressing it on an idle floor started a project's whole TO-DO at once — the dependent
# cards the lane exists to keep apart. The doubles are the ones `test_the_action_layer.py` gives
# `_scan`; the cut is the shipped action.

from beeverforge import actions  # noqa: E402
from tests.test_the_action_layer import (  # noqa: E402
    _AsyncReturns,
    _CardsThatWaitOn,
    _FakeBoard,
    _FakeTemporalClient,
    _scan_project,
    _WorkflowAlreadyStartedError,
)


class _EngineThatStartsNoJobTwice(_FakeTemporalClient):
    """`_FakeTemporalClient`, and as the engine does it refuses to start a job whose id is among
    the running ones."""

    async def start_workflow(self, workflow_type, params, *, id, task_queue):  # noqa: A002
        if id in self._running:
            raise _WorkflowAlreadyStartedError(id)
        await super().start_workflow(workflow_type, params, id=id, task_queue=task_queue)


@pytest.fixture
def button(monkeypatch):
    from beeverforge.registry import ProjectRegistry

    project = _scan_project()  # registered as `demo`
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(ProjectRegistry, "list",
                        lambda self: [SimpleNamespace(name=n) for n in ("demo", "demo-admin")])
    monkeypatch.setattr("beeverforge.credentials.tracker_token", lambda: "tok")
    monkeypatch.setattr("beeverforge.factory.resolve_box_image",
                        lambda *_a, **_kw: "beeverforge-python")
    monkeypatch.setattr("beeverforge.runtime.temporal.activities._tracker_for",
                        lambda p: _CardsThatWaitOn())

    def _set(todo: list[str], running: list[str], lane: str | None, *, floor: int = 3,
             started_since_the_count: tuple[str, ...] = ()) -> _FakeTemporalClient:
        monkeypatch.setattr("beeverforge.runtime.temporal.max_concurrent_jobs", lambda: floor)
        client = _EngineThatStartsNoJobTwice(running=running,
                                             fail_started=set(started_since_the_count))
        monkeypatch.setattr("beeverforge.adapters.board.build_board",
                            lambda *_a, **_kw: _FakeBoard(todo))
        monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                            lambda: _AsyncReturns(client))
        _lane(monkeypatch, lane)
        return client
    return _set


async def test_the_button_starts_only_the_first_card_on_an_idle_floor(button):
    client = button(["1", "2", "3"], [], "1")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == ["1"] and out.data["skipped"] == ["2", "3"]
    assert [wf_id for wf_id, _ in client.launched] == ["beeverforge-demo-1"]


async def test_the_button_starts_nothing_while_the_projects_card_runs_and_says_why(button):
    client = button(["2", "3"], ["beeverforge-demo-1"], "1")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == [] and client.launched == []
    assert "lane of 1" in out.message


async def test_a_job_of_a_longer_name_does_not_take_the_buttons_lane(button):
    button(["1", "2"], ["beeverforge-demo-admin-9"], "1")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == ["1"]


async def test_a_ref_with_a_hyphen_is_still_the_buttons_projects_job(button):
    button(["1", "2"], ["beeverforge-demo-CONT-7"], "1")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == []


async def test_a_wider_lane_lets_the_button_start_that_many(button):
    """A lane of three with one of the project's jobs running has room for two. The floor has
    four slots free, one for every card, so the lane is what stops at two. On a floor of three
    this row gave the same answer with the lane's cut removed, and proved nothing."""
    button(["2", "3", "4"], ["beeverforge-demo-1"], "3", floor=5)

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == ["2", "3"] and out.data["skipped"] == ["4"]


async def test_the_buttons_lane_never_widens_the_floor(button):
    client = button(["1", "2", "3"], ["beeverforge-other-5"], "3", floor=2)

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == ["1"]  # the floor has room for 1, whatever the lane says
    assert [wf_id for wf_id, _ in client.launched] == ["beeverforge-demo-1"]


async def test_a_full_floor_is_named_as_the_floor_even_with_a_lane(button):
    """The lane has room (one of two), and the floor is full because of another project: the
    message blames the floor."""
    button(["2"], ["beeverforge-demo-1", "beeverforge-other-5"], "2", floor=2)

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == [] and out.message.startswith("Floor busy")


async def test_without_a_lane_the_button_starts_one_card(button):
    button(["1", "2", "3"], [], None)

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == ["1"]


async def test_a_wide_lane_lets_the_button_fill_the_floor(button):
    button(["1", "2", "3"], [], "99")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == ["1", "2", "3"]


async def test_a_card_whose_job_already_runs_takes_no_second_place_in_the_buttons_lane(button):
    """#1's job runs and its card is still in TO-DO. The job is counted in the lane of two, so
    #2 starts beside it. Before, the engine's "already started" for #1 took the lane's last
    place a second time and nothing started."""
    client = button(["1", "2", "3"], ["beeverforge-demo-1"], "2")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == ["2"] and out.data["skipped"] == ["1", "3"]
    assert [wf_id for wf_id, _ in client.launched] == ["beeverforge-demo-2"]


async def test_a_card_started_since_the_button_counted_still_takes_its_place_in_the_lane(button):
    """The other side: a job the count did not see (a second press, or the poller's tick, started
    it a moment ago) is refused by the engine as already started, and that card holds the lane's
    place. Handing the place to the next card would run two jobs on a lane of one."""
    client = button(["1", "2"], [], "1", started_since_the_count=("1",))

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == [] and client.launched == []


async def test_the_button_names_the_lane_that_held_the_cards_it_left(button):
    """#480's own case: an idle floor of three, a lane of one, three cards. The first starts, and
    the message says what holds the other two — the lane, since the floor had room for them."""
    button(["1", "2", "3"], [], "1")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == ["1"] and out.data["skipped"] == ["2", "3"]
    assert "2 left in TO-DO" in out.message and "demo's lane of 1" in out.message


async def test_the_button_names_no_lane_when_the_floor_held_the_cards_it_left(button):
    """One slot free on a floor of three, and room in the lane for two: the floor is what left
    the second card in TO-DO, so the message does not blame the lane."""
    button(["1", "2", "3"], ["beeverforge-other-1", "beeverforge-other-2"], "2")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == ["1"] and out.data["skipped"] == ["2", "3"]
    assert "2 left in TO-DO" in out.message and "lane" not in out.message


async def test_a_wide_lane_names_none_when_the_floor_held_the_card_it_left(button):
    button(["1", "2", "3", "4"], [], "99")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.data["started"] == ["1", "2", "3"] and out.data["skipped"] == ["4"]
    assert "1 left in TO-DO" in out.message and "lane" not in out.message
