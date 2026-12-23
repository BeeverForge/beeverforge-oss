"""A card read while a change of it has not ended says so.

One person asked for 7 days instead of 5. While the Tech Lead wrote it, another asked about the same
card and was told that the change "never reached it": reading the card showed 5 days, and nothing of
a change on its way. AND NEVER THAT IT IS NOT WRITTEN YET: an order ends only once it was told, so the
role that announced a change read on the corrected card that it was still being written (the fifth
independent reading, W1)."""

from datetime import UTC, datetime

import pytest

from beeverforge.roles import outbox
from tests.test_a_change_on_existing_cards_is_acted_on_only_as_it_is_read import (  # noqa: F401
    AGREED,
    ORD,
    _run_order,
    _the_start_check_is_ready,
    cards,
    git_bed,
    handed,
    session,
    w,
    world,
)

HEAD = "## A change on its way"
SINCE = datetime(2026, 12, 22, 22, 58, tzinfo=UTC).timestamp()


def _asked(w, row_id, **order):  # noqa: F811
    outbox.begin_anew(w.project, {"kind": outbox.HANDED, "id": row_id, "since": SINCE,
                                  "order": {**ORD, "id": row_id, **order}})


def _read(w, ref):  # noqa: F811
    from beeverforge.roles.product_tools import read_card

    w.session.wrote("does it say 7 days?", person="carla", conversation="person:carla")
    return read_card(w.session.desk(turn="c1", person="carla", conversation="person:carla"), ref)


@pytest.mark.parametrize("on_the_card", [True, False], ids=["the card", "its requirement"])
def test_a_change_being_written_is_said_with_since_when_and_not_what_it_is(w, on_the_card):  # noqa: F811
    one, other = cards(w, "one", queued=False), cards(w, "other", queued=False)
    assert HEAD not in _read(w, one[0])
    _asked(w, "o1", **({"card": one[0]} if on_the_card else {"requirement": AGREED}))

    read = _read(w, one[0])

    assert f"{HEAD}\n\n1 asked for since 2026-12-22 22:58 UTC" in read, read
    assert "the text above may have it already, or not yet" in read, read
    assert "being written" not in read and ORD["said"] not in read, read
    assert read.index("## Objective") < read.index(HEAD) < read.index("## What it waits for")
    assert (HEAD in _read(w, other[0])) is not on_the_card, "another card's change was told here"


@pytest.mark.parametrize("reads", ["the Tech Lead that writes it", "the role that tells it",
                                   "somebody else, while it is told"])
def test_the_turn_that_writes_or_tells_a_change_is_not_told_it_is_on_its_way(
        w, reads, monkeypatch):  # noqa: F811
    """The whole hand-over, as the worker runs it: its row ends only after the telling."""
    from beeverforge.roles import news
    from beeverforge.roles.product_tools import read_card

    [ref, left] = cards(w, "one", "two", queued=False)
    order = {**ORD, "id": "0a1b2c3d4e5f6071", "requirement": AGREED, "card": ""}
    other = {**order, "id": "1111222233334444"}
    outbox.begin_anew(w.project, {"kind": outbox.HANDED, "id": order["id"], "order": order})
    seen = {}

    def writes_it(_turn, call):
        seen["the Tech Lead that writes it"] = call("look", do="card", number=ref)[0]
        assert not call("correct_card", card=ref, objective="It is kept for 7 days.",
                        criteria=[{"must": "it is kept for 7 days", "proof": "test"}])[1]
        return "Done."

    def tells_it(_project, *, conversation, event_id, facts):
        desk = w.session.desk(turn=event_id, conversation=conversation)
        seen["the role that tells it"] = read_card(desk, ref)
        seen["somebody else, while it is told"] = _read(w, ref)
        seen["the card it did not write"] = _read(w, left)
        assert outbox.get(w.project, order["id"])["state"] == outbox.BEGUN, "the bed: it ended"
        return "It is 7 days now."

    monkeypatch.setattr(news, "write", tells_it)
    _run_order(w, writes_it, order=order)
    assert "7 days" in seen["the role that tells it"], "the bed: the change is not on the card"
    assert "## Objective" in seen[reads] and HEAD not in seen[reads], seen[reads]
    assert HEAD in seen["the card it did not write"], "it may still come to this one"

    outbox.begin_anew(w.project, {"kind": outbox.HANDED, "id": other["id"], "order": other})
    assert HEAD in _read(w, ref), "somebody else's change was left out too"


@pytest.mark.parametrize("ends", [outbox.ENDED, outbox.LET_GO])
def test_one_that_ended_or_was_taken_back_is_not_on_its_way(w, ends):  # noqa: F811
    [ref] = cards(w, "one", queued=False)
    _asked(w, "o1", card=ref)
    _asked(w, "o2", card=ref)
    outbox.move(w.project, "o1", ends, why="x")
    assert f"{HEAD}\n\n1 asked for" in _read(w, ref)
    outbox.move(w.project, "o2", ends, why="x")
    assert HEAD not in _read(w, ref)


def test_the_preparing_of_a_requirement_is_no_change_of_a_card(w):  # noqa: F811
    [ref] = cards(w, "one", queued=False)
    outbox.begin_anew(w.project, {"kind": outbox.BREAKDOWN, "id": "b1", "number": AGREED})
    assert HEAD not in _read(w, ref)


def test_a_record_that_cannot_be_read_is_said_and_the_card_is_read(w, monkeypatch):  # noqa: F811
    [ref] = cards(w, "one", queued=False)
    monkeypatch.setattr(outbox, "rows", lambda *_a, **_k: (_ for _ in ()).throw(OSError("denied")))

    read = _read(w, ref)

    assert f"{HEAD}\n\nWhether one was asked for and has not ended could not be read just now." in read
    assert "## Objective" in read and "denied" not in read
