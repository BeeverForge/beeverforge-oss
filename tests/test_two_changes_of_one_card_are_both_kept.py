# ruff: noqa: F811,F401
"""Two changes of one card, asked in the same minute, are both on it.

WHAT HAPPENED (the eleventh hard conversation, 2026-12-23). One person asked that the card say
"Address copied"; another, that the button show only on bookings that have not ended. Each change
was written by a turn of the Tech Lead of its own, from the card as that turn had read it, and the
criteria are written whole: the second took the first off the card, four seconds after its person
had been told that it was there. Three cards of seven."""

import threading

import pytest

from beeverforge.roles import techlead_tools
from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import (
    ADMIN,
    AGREED,
    CHANGE,
    _run_order,
    _the_start_check_is_ready,
    body_of,
    call,
    existing,
    git_bed,
    session,
    world,
)

FIVE = {"must": "5 suggestions are shown", "proof": "test"}
COPIED = {"must": "it says Address copied", "proof": "test"}
ENDED = {"must": "a booking that ended has no button", "proof": "test"}
MINE, THEIRS = {**CHANGE, "id": "aaaa000011112222"}, {**CHANGE, "id": "bbbb000011112222"}


def _reads(call, ref) -> str:
    return call("look", do="card", number=ref)[0]


def _keeps(call, ref, *criteria, **parts) -> tuple[str, bool]:
    return call("correct_card", card=ref, criteria=list(criteria), **parts)


def test_the_second_is_refused_given_the_card_as_it_is_and_both_stay(world):
    [ref] = existing(world, n=1)
    seen = {}

    def theirs(_turn, call):
        _reads(call, ref)
        assert not _keeps(call, ref, FIVE, COPIED)[1]
        return "Done."

    def mine(_turn, call):
        _reads(call, ref)
        _run_order(world, theirs, order=THEIRS)         # …written while this turn was thinking
        before = body_of(world, ref)
        seen["said"], seen["refused"] = _keeps(call, ref, FIVE, ENDED)
        assert body_of(world, ref) == before, "it was refused, and something was written"
        again, refused = _keeps(call, ref, FIVE, COPIED, ENDED)
        assert not refused, again
        return "Done."

    _run_order(world, mine, order=MINE)

    assert seen["refused"] and "something was written on it since" in seen["said"], seen
    assert COPIED["must"] in seen["said"], "it was not given the card as it is now"
    body = body_of(world, ref)
    assert COPIED["must"] in body and ENDED["must"] in body and FIVE["must"] in body, body


def test_a_card_nobody_read_in_this_turn_is_not_written(world):
    [ref] = existing(world, n=1)
    seen = []

    def blind(_turn, call):
        seen.append(_keeps(call, ref, ENDED))
        seen.append(_keeps(call, ref, FIVE, ENDED))
        return "Done."

    _run_order(world, blind, order=MINE)

    (first, refused), (_then, again) = seen
    assert refused and "had not read" in first and "something was written" not in first, first
    assert "- [ ] 5 suggestions are shown" in first and not again, first


def test_what_a_turn_wrote_itself_it_has_read(world):
    [ref] = existing(world, n=1)

    def twice(_turn, call):
        _reads(call, ref)
        assert not _keeps(call, ref, FIVE, COPIED)[1]
        said, refused = _keeps(call, ref, FIVE, COPIED, ENDED, title="Suggest titles, copied")
        assert not refused, said
        assert not call("correct_card", card=ref, objective="Show the last 5.")[1]
        return "Done."

    _run_order(world, twice, order=MINE)
    assert ENDED["must"] in body_of(world, ref)


def test_two_that_write_in_the_same_instant_are_one_after_the_other(world, monkeypatch):
    """Both have read the same card, and the second comes while the first is still writing."""
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.roles.tool import Refused

    [ref] = existing(world, n=1)
    desks = [world.session.desk(turn=t, conversation=t) for t in ("t1", "t2")]
    for desk in desks:
        techlead_tools.product.read_card(desk, ref)
    card = next(t for t in techlead_tools.product._board(desks[0]) if str(t.number) == ref)
    writing, go, ended = threading.Event(), threading.Event(), {}
    really = LocalTracker.update_body_over

    def slowly(self, *args, **over):
        writing.set()
        go.wait(10)
        return really(self, *args, **over)

    monkeypatch.setattr(LocalTracker, "update_body_over", slowly)

    def write(n, desk, *criteria):
        try:
            techlead_tools._corrected(desk, card, "", "", "", list(criteria), None)
            ended[n] = "written"
        except Refused as no:
            ended[n] = str(no)

    first = threading.Thread(target=write, args=(1, desks[0], FIVE, COPIED))
    second = threading.Thread(target=write, args=(2, desks[1], FIVE, ENDED))
    first.start()
    assert writing.wait(10)
    second.start()
    second.join(1)
    assert second.is_alive(), f"it did not wait for the one that was writing: {ended}"
    go.set()
    first.join(20)
    second.join(20)

    assert ended[1] == "written" and "something was written on it since" in ended[2], ended
    assert COPIED["must"] in body_of(world, ref) and ENDED["must"] not in body_of(world, ref)


def test_what_another_turn_of_the_same_place_read_is_not_read(world):
    """The Tech Lead's own session keeps one place for all its turns: what it read an hour ago may
    not be in front of it any more."""
    from beeverforge.roles.tool import Refused

    [ref] = existing(world, n=1)
    earlier, now = (world.session.desk(turn=t, conversation="t") for t in ("t1", "t2"))
    assert earlier.home == now.home, "the bed: one place"
    techlead_tools.product.read_card(earlier, ref)
    card = next(t for t in techlead_tools.product._board(now) if str(t.number) == ref)
    with pytest.raises(Refused, match="had not read"):
        techlead_tools._corrected(now, card, "", "Show the last 3.", "", None, None)


@pytest.mark.parametrize("cards", [1, 2])
def test_a_card_that_could_not_be_read_after_its_write_is_told_as_written(world, monkeypatch, cards):
    """The board fails once, just after the change landed: told as refused, the person would hear
    that the card still says what it said."""
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.product.module import ProductModule

    refs = existing(world, n=cards)
    really, read, told = LocalTracker.update_body, ProductModule._read_board, {}

    def then_fails(self, *args):
        done = really(self, *args)
        monkeypatch.setattr(LocalTracker, "update_body", really)
        monkeypatch.setattr(ProductModule, "_read_board", lambda *_a, **_k: (
            monkeypatch.setattr(ProductModule, "_read_board", read), ([], "gateway timeout"))[1])
        return done

    monkeypatch.setattr(LocalTracker, "update_body", then_fails)

    def plan(_turn, call):
        for ref in refs:
            _reads(call, ref)
            told[ref] = _keeps(call, ref, FIVE, COPIED)
        return "Done."

    [*rows] = _run_order(world, plan, order=MINE)

    assert not any(refused for _said, refused in told.values()), told
    assert all(COPIED["must"] in body_of(world, ref) for ref in refs)
    assert sorted(r["ref"].lstrip("#") for r in rows if r["ok"]) == sorted(refs), rows
