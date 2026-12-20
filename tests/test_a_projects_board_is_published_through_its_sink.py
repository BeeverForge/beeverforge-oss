"""A deployment publishes each project's board through its metrics/event sink (#640).

WHAT WAS MISSING: a dashboard outside the deployment could learn a project's board only by asking
the panel, and every ask is a full board read (`GET /api/board/{project}`) beside the running job,
on the tracker's rate budget. The board read model now goes through the sink once, when it changes.

WHAT IS HELD HERE, with a fake clock, a fake sink and a fake board read (no test waits on real
time):
  · an unchanged board publishes nothing; a changed one publishes once, with a content hash;
  · two changes inside one `poll_seconds` publish once, with the later content, and a tick inside
    the cadence reads nothing at all;
  · a card action publishes once outside the cadence, and still only if the hash changed;
  · `None` (could not be read) is published as the marker and is not an empty board; an empty
    board is published as empty; a board that comes back after a failed read is published again;
  · a sink without the capability is given nothing, and the board is not even read;
  · a row that does not say `poll_seconds` is read after an action, never on a cadence;
  · the door every card action goes through publishes after the action, once.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from beeverforge.api.read_models import BoardRead
from beeverforge.observability import board_publication, publication
from beeverforge.observability.publication import Publication

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def tick(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class Sink:
    """Takes the board and remembers every publication it was given."""

    def __init__(self, *, takes: bool = True) -> None:
        self.given: list[Publication] = []
        self._takes = takes

    def takes(self, model: str) -> bool:
        return self._takes and model == board_publication.MODEL

    def publish(self, pub: Publication) -> bool:
        self.given.append(pub)
        return True

    def rows(self) -> list:
        return [row for pub in self.given for row in pub.rows]


class OldSink:
    """A sink from before publications existed: it has `record` and nothing else."""

    def __init__(self) -> None:
        self.records: list = []

    def record(self, rec) -> bool:
        self.records.append(rec)
        return True


class FakeBoard:
    """The board's read model, as `board_view` answers it, and a count of the reads made."""

    def __init__(self, cards: list | None = None) -> None:
        self.cards: list | None = [] if cards is None else cards
        self.unreadable = False
        self.reads = 0

    def view(self) -> dict | None:
        self.reads += 1
        if self.unreadable:
            return None
        return {"project": "demo", "columns": ["To do", "Done"] if self.cards is not None else None,
                "cards": self.cards, "poll_seconds": 3, "board": True}


def _round(tmp_path: Path, board: FakeBoard, sink: object, clock: Clock, *,
           cadence: int | None = 3, after_action: bool = False):
    return board_publication.publish_round(
        "demo", read=board.view, cadence_seconds=cadence, sink=sink,
        state_path=tmp_path / "board.json", clock=clock, after_action=after_action)


def _card(ref: str, column: str = "To do") -> dict:
    return {"ref": ref, "column": column, "title": f"card {ref}", "labels": [], "updated_at": ""}


def test_a_board_is_published_once_with_its_content_hash(tmp_path: Path) -> None:
    board, sink, clock = FakeBoard([_card("#1")]), Sink(), Clock()
    done = _round(tmp_path, board, sink, clock)
    assert done.published == 1 and len(sink.given) == 1
    pub = sink.given[0]
    assert (pub.project, pub.model, pub.unreadable) == ("demo", "board", False)
    (row,) = pub.rows
    assert row.hash == publication.content_hash(row.body)
    assert row.body["cards"][0]["ref"] == "#1"
    # the body is the shape of the read model
    assert BoardRead.model_validate(row.body).cards is not None


def test_an_unchanged_board_publishes_nothing(tmp_path: Path) -> None:
    board, sink, clock = FakeBoard([_card("#1")]), Sink(), Clock()
    _round(tmp_path, board, sink, clock)
    clock.tick(10)
    again = _round(tmp_path, board, sink, clock)
    assert board.reads == 2          # it WAS read again, outside the cadence
    assert again.published == 0 and len(sink.given) == 1


def test_a_changed_board_publishes_once(tmp_path: Path) -> None:
    board, sink, clock = FakeBoard([_card("#1")]), Sink(), Clock()
    _round(tmp_path, board, sink, clock)
    board.cards = [_card("#1", "Done")]
    clock.tick(10)
    _round(tmp_path, board, sink, clock)
    assert len(sink.given) == 2
    assert sink.given[1].rows[0].body["cards"][0]["column"] == "Done"


def test_two_changes_inside_one_cadence_publish_once_with_the_later_content(tmp_path: Path) -> None:
    board, sink, clock = FakeBoard([_card("#1")]), Sink(), Clock()
    _round(tmp_path, board, sink, clock)
    board.cards = [_card("#1", "Done")]
    clock.tick(1)
    board.cards = [_card("#1", "Done"), _card("#2")]
    inside = _round(tmp_path, board, sink, clock)
    assert inside.published == 0 and board.reads == 1       # a tick inside the cadence reads nothing
    clock.tick(2)
    _round(tmp_path, board, sink, clock)
    assert len(sink.given) == 2
    assert [c["ref"] for c in sink.given[1].rows[0].body["cards"]] == ["#1", "#2"]


def test_a_card_action_publishes_once_outside_the_cadence(tmp_path: Path) -> None:
    board, sink, clock = FakeBoard([_card("#1")]), Sink(), Clock()
    _round(tmp_path, board, sink, clock)
    board.cards = [_card("#1", "Done")]
    clock.tick(1)                                            # still inside poll_seconds
    done = _round(tmp_path, board, sink, clock, after_action=True)
    assert done.published == 1 and len(sink.given) == 2
    # the same action's board, read again, is the hash already published
    clock.tick(0.1)
    _round(tmp_path, board, sink, clock, after_action=True)
    assert len(sink.given) == 2


def test_an_action_that_changed_nothing_publishes_nothing(tmp_path: Path) -> None:
    board, sink, clock = FakeBoard([_card("#1")]), Sink(), Clock()
    _round(tmp_path, board, sink, clock)
    clock.tick(0.5)
    done = _round(tmp_path, board, sink, clock, after_action=True)
    assert board.reads == 2 and done.published == 0 and len(sink.given) == 1


def test_a_board_that_could_not_be_read_is_none_and_not_an_empty_board(tmp_path: Path) -> None:
    board, sink, clock = FakeBoard([]), Sink(), Clock()
    _round(tmp_path, board, sink, clock)                     # an EMPTY board, published as empty
    empty = sink.given[0]
    assert not empty.unreadable
    assert empty.rows[0].body["cards"] == []

    board.unreadable = True
    clock.tick(10)
    _round(tmp_path, board, sink, clock)
    lost = sink.given[1]
    assert lost.unreadable is True and lost.rows == []       # the marker: no rows, never `[]` cards
    assert lost.header()["readable"] is False

    # still unreadable: said once, not every tick
    clock.tick(10)
    _round(tmp_path, board, sink, clock)
    assert len(sink.given) == 2


def test_a_board_that_is_read_again_after_a_failed_read_is_published_again(tmp_path: Path) -> None:
    board, sink, clock = FakeBoard([_card("#1")]), Sink(), Clock()
    _round(tmp_path, board, sink, clock)
    board.unreadable = True
    clock.tick(10)
    _round(tmp_path, board, sink, clock)
    board.unreadable = False                                 # the very same content as before
    clock.tick(10)
    _round(tmp_path, board, sink, clock)
    assert len(sink.given) == 3
    assert sink.given[2].unreadable is False and sink.given[2].rows[0].body["cards"][0]["ref"] == "#1"


def test_a_read_that_raises_is_a_board_that_could_not_be_read(tmp_path: Path) -> None:
    sink, clock = Sink(), Clock()

    def boom() -> dict:
        raise RuntimeError("tracker said 504")

    done = board_publication.publish_round(
        "demo", read=boom, cadence_seconds=3, sink=sink, state_path=tmp_path / "b.json",
        clock=clock)
    assert sink.given[0].unreadable is True and done.published == 0


def test_a_board_whose_columns_could_not_be_read_is_unreadable(tmp_path: Path) -> None:
    board, sink, clock = FakeBoard(), Sink(), Clock()
    board.cards = None                                       # columns None, cards None
    _round(tmp_path, board, sink, clock)
    assert sink.given[0].unreadable is True and sink.given[0].rows == []


def test_a_sink_without_the_capability_is_given_nothing(tmp_path: Path) -> None:
    board, clock = FakeBoard([_card("#1")]), Clock()
    for sink in (OldSink(), Sink(takes=False), object()):
        done = _round(tmp_path, board, sink, clock, after_action=True)
        assert done.published == 0
    assert board.reads == 0          # not even read
    assert OldSink().records == []


def test_a_sink_that_does_not_land_is_offered_the_board_again(tmp_path: Path) -> None:
    class Refusing(Sink):
        def publish(self, pub: Publication) -> bool:
            super().publish(pub)
            return False

    board, sink, clock = FakeBoard([_card("#1")]), Refusing(), Clock()
    _round(tmp_path, board, sink, clock)
    clock.tick(10)
    _round(tmp_path, board, sink, clock)
    assert len(sink.given) == 2


def test_a_board_that_says_no_cadence_is_read_after_an_action_only(tmp_path: Path) -> None:
    board, sink, clock = FakeBoard([_card("#1")]), Sink(), Clock()
    ticked = _round(tmp_path, board, sink, clock, cadence=None)
    assert board.reads == 0 and ticked.published == 0
    acted = _round(tmp_path, board, sink, clock, cadence=None, after_action=True)
    assert board.reads == 1 and acted.published == 1


def test_the_poll_cadence_is_the_boards_own_answer() -> None:
    class Watched:
        def poll_seconds(self) -> int:
            return 7

    class Hosted:
        pass

    assert board_publication.cadence_of(Watched()) == 7
    assert board_publication.cadence_of(Hosted()) is None
    assert board_publication.cadence_of(None) is None


def test_the_pickup_read_is_not_a_full_board_read(monkeypatch, tmp_path) -> None:
    """`scan_todo` is RUN, and a full board read or a publication would raise: neither happens."""
    import asyncio

    import beeverforge.api.app as app
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal.io import ScanInput

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path),
                         tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    board = build_board(project)
    queue = board.pickup_column()
    ref = build_tracker(project).create_ticket(title="One", body="x")
    assert board.set_column(issue=ref.lstrip("#"), issue_url="", name=queue) is True

    async def free():
        return 1

    def forbidden(*a, **k):
        raise AssertionError("the pickup read became a full board read")

    monkeypatch.setattr(acts, "_floor_free", free)
    monkeypatch.setattr(app, "board_view", forbidden)
    monkeypatch.setattr(board_publication, "publish_project", forbidden)
    monkeypatch.setattr(board_publication, "publish_round", forbidden)
    picked = asyncio.run(acts.scan_todo(ScanInput(project="acme", board_owner="", board_number="",
                                                  pickup_status=queue)))
    assert picked == [ref.lstrip("#")]


@pytest.mark.parametrize("event_name,where", [
    ("FILED", "BACKLOG"),          # filing: a split files its children through this event
    ("PROMOTED", "BACKLOG"),       # moving a card
    ("PARKED", "RUNNING"),         # a job's own ending
    ("DELIVERED", "MERGED"),       # delivering
])
def test_the_door_publishes_the_board_once_after_each_kind_of_action(event_name, where) -> None:
    """Every card action goes through `lifecycle.card.transition`; it asks its ports to publish."""
    from beeverforge.lifecycle import card as door
    from beeverforge.lifecycle.ports import Seen
    from beeverforge.lifecycle.table import CardEvent, State

    calls: list[str] = []

    class Ports:
        name = "demo"

        def publish_board(self) -> None:
            calls.append("published")

        def sink(self):
            return None

        def seen(self, card):
            return Seen(state=State[where], open=True)

        def asked_in(self, card):
            return ""

        def column(self, *a, **k):
            return "ok"

        place = forget = loops = tell = comment = close = column

    class Project:
        language = None
        name = "demo"

    moved = door.transition(Project(), "#1", CardEvent[event_name], by="a person", ports=Ports())
    board_publication.drain()
    assert not moved.refused and calls == ["published"]


def test_the_publication_after_an_action_runs_after_the_transition_returns() -> None:
    """The board read is off the transition's path: it is not run before the door has answered, and
    the one worker is reused — no thread per publish."""
    import threading

    from beeverforge.lifecycle import card as door
    from beeverforge.lifecycle.ports import Seen
    from beeverforge.lifecycle.table import CardEvent, State

    answered = threading.Event()
    ran_on: list[tuple[bool, str, int]] = []

    class Ports:
        name = "demo-after"

        def publish_board(self) -> None:
            ran_on.append((answered.is_set(), threading.current_thread().name,
                           threading.get_ident()))

        def sink(self):
            return None

        def seen(self, card):
            return Seen(state=State.BACKLOG, open=True)

        def asked_in(self, card):
            return ""

        def column(self, *a, **k):
            return "ok"

        place = forget = loops = tell = comment = close = column

    class Project:
        language = None
        name = "demo-after"

    gate = threading.Event()
    real = Ports.publish_board
    Ports.publish_board = lambda self: (gate.wait(5), real(self))[1]
    for _ in range(3):
        door.transition(Project(), "#1", CardEvent.PROMOTED, by="a person", ports=Ports())
        answered.set()
        gate.set()
        board_publication.drain()
        answered.clear()
        gate.clear()
    assert len(ran_on) == 3
    assert all(after and name.startswith("board-publication") for after, name, _ in ran_on)
    assert len({ident for *_, ident in ran_on}) == 1, "a publication started a worker of its own"


def test_a_board_with_no_board_is_not_available_and_not_unreadable(tmp_path: Path) -> None:
    sink, clock = Sink(), Clock()
    board_publication.publish_round(
        "demo", read=lambda: {"project": "demo", "columns": None, "cards": None, "board": False},
        cadence_seconds=3, sink=sink, state_path=tmp_path / "b.json", clock=clock)
    pub = sink.given[0]
    assert pub.unreadable is False and pub.rows == [] and pub.meta == {"available": False}


# ── the review of the first pass (F1-F8) ────────────────────────────────────────────────────────


def test_a_change_made_while_a_read_is_running_is_published_by_the_read_in_progress(
        tmp_path: Path) -> None:
    """F1: a publication that finds the lock busy used to be dropped; it marks the board dirty and
    the holder reads it once more before it lets go."""
    import threading

    board, sink, clock = FakeBoard([_card("#1")]), Sink(), Clock()
    inside, release = threading.Event(), threading.Event()
    state_path = tmp_path / "board.json"

    def slow_read():
        view = board.view()                 # the board as it was when this read began
        if board.reads == 1:
            inside.set()
            assert release.wait(10)         # an event, never a sleep
        return view

    holder = threading.Thread(target=lambda: board_publication.publish_round(
        "demo", read=slow_read, cadence_seconds=3, sink=sink, state_path=state_path, clock=clock,
        after_action=True))
    holder.start()
    assert inside.wait(10)
    board.cards = [_card("#1", "Done")]     # the change made during the read
    busy = board_publication.publish_round(
        "demo", read=slow_read, cadence_seconds=3, sink=sink, state_path=state_path, clock=clock,
        after_action=True)
    assert busy.published == 0
    release.set()
    holder.join(10)
    assert not holder.is_alive()
    assert board.reads == 2
    assert sink.given[-1].rows[0].body["cards"][0]["column"] == "Done"


def test_a_scheduled_round_that_finds_the_lock_busy_leaves_no_second_read(tmp_path: Path) -> None:
    import fcntl

    board, sink, clock = FakeBoard([_card("#1")]), Sink(), Clock()
    lock = publication.lock_path(tmp_path / "board.json")
    with open(lock, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        done = _round(tmp_path, board, sink, clock)
    assert done.published == 0 and board.reads == 0
    assert _round(tmp_path, board, sink, clock).published == 1 and board.reads == 1


def test_ports_publish_board_asks_for_the_round_after_an_action(monkeypatch) -> None:
    """F2: the real door passes `after_action=True`; without it the cadence swallows the read."""
    from types import SimpleNamespace

    from beeverforge.lifecycle.ports import Ports

    seen: list[dict] = []
    monkeypatch.setattr(board_publication, "publish_project",
                        lambda project, **kw: seen.append(kw))
    Ports(SimpleNamespace(name="demo")).publish_board()
    assert seen == [{"after_action": True}]


@pytest.fixture
def local_project(tmp_path, monkeypatch):
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    board = build_board(project)
    tracker = build_tracker(project)
    ref = tracker.create_ticket(title="One", body="x")
    assert board.set_column(issue=ref.lstrip("#"), issue_url="", name=board.pickup_column())
    return project


def test_the_real_read_reaches_the_sink_as_a_valid_board(local_project) -> None:
    """F3: `publish_project` → `board_view`, with the real board, token helpers and state dir."""
    sink, clock = Sink(), Clock()
    done = board_publication.publish_project(local_project, after_action=True, sink=sink,
                                             clock=clock)
    assert done.published == 1, done.said
    body = sink.given[0].rows[0].body
    assert BoardRead.model_validate(body).board is True
    assert [c["ref"] for c in body["cards"]] == ["1"]


def test_a_token_that_raises_still_publishes_the_tickets_only_answer(
        local_project, monkeypatch) -> None:
    import beeverforge.adapters.board as boards
    import beeverforge.credentials as credentials

    def boom(*a, **k):
        raise RuntimeError("no credential store")

    monkeypatch.setattr(credentials, "tracker_token_for", boom)
    monkeypatch.setattr(boards, "build_board", lambda *a, **k: None)
    sink = Sink()
    board_publication.publish_project(local_project, after_action=True, sink=sink, clock=Clock())
    assert sink.given[0].unreadable is False and sink.given[0].meta == {"available": False}


def test_a_board_that_says_no_cadence_is_read_on_the_fallback_schedule(
        local_project, monkeypatch) -> None:
    """F4: a hosted row (no `poll_seconds`) is read on the work-history schedule, so a change made
    in the vendor's own interface is published."""
    sink, clock = Sink(), Clock()
    monkeypatch.setattr(board_publication, "cadence_of", lambda board: None)
    first = board_publication.publish_project(local_project, sink=sink, clock=clock,
                                              fallback_cadence=60)
    assert first.published == 1
    clock.tick(30)
    assert board_publication.publish_project(local_project, sink=sink, clock=clock,
                                             fallback_cadence=60).said == \
        "read inside this cadence already"
    clock.tick(60)
    assert board_publication.publish_project(local_project, sink=sink, clock=clock,
                                             fallback_cadence=60).said == "nothing changed"
    # with no fallback it is still read after an action only
    clock.tick(600)
    assert "no cadence" in board_publication.publish_project(local_project, sink=sink,
                                                             clock=clock).said


def test_the_sqlite_store_takes_the_board_and_gives_it_back(tmp_path: Path) -> None:
    """F5."""
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    store = SqliteMetricsSink(tmp_path / "metrics.db")
    board, clock = FakeBoard([_card("#1")]), Clock()
    done = _round(tmp_path, board, store, clock)
    assert done.published == 1
    rows = {r["key"]: r for r in store.publications("demo", board_publication.MODEL)}
    assert rows["board"]["body"]["cards"][0]["ref"] == "#1"
    assert rows["board"]["hash"] == publication.content_hash(rows["board"]["body"])
    assert rows[""]["body"]["readable"] is True
    assert store.scan() == []


def test_a_split_publishes_the_board_once_for_the_whole_action(
        tmp_path, monkeypatch) -> None:
    """F6: N children and the parent's close are one action: one board read."""
    from types import SimpleNamespace

    import beeverforge.loader
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.runtime.temporal import activities as acts
    from tests.test_a_card_the_sizer_splits_keeps_what_its_author_wrote import (
        CHILDREN,
        PARENT_BODY,
        _split,
    )

    tracker = LocalTracker("acme", db_path=tmp_path / "board.db")
    monkeypatch.setattr(acts, "_tracker_for", lambda project: tracker)
    monkeypatch.setattr(acts.ProjectRegistry, "get",
                        lambda self, name: SimpleNamespace(name="acme", language="en"))
    monkeypatch.setattr(beeverforge.loader, "load_manifest",
                        lambda project: SimpleNamespace(split_to_todo=False))
    published: list[str] = []
    monkeypatch.setattr(Ports, "publish_board", lambda self: published.append("board"))
    # HOLD THE WORKER BUSY FIRST (#1159): the assertion below would otherwise read the list
    # before the publication the action scheduled ever ran, which is the race CI hit as [].
    # The 0.3 s sleep was once outlasted by the split's tracker writes, so the worker is held
    # until a timer releases it just after the drain that must wait for it: without that drain
    # the assertion reads [] at once.
    release_busy = threading.Event()

    def busy_worker() -> None:
        time.sleep(0.3)
        release_busy.wait(30)

    board_publication.schedule("a-busy-worker", busy_worker)
    try:
        _split(tracker, body=PARENT_BODY)
        # the publication runs on the process's worker AFTER the action returns: read it once it
        # ran, or a loaded machine reads the list before the worker reached it
        threading.Timer(1.0, release_busy.set).start()
        board_publication.drain()
        assert len(CHILDREN) > 1
        assert published == ["board"]
    finally:
        release_busy.set()


def test_a_board_read_with_no_columns_is_published_as_read_and_empty(tmp_path: Path) -> None:
    """F7 (#689): `columns` None plus a `why` is a board that was read and has nothing on it."""
    sink, clock = Sink(), Clock()
    board_publication.publish_round(
        "demo", read=lambda: {"project": "demo", "columns": None, "cards": None, "board": True,
                              "why": "demo's board has no columns"},
        cadence_seconds=3, sink=sink, state_path=tmp_path / "b.json", clock=clock)
    pub = sink.given[0]
    assert pub.unreadable is False
    body = pub.rows[0].body
    assert body["cards"] == [] and body["columns"] == [] and body["why"]


def test_the_scheduled_activity_publishes_the_board_through_a_sink_that_takes_it(
        local_project, tmp_path, monkeypatch) -> None:
    """F8: the activity the schedule runs, over the shipped store — no reading of its source."""
    import asyncio

    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
    from beeverforge.runtime.temporal.activities import (
        publish_work_history,
        work_history_projects,
    )

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    names = asyncio.run(work_history_projects())
    said = [asyncio.run(publish_work_history(n)) for n in names]
    assert names == ["acme"], said
    rows = SqliteMetricsSink(tmp_path / "metrics.db").publications("acme", "board")
    assert [r["key"] for r in rows] == ["", "board"], said
    assert "board:" in said[0]


# THE PICKUP PATH READS THE LANE, WHICH COUNTS THE ENGINE'S JOBS: this file does not care about the engine
pytestmark = pytest.mark.usefixtures("an_idle_engine_for_pickup")
