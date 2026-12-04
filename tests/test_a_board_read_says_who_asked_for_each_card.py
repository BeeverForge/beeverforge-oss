"""A board read says who asked for each card (#904).

WHAT WAS MISSING. The board read (`GET /api/v1/board/{project}`) gave each card its `ref`, `column`,
`title`, `labels` and `updated_at`, and the product view's listing (`product_board`) its `ref`,
`title`, `column`, `started` and `opened_by_product`. Who asked for a card was in its text only,
so a consumer that needed it, for a rule such as "whoever asked for a change does not approve its
release", read every card's body one at a time and parsed it again. The bulk read already holds
each body (`TicketSummary.body`), so the requester is read from it, and no call is added.

THE RULES THIS FILE HOLDS, on fakes: a tracker that counts its calls and a board of the platform's
own columns.

  · each card carries `requester` and `requester_forge`, read the way `parse_ticket_body` reads
    them: front matter first, then the labelled line an older card carries;
  · "nobody was recorded" is `null`, never `""`, and a card whose text was not there to read says
    `requester_read: false`, so "could not tell" is not "nobody asked";
  · the cards closed as delivered, in Done, carry the same three fields;
  · the product view's listing carries them too;
  · the board read asks the tracker nothing per card: fifty cards cost the calls five do;
  · the fields travel over HTTP, and the committed API description names them and says they are
    the card's own text, which anybody who can write the card can change.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

#: The three fields this file is about.
WHO = ("requester", "requester_forge", "requester_read")

#: What a card's key reads when a body does not carry it at all.
ABSENT = "<absent>"


def _summary(ref: str, body: str, **kw):
    from beeverforge.adapters.tracker.base import TicketSummary

    return TicketSummary(ref=ref, title=f"card {ref}", body=body, **kw)


def _bodies() -> dict[str, tuple[str, dict]]:
    """Each kind of card a board holds, and who the read must say asked for it."""
    from beeverforge.product.authoring import ticket_body

    return {
        # opened by the core for a person: the front matter names them, both ways
        "1": (ticket_body(described="a monthly report", reported_by="U04ABC", source="chat",
                          requester_forge="octocat", language="en"),
              {"requester": "U04ABC", "requester_forge": "octocat", "requester_read": True}),
        # an older card: the labelled line alone, with the tracker's name in its parenthesis
        "2": ("## Objective\n\nLock the statement\n\n**Pedido por:** U05DEF (hubot)\n",
              {"requester": "U05DEF", "requester_forge": "hubot", "requester_read": True}),
        # written by hand: nobody is named
        "3": ("## Objective\n\nDo it\n",
              {"requester": None, "requester_forge": None, "requester_read": True}),
        # opened by the core when nobody was recorded: its text says so, which is nobody
        "4": (ticket_body(described="a weekly report", reported_by="", source="chat",
                          language="en"),
              {"requester": None, "requester_forge": None, "requester_read": True}),
        # the provider returned no text: who asked cannot be told
        "5": ("", {"requester": None, "requester_forge": None, "requester_read": False}),
    }


class CountingTracker:
    """The tracker port's bulk read over fixed cards, counting every call."""

    def __init__(self, open_cards, closed_cards=()):
        self.open, self.closed = list(open_cards), list(closed_cards)
        self.calls: list[str] = []

    def list_tickets(self, *, state: str = "all", updated_since: str = "", limit: int = 0):
        self.calls.append(f"list_tickets:{state}")
        rows = {"open": self.open, "closed": self.closed, "all": self.open + self.closed}[state]
        return list(rows[:limit] if limit else rows)

    def get_ticket(self, ref: str):
        self.calls.append(f"get_ticket:{ref}")
        raise AssertionError(f"the board read asked the tracker for card {ref} on its own")


class Board:
    """A board of the platform's own columns, placing what it is given."""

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
    """A registered project with a product role, whose board and tracker are the fakes above."""
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().add(Project(
        name="acme", repo_path=str(tmp_path), language="en",
        tracker=ProviderRef(kind="local", repo="acme", options={}),
        product=ProductConfig(docs_repo="acme/docs", admins=["po-admin"])))

    made: dict = {}

    def serve(tracker: CountingTracker, board: Board) -> None:
        made.update(tracker=tracker, board=board)

    monkeypatch.setattr("beeverforge.adapters.board.build_board",
                        lambda project, token=None, **kw: made["board"])
    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                        lambda project, token=None, **kw: made["tracker"])
    return serve


def _open_board(deployment, cards: dict[str, tuple[str, dict]], closed=()):
    tracker = CountingTracker([_summary(ref, body) for ref, (body, _who) in cards.items()],
                              closed)
    deployment(tracker, Board({ref: "Backlog" for ref in cards}))
    return tracker


def _who(card: dict) -> dict:
    return {key: card.get(key, ABSENT) for key in WHO}


def _board() -> dict:
    from beeverforge.api.app import board_view

    return board_view("acme")


def _product_board():
    from beeverforge import actions
    from beeverforge.policy.authz import PRODUCT

    by = actions.Actor(id="ana", display="Ana", via="panel", admin=False,
                       scopes=frozenset({PRODUCT}))
    return asyncio.run(actions.perform("product_board", by=by, project="acme"))


# ── 1. the board read ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ref", ["1", "2", "3", "4", "5"])
def test_each_open_card_on_the_board_says_who_asked_for_it(deployment, ref):
    cards = _bodies()
    _open_board(deployment, cards)

    got = {c["ref"]: c for c in _board()["cards"]}

    assert _who(got[ref]) == cards[ref][1]


def test_a_card_closed_as_delivered_says_who_asked_for_it_too(deployment):
    cards = _bodies()
    body, who = cards["1"]
    delivered = _summary("9", body, state="closed", state_reason="completed",
                         updated_at=datetime.now(UTC).isoformat())
    _open_board(deployment, {"3": cards["3"]}, closed=[delivered])

    got = {c["ref"]: c for c in _board()["cards"]}

    assert got["9"]["column"] == "Done", got
    assert _who(got["9"]) == who


def test_the_board_read_asks_the_tracker_nothing_per_card(deployment):
    body, _who_ = _bodies()["1"]
    few = _open_board(deployment, {str(n): (body, {}) for n in range(1, 6)})
    _board()
    many = _open_board(deployment, {str(n): (body, {}) for n in range(1, 51)})
    answered = _board()

    assert all(c["requester"] == "U04ABC" for c in answered["cards"]), answered["cards"]
    assert many.calls == few.calls == ["list_tickets:open", "list_tickets:closed"], (
        f"five cards cost {few.calls} and fifty {many.calls}: the requester is read from the "
        f"body the bulk read returned, never asked for card by card")


# ── 2. the product view's listing ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ref", ["1", "2", "3", "4", "5"])
def test_the_product_views_listing_says_who_asked_for_each_card(deployment, ref):
    cards = _bodies()
    _open_board(deployment, cards)

    listed = _product_board()

    assert listed.ok, listed.message
    got = {c["ref"]: c for c in listed.data["cards"]}
    assert _who(got[ref]) == cards[ref][1]


def test_the_product_views_listing_asks_the_tracker_nothing_per_card(deployment):
    body, _who_ = _bodies()["1"]
    few = _open_board(deployment, {str(n): (body, {}) for n in range(1, 6)})
    assert _product_board().ok
    many = _open_board(deployment, {str(n): (body, {}) for n in range(1, 51)})
    assert _product_board().ok

    assert not [c for c in many.calls if c.startswith("get_ticket")], many.calls
    assert many.calls == few.calls, (few.calls, many.calls)


# ── 3. the contract ─────────────────────────────────────────────────────────────────────────────

def test_the_fields_travel_over_http(deployment):
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    cards = _bodies()
    _open_board(deployment, cards)

    answer = TestClient(app).get("/api/v1/board/acme")

    assert answer.status_code == 200, answer.text
    got = {c["ref"]: c for c in answer.json()["cards"]}
    assert {ref: _who(card) for ref, card in got.items()} == {
        ref: who for ref, (_body, who) in cards.items()}


def test_the_api_description_names_the_fields_and_whose_text_they_are():
    schema = json.loads((ROOT / "docs" / "reference" / "openapi.json").read_text())
    card = schema["components"]["schemas"]["BoardCard"]

    assert set(WHO) <= set(card["properties"]), sorted(card["properties"])
    said = " ".join(card.get("description", "").split())
    assert "anybody who can write the card" in said, (
        "the description does not say the requester is the card's own text, which anybody who "
        f"can write the card can change: {said!r}")
