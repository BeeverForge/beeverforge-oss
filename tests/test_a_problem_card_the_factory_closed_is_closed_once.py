"""A problem card the factory closed is closed once.

WHAT HAPPENED. A capability failed, the factory opened a card about it, the capability worked again
and the factory closed the card. From then on every check that passed closed the SAME, already
closed card again: one product's card gathered more than forty `closed` rows on its record, each
`delivered` before and after, each with a close, a comment, the requester's loop and a forgotten
snapshot.

WHY. An impediment is found by its title (`impediment._open`), through the tracker's `find_ticket`,
whose contract is the OPEN card with exactly that title. The local row answered the newest card with
the title whatever its state. What remembers the closing is this process alone (`_LAST`), so every
new process — a restart, the panel beside the worker, a command — found the closed card, took it for
open and closed it once more. The same answer swallowed a trouble that came BACK: the closed card
was read as the one already open, and nothing was filed.

THE RULE. An impediment whose card is closed is left alone: no record row, no comment, no telling.
A card opened again for the same cause is closed once more when the cause is solved. A trouble that
comes back after the close is filed.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.lifecycle import record
from beeverforge.ops import impediment
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    _tracker,
    deployment,
)

CAUSE = impediment.PRODUCT_CANNOT_WRITE


@pytest.fixture(autouse=True)
def _a_new_process():
    _restart()
    yield
    _restart()


def _restart() -> None:
    """What this process observed is forgotten, as in a process that starts now."""
    impediment._LAST.clear()
    impediment._FILED.clear()


def _closes(project, ref: str) -> list:
    rows = record.read(record.keyed_sink(), project.name, ref.lstrip("#")).rows
    return [r for r in rows if r.event == "closed"]


def _comments(project, ref: str) -> list[str]:
    return [c.body for c in _tracker(project).comments(ref) or []]


def _filed_and_solved(project) -> str:
    ref = impediment.report(project, CAUSE, "the board answered 500")
    assert ref, "the impediment was not filed"
    assert impediment.resolved(project, CAUSE, "a write landed") is True
    assert len(_closes(project, ref)) == 1
    return ref


# ── the card that is closed is left alone ───────────────────────────────────────────────────────

def test_a_check_that_passes_after_the_close_writes_nothing_on_the_closed_card(deployment):
    ref = _filed_and_solved(deployment)
    said, rows = _comments(deployment, ref), len(record.read(
        record.keyed_sink(), deployment.name, ref.lstrip("#")).rows)

    for _pass in range(3):          # three processes, each with no memory of the close
        _restart()
        assert impediment.resolved(deployment, CAUSE, "a write landed again") is False

    assert len(_closes(deployment, ref)) == 1, "the closed card was closed again"
    assert len(record.read(record.keyed_sink(), deployment.name,
                           ref.lstrip("#")).rows) == rows, "a row was written about it"
    assert _comments(deployment, ref) == said, "the closed card was commented on again"


def test_a_tracker_whose_search_still_answers_the_closed_card_has_it_left_alone(deployment):
    """A HOSTED SEARCH LAGS BEHIND A CLOSE, and an add-on's tracker may read the contract loosely:
    the card found is read by its ref before it is closed, so the second close never happens."""
    ref = _filed_and_solved(deployment)

    class _Lagging:
        """The real tracker, whose search is one close behind."""

        def __init__(self, inner):
            self._inner = inner

        def find_ticket(self, *, title):
            return ref

        def __getattr__(self, name):
            return getattr(self._inner, name)

    _restart()
    lagging = _Lagging(_tracker(deployment))

    assert impediment.resolved(deployment, CAUSE, "again", tracker=lagging) is False
    assert len(_closes(deployment, ref)) == 1


def test_an_impediment_whose_card_cannot_be_read_is_not_filed_a_second_time(deployment):
    """UNREADABLE IS NOT CLOSED: the search found the card and its read failed, so it is still the
    one the trouble is filed under."""
    ref = impediment.report(deployment, CAUSE, "the board answered 500")

    class _Unread:
        def __init__(self, inner):
            self._inner = inner

        def get_ticket(self, _ref):
            raise RuntimeError("429")

        def __getattr__(self, name):
            return getattr(self._inner, name)

    _restart()
    assert impediment.report(deployment, CAUSE, "again", tracker=_Unread(_tracker(deployment))) == ref


# ── a card opened again, and a trouble that comes back ──────────────────────────────────────────

def test_a_card_opened_again_for_the_same_cause_is_closed_once_more(deployment):
    ref = _filed_and_solved(deployment)
    _tracker(deployment).reopen_ticket(ref)

    _restart()
    assert impediment.resolved(deployment, CAUSE, "it works again") is True
    _restart()
    assert impediment.resolved(deployment, CAUSE, "and again") is False

    assert len(_closes(deployment, ref)) == 2
    assert _tracker(deployment).get_ticket(ref).state == "closed"


def test_a_trouble_that_comes_back_after_the_close_is_filed_and_not_read_as_still_open(deployment):
    first = _filed_and_solved(deployment)

    _restart()
    second = impediment.report(deployment, CAUSE, "the board answers 500 again")

    assert second and second != first, "the closed card stood in for the trouble that came back"
    assert _tracker(deployment).get_ticket(second).state == "open"


# ── the row behind it: what `find_ticket` answers ───────────────────────────────────────────────

def test_the_local_tracker_finds_an_open_card_by_its_title_and_never_a_closed_one(deployment):
    """THE PORT'S CONTRACT (`tracker/base.py::find_ticket`): the ref of an OPEN card. Every hosted
    row answers so; the local one answered the newest of any state."""
    tracker = _tracker(deployment)
    old = tracker.create_ticket(title="Export the orders", body="")
    assert tracker.find_ticket(title="Export the orders") == old

    tracker.close_ticket(old, "done")
    assert tracker.find_ticket(title="Export the orders") is None

    kept = tracker.create_ticket(title="Export the orders", body="")
    newer = tracker.create_ticket(title="Export the orders", body="")
    tracker.close_ticket(newer, "a duplicate", delivered=False)
    assert tracker.find_ticket(title="Export the orders") == kept, (
        "the closed, newer card hid the open one")
