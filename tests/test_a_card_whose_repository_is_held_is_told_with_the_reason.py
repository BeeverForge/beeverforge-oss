"""A queued card whose own repository is held by its box proof is told with the reason (#1620)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge import box_prove
from beeverforge.roles import pickup_held, techlead_session
from beeverforge.runtime import card_repo
from beeverforge.techlead import session_stops

PROJECT = SimpleNamespace(name="books", enabled=True)
API, WHY = "acme/books-api", "the last box proof FAILED: its own checks, on untouched main"
#: card → the repository its change is in; "" is the project's own
HOMES = {"7": API, "8": "", "9": API}


@pytest.fixture
def gates(monkeypatch):
    """The gates that were asked, in order: the one of `API` is held, every other is open."""
    asked: list[str] = []

    def reason(project, *, sandbox, repo="", **_):
        asked.append(repo)
        return WHY if repo == API else None

    monkeypatch.setattr(card_repo, "_ref_repo", lambda project, ref: (HOMES.get(ref, ""), ref))
    monkeypatch.setattr(card_repo, "_is_default_repo", lambda project, repo: not repo)
    monkeypatch.setattr(box_prove, "gate_reason", reason)
    return asked


def test_it_is_told_with_the_card_the_repository_and_the_gates_own_reason(gates):
    held = pickup_held.of_the_cards(PROJECT, ["8", "7", "9"])

    assert held is not None and held.by_a_person
    for said in ("#7", API, WHY):
        assert said in held.cause
    assert gates == [API], "one question for the repository, and none for the project's own"


def test_a_card_of_the_projects_own_repository_asks_no_second_gate(gates):
    assert pickup_held.of_the_cards(PROJECT, ["8"]) is None
    assert gates == []


def test_a_repository_whose_box_is_proved_holds_nothing(gates, monkeypatch):
    monkeypatch.setattr(box_prove, "gate_reason", lambda project, **_: None)

    assert pickup_held.of_the_cards(PROJECT, ["7", "9"]) is None


def test_what_cannot_be_read_holds_nothing_and_raises_nothing(monkeypatch):
    def unread(project, ref):
        raise OSError("the board did not answer")

    monkeypatch.setattr(card_repo, "_ref_repo", unread)

    assert pickup_held.of_the_cards(PROJECT, ["7"]) is None


def test_look_and_start_say_it_for_the_card_they_are_about(gates, monkeypatch):
    monkeypatch.setattr(pickup_held, "of", lambda project: None)

    about = session_stops.pickup_held_note(PROJECT, "7")

    assert API in about and WHY in about
    assert session_stops.pickup_held_note(PROJECT, "8") == ""
    assert session_stops.pickup_held_note(PROJECT) == ""


def test_what_holds_the_whole_project_is_said_first(gates, monkeypatch):
    whole = pickup_held.Held("the project is switched off", "a command")
    monkeypatch.setattr(pickup_held, "of", lambda project: whole)

    assert session_stops.pickup_held_note(PROJECT, "7") == f"\n{pickup_held.said(whole)}"
    assert gates == []


def test_the_idle_stop_asks_for_the_cards_that_wait_in_the_queue_only(gates):
    cards = [SimpleNamespace(number="7", column="Done", state="open"),
             SimpleNamespace(number="9", column="TO-DO", state="closed"),
             SimpleNamespace(number="8", column="TO-DO", state="open")]

    assert techlead_session._its_repository_held(PROJECT, cards, None) is None
    assert gates == []

    cards.append(SimpleNamespace(number="9", column="TO-DO", state="open"))
    held = techlead_session._its_repository_held(PROJECT, cards, None)

    assert held is not None and "#9" in held.cause and API in held.cause
