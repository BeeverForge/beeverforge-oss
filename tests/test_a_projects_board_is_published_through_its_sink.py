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

from datetime import UTC, datetime, timedelta
from pathlib import Path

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


def test_the_pickup_read_is_not_a_full_board_read() -> None:
    import inspect

    from beeverforge.runtime.temporal import activities

    source = inspect.getsource(activities.scan_todo)
    assert "board_publication" not in source and "board_view" not in source


def test_the_door_publishes_the_board_once_after_a_transition(tmp_path: Path) -> None:
    """Every card action goes through `lifecycle.card.transition`; it asks its ports to publish."""
    from beeverforge.lifecycle import card as door
    from beeverforge.lifecycle.table import CardEvent

    calls: list[str] = []

    class Ports:
        name = "demo"

        def publish_board(self) -> None:
            calls.append("published")

        def sink(self):
            return None

        def seen(self, card):
            from beeverforge.lifecycle.ports import Seen
            from beeverforge.lifecycle.table import State
            return Seen(ref=card, state=State.BACKLOG, open=True)

        def asked_in(self, card):
            return ""

        def column(self, *a, **k):
            return "ok"

        place = forget = loops = tell = comment = close = column

    class Project:
        language = None
        name = "demo"

    door.transition(Project(), "#1", CardEvent.PROMOTED, by="a person", ports=Ports())
    assert calls == ["published"]


def test_the_scheduled_round_publishes_the_board_too() -> None:
    import inspect

    from beeverforge.runtime.temporal import activities

    assert "board_publication.publish_project" in inspect.getsource(
        activities.publish_work_history.__wrapped__ if hasattr(
            activities.publish_work_history, "__wrapped__") else activities.publish_work_history)
    assert "board_publication.MODEL" in inspect.getsource(
        getattr(activities.work_history_projects, "__wrapped__", activities.work_history_projects))


def test_a_board_with_no_board_is_not_available_and_not_unreadable(tmp_path: Path) -> None:
    sink, clock = Sink(), Clock()
    board_publication.publish_round(
        "demo", read=lambda: {"project": "demo", "columns": None, "cards": None, "board": False},
        cadence_seconds=3, sink=sink, state_path=tmp_path / "b.json", clock=clock)
    pub = sink.given[0]
    assert pub.unreadable is False and pub.rows == [] and pub.meta == {"available": False}
