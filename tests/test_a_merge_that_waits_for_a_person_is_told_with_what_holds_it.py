"""A stop at a merge a person decides is told with what holds it and the ways out, and `put_aside`
is refused there until the person was asked.

WHAT WAS WRONG. The stop said a merge waited, not what held it: the session polished the change or
set the card aside, and the same hold came back, with nobody asked.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beeverforge.roles.wakes import stops
from tests.a_techlead_session import floor, git_bed  # noqa: F401

NOON = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
QUESTION = {"question": "May this go in as it stands?", "you_would_pick": "Yes.",
            "what_you_found": "The criterion is not run by any test."}


def _told(held_by):
    job = {"issue": "7", "title": "card 7", "status": "running", "state": "awaiting_your_merge",
           "attention": True, "action": {"kind": "merge_wait", "pr_url": "u", "auto": False},
           "verdict": {"held_by": held_by} if held_by else {}}
    [wake], _ = stops([job], [SimpleNamespace(number="7", column="Review", state="open",
                                              title="card 7")], now=NOON, seen={})
    return wake.text


@pytest.mark.parametrize("kind,removes", [
    ("loosened", "given back"), ("not-met", "verified"), ("not-proven", "verified"),
    ("by-hand", "the person decides"), ("risk", "the person decides")])
def test_the_hold_and_what_removes_it_are_in_the_stop(kind, removes):
    text = _told({"kind": kind, "what": ["a rule"], "n": 1, "total": 3})

    assert f"`{kind}`" in text and removes in text
    assert "ask_person" in text and "no check" in text


def test_a_merge_with_no_hold_in_its_row_is_told_as_before():
    assert "What holds the merge" not in _told(None)


def test_the_stop_says_that_a_pass_which_adds_no_check_brings_it_back():
    text = _told({"kind": "not-proven", "what": ["2"], "n": 0, "total": 3})

    assert "brings the same stop back" in text


def _held(floor, held_by):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    floor.jobs[0]["verdict"] = {"held_by": held_by}
    return card


def test_set_aside_at_a_merge_a_person_decides_is_refused_until_they_were_asked(floor):
    card = _held(floor, {"kind": "by-hand", "what": ["1"], "n": 1, "total": 2})

    text, refused = floor.call("put_aside", number=card, why="x", what_is_needed="the decision")

    assert refused and "ask_person" in text and not floor.acts("skip")


def test_set_aside_is_allowed_once_the_person_was_asked(floor, monkeypatch):
    card = _held(floor, {"kind": "by-hand", "what": ["1"], "n": 1, "total": 2})
    monkeypatch.setattr("beeverforge.roles.techlead_tools.limits.rows", lambda d, c=None: [
        {"card": card, "act": "ask_person", "at": "2026-12-18T10:00"}])

    text, refused = floor.call("put_aside", number=card, why="x", what_is_needed="the decision")

    assert not refused, text
    assert floor.acts("skip")


def test_set_aside_is_allowed_where_nothing_holds_the_merge(floor):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)

    text, refused = floor.call("put_aside", number=card, why="x", what_is_needed="the decision")

    assert not refused, text


def test_the_hold_reaches_the_session_through_the_real_wake(monkeypatch, tmp_path):
    """A job row as `gather_jobs` hands it (its `verdict` is the job's own reading, `held_by` in it):
    the stop the session is woken with names the hold."""
    from beeverforge.roles import techlead_session as session

    project = SimpleNamespace(name="acme", language="en", shared_board=False)
    monkeypatch.setattr(session, "home", lambda p: tmp_path)
    monkeypatch.setattr(session, "_beside_the_floor", lambda *a, **k: ([], []))
    monkeypatch.setattr(session, "_a_person_was_asked", lambda *a: False)
    monkeypatch.setattr(session, "_merged_since", lambda *a: False)
    monkeypatch.setattr(session, "_what_waits_for_a_card", lambda p: set())
    monkeypatch.setattr(session, "_pickup_held", lambda *a: None)
    job = {"issue": "7", "title": "card 7", "status": "running", "state": "awaiting_your_merge",
           "attention": True, "action": {"kind": "merge_wait", "pr_url": "u", "auto": False},
           "verdict": {"decision": "approved", "held_by": {"kind": "not-proven", "what": ["2"],
                                                          "n": 1, "total": 3}}}
    card = SimpleNamespace(number="7", column="Review", state="open", title="card 7")

    wake, _times = session.next_stop(project, now=NOON, jobs=[job], cards=[card], stages={})

    assert "What holds the merge: `not-proven`" in wake.text and "ask_person" in wake.text


def test_give_back_is_offered_only_where_a_check_the_project_runs_can_take_what_is_missing():
    text = _told({"kind": "not-proven", "what": ["2"], "n": 0, "total": 3})

    assert "ONLY where a gate the project already has can run that check" in text
    assert "`ask_person`" in text
