"""A queued card whose own repository is held by its box proof is told with the reason (#1620)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beeverforge import box_prove
from beeverforge.roles import pickup_held, techlead_session
from beeverforge.runtime import card_repo
from beeverforge.techlead import session_stops

PROJECT = SimpleNamespace(name="books", enabled=True, language="en", shared_board=False)
API, WHY = "acme/books-api", "the last box proof FAILED: its own checks, on untouched main"
OWN = "the box has never been proven"
#: card → the repository its change is in; "" is the project's own
HOMES = {"7": API, "8": "", "9": API}
NOON = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


@pytest.fixture
def gates(monkeypatch):
    """The gates that were asked, in order, and why each is held ("" the project's own)."""
    asked = SimpleNamespace(of=[], held={API: WHY})

    def reason(project, *, sandbox, repo="", **_):
        asked.of.append(repo)
        return asked.held.get(repo)

    monkeypatch.setattr(card_repo, "_ref_repo", lambda project, ref: (HOMES.get(ref, ""), ref))
    monkeypatch.setattr(card_repo, "_is_default_repo", lambda project, repo: not repo)
    monkeypatch.setattr(box_prove, "gate_reason", reason)
    monkeypatch.setattr(pickup_held, "_the_poller_is_paused", lambda: "")
    return asked


def test_it_is_told_with_the_cards_the_repository_and_the_gates_own_reason(gates):
    held = pickup_held.of_the_cards(PROJECT, ["7", "9"])

    assert held is not None and held.by_a_person
    for said in ("#7", "#9", API, WHY):
        assert said in held.cause
    assert gates.of == [API], "one question for the repository, and none for the project's own"


def test_a_queue_of_the_projects_own_repository_is_answered_as_before(gates):
    gates.held[""] = OWN

    assert pickup_held.of_the_cards(PROJECT, ["8"]) == pickup_held.of(PROJECT)
    assert API not in gates.of


def test_a_card_that_is_free_leaves_the_stop_with_the_tech_lead(gates):
    held = pickup_held.of_the_cards(PROJECT, ["8", "7"])

    assert held is not None and not held.by_a_person
    assert "#7" in held.cause and "#8" not in held.cause
    assert "does not hold the others" in pickup_held.said(held)


def test_a_card_is_never_explained_by_a_gate_that_does_not_hold_it(gates):
    gates.held[""] = OWN

    about = session_stops.pickup_held_note(PROJECT, "7")
    assert WHY in about and API in about and OWN not in about
    both = pickup_held.of_the_cards(PROJECT, ["7", "8"])
    assert both.by_a_person and WHY in both.cause and OWN in both.cause

    gates.held = {"": OWN}
    assert session_stops.pickup_held_note(PROJECT, "7") == ""
    assert OWN in session_stops.pickup_held_note(PROJECT, "8")


def test_what_holds_the_whole_project_is_said_and_no_gate_is_asked(gates, monkeypatch):
    monkeypatch.setattr(pickup_held, "_the_poller_is_paused", lambda: "an upgrade")

    assert "an upgrade" in session_stops.pickup_held_note(PROJECT, "7")
    assert gates.of == []


def test_a_card_or_a_gate_that_cannot_be_read_is_not_called_held(gates, monkeypatch):
    def unread(project, ref):
        if ref == "8":
            raise OSError("the board did not answer")
        return HOMES[ref], ref

    monkeypatch.setattr(card_repo, "_ref_repo", unread)
    held = pickup_held.of_the_cards(PROJECT, ["7", "8"])
    assert held is not None and not held.by_a_person

    def broken(project, **_):
        raise OSError("the daemon did not answer")

    monkeypatch.setattr(box_prove, "gate_reason", broken)
    assert pickup_held.of_the_cards(PROJECT, ["7"]) is None


def _the_idle_stop(monkeypatch, tmp_path, *numbers: str, waits=(), closed=()):
    """What the tech lead is told, through the real `next_stop`, and what goes to people instead."""
    monkeypatch.setattr(techlead_session, "home", lambda p: tmp_path)
    monkeypatch.setattr(techlead_session, "_beside_the_floor", lambda *a, **k: ([], []))
    monkeypatch.setattr(techlead_session, "_what_waits_for_a_card", lambda p: set(waits))
    given = []
    monkeypatch.setattr(techlead_session, "_hand_over",
                        lambda project, at_home, stop, row: given.append(stop))
    cards = [SimpleNamespace(number=n, column="TO-DO", title=f"card {n}",
                             state="closed" if n in closed else "open") for n in numbers]
    told = None
    for minutes in (0, 60):
        told = techlead_session.next_stop(PROJECT, now=NOON + timedelta(minutes=minutes), jobs=[],
                                          cards=cards, stages=None)
    return told, given


def test_the_idle_stop_of_a_mixed_queue_is_told_with_the_hold_as_one_fact(
        gates, monkeypatch, tmp_path):
    told, given = _the_idle_stop(monkeypatch, tmp_path, "8", "7")

    assert told is not None and not given
    assert "Nothing has been built" in told[0].text and API in told[0].text and WHY in told[0].text


@pytest.mark.parametrize("numbers, waits, closed", [
    (("7", "9"), (), ()), (("7", "8"), ("8",), ()), (("7", "8"), (), ("8",))])
def test_the_idle_stop_of_a_queue_that_is_all_held_goes_to_people_with_the_reason(
        gates, monkeypatch, tmp_path, numbers, waits, closed):
    told, given = _the_idle_stop(monkeypatch, tmp_path, *numbers, waits=waits, closed=closed)

    assert told is None and given
    assert "#7" in given[0].held and API in given[0].held and WHY in given[0].held
