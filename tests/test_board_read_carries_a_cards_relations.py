"""A board read carries each card's place in its epic, its children and what it waits for (#510).

The board read is the one read a screen gets: it already carries each card's title, column,
labels, requester and areas, and a reader that wanted to know what an epic holds or what a card
waits behind had to ask the tracker again, one card at a time. Each card now carries `parent`,
`children` and `depends_on` — refs only, empty when the card has none — and the product's own
cards still cost the tracker nothing per card.

The rules, on a tracker double and on the platform's own local board:

  · a card with a parent, two children and a cross-repository dependency carries all three;
  · a card with none carries empty values (no parent, no children, no dependencies), never
    omitted keys;
  · a card closed as delivered carries them too;
  · a dependency written in a card's front matter is read from the body the bulk read already
    returned, and only its refs travel;
  · a doubled tracker is asked for its bulk reads and nothing else.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RELATIONS = ("parent", "children", "depends_on")


def _summary(ref: str, body: str = "", **kw):
    from beeverforge.adapters.tracker.base import TicketSummary

    return TicketSummary(ref=ref, title=f"card {ref}", body=body, **kw)


class RelationsTracker:
    def __init__(self, open_cards, closed_cards=()):
        self.open, self.closed = list(open_cards), list(closed_cards)
        self.calls: list[str] = []

    def list_tickets(self, *, state: str = "all", updated_since: str = "", limit: int = 0):
        self.calls.append(f"list_tickets:{state}")
        rows = {"open": self.open, "closed": self.closed, "all": self.open + self.closed}[state]
        return list(rows[:limit] if limit else rows)

    def get_ticket(self, ref: str):
        self.calls.append(f"get_ticket:{ref}")
        raise AssertionError(f"the board read asked the tracker for card {ref}")


class Board:
    def __init__(self, placed: dict[str, str]):
        self.placed = placed

    def columns(self) -> dict[str, str]:
        return dict(self.placed)

    def column_names(self) -> list[str]:
        from beeverforge.adapters.board.columns import column_names

        return list(column_names())

    def pickup_column(self) -> str:
        return "TO-DO"


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().add(Project(
        name="acme", repo_path=str(tmp_path), language="en",
        tracker=ProviderRef(kind="local", repo="acme", options={}),
        forge=ProviderRef(kind="local", repo="acme", options={})))

    made: dict = {}

    def serve(tracker, board) -> None:
        made.update(tracker=tracker, board=board)

    monkeypatch.setattr("beeverforge.adapters.board.build_board",
                        lambda project, token=None, **kw: made["board"])
    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                        lambda project, token=None, **kw: made["tracker"])
    return serve


def _board() -> dict:
    from beeverforge.api.app import board_view

    return board_view("acme")


def test_a_card_carries_its_parent_its_two_children_and_a_cross_repository_dependency(deployment):
    parent = _summary("1", parent="10", children=["2", "3"], depends_on=["acme/api#4"])
    other = _summary("2")
    deployment(RelationsTracker([parent, other]),
               Board({"1": "In progress", "2": "Backlog"}))

    cards = {card["ref"]: card for card in _board()["cards"]}

    assert cards["1"]["parent"] == "10"
    assert cards["1"]["children"] == ["2", "3"]
    assert cards["1"]["depends_on"] == ["acme/api#4"]
    assert cards["2"]["parent"] is None
    assert cards["2"]["children"] == []
    assert cards["2"]["depends_on"] == []
    assert set(RELATIONS) <= set(cards["2"])


def test_a_card_with_no_relations_carries_empty_values_not_omitted_keys(deployment):
    deployment(RelationsTracker([_summary("1")]), Board({"1": "Backlog"}))

    card = _board()["cards"][0]

    assert card["parent"] is None and card["children"] == [] and card["depends_on"] == []


def test_a_card_closed_as_delivered_carries_its_relations_too(deployment):
    delivered = _summary(
        "9", body="## Objective\nx\n", state="closed", state_reason="completed",
        updated_at=datetime.now(UTC).isoformat(), parent="10",
        children=["11", "12"], depends_on=["acme/api#4"])
    deployment(RelationsTracker([], [delivered]), Board({}))

    cards = {card["ref"]: card for card in _board()["cards"]}

    assert cards["9"]["column"] == "Done"
    assert cards["9"]["parent"] == "10"
    assert cards["9"]["children"] == ["11", "12"]
    assert cards["9"]["depends_on"] == ["acme/api#4"]


def test_a_dependency_is_read_from_the_bulk_reads_body_and_only_its_ref_travels(deployment):
    body = ('---\ndepends_on:\n  - "acme/api#4"\n  - "#7 — the list"\n---\n'
            "## Objective\nx\n")
    deployment(RelationsTracker([_summary("1", body=body)]), Board({"1": "Backlog"}))

    card = _board()["cards"][0]

    assert card["depends_on"] == ["acme/api#4", "7"]


def test_the_board_read_asks_the_tracker_nothing_per_card(deployment):
    cards = [_summary(str(n), parent="10" if n == 1 else "",
                      children=["2", "3"] if n == 1 else [],
                      depends_on=["acme/api#4"] if n == 1 else [])
             for n in range(1, 6)]
    tracker = RelationsTracker(cards)
    deployment(tracker, Board({str(n): "Backlog" for n in range(1, 6)}))

    answered = _board()

    assert all(set(RELATIONS) <= set(c) for c in answered["cards"])
    # asked side by side (#948), so in either order
    assert sorted(tracker.calls) == ["list_tickets:closed", "list_tickets:open"]


def test_the_local_board_returns_the_links_and_the_dependency_it_stores(tmp_path, monkeypatch):
    """The platform's own row answers all three: its links are a table and its body is the
    card's own front matter, read in the same bulk read."""
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="local", repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo="local", options={}),
                         forge=ProviderRef(kind="local", repo="local", options={})))
    project = registry.get("local")
    LocalBoardSetup().create(project=project, owner="", title="local", token=None)
    tracker = build_tracker(project)
    parent = tracker.create_ticket(
        title="Epic", body='---\ndepends_on: ["acme/api#4"]\n---\n## Objective\nhold the work\n')
    first = tracker.create_ticket(title="Part one", body="## Objective\none\n")
    second = tracker.create_ticket(title="Part two", body="## Objective\ntwo\n")
    tracker.link_child(parent, first)
    tracker.link_child(parent, second)

    from beeverforge.api.app import board_view
    from beeverforge.contracts.refs import canonical_ref

    parent, first, second = (canonical_ref(r) for r in (parent, first, second))
    cards = {card["ref"]: card for card in board_view("local")["cards"]}

    assert cards[parent]["depends_on"] == ["acme/api#4"]
    assert cards[first]["parent"] == parent
    assert cards[second]["parent"] == parent
    assert sorted(cards[parent]["children"]) == sorted([first, second])


def test_the_api_description_names_the_three_relation_fields():
    import json

    schema = json.loads((ROOT / "docs" / "reference" / "openapi.json").read_text())
    card = schema["components"]["schemas"]["BoardCard"]

    assert set(RELATIONS) <= set(card["properties"]), sorted(card["properties"])
