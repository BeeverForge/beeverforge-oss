# ruff: noqa: F811,F401
"""Whoever asked for something is told when the whole request is withdrawn, or replaced, by somebody
else.

WHAT HAPPENED (the thirteenth hard conversation, 2026-12-23). One person withdrew what another had
asked for. The one who had asked was told of each step that it had been closed, never that the
request was gone, and was asked four times in four whether to ask for the first step again.
"""

from dataclasses import replace
from itertools import count

import pytest

from beeverforge.lifecycle.started import record_start
from beeverforge.memory import store
from beeverforge.memory.ledger import CANCELLED, DELIVERY, open_loop
from beeverforge.product import events
from beeverforge.product.authoring import WriteResult
from beeverforge.product.module import ProductModule
from beeverforge.roles import news, outbox, places
from tests.a_product_session import OUTSIDER as BRUNO
from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import (
    ADMIN,
    ROOM,
    column_of,
    existing,
    git_bed,
    session,
    world,
)

HERS, HIS = f"person:{ADMIN}", f"person:{BRUNO}"
GONE = "was withdrawn, all of it: nothing more of it will be built."


@pytest.fixture(autouse=True)
def told(monkeypatch):
    """What the product role was handed, and where."""
    given = []
    monkeypatch.setattr(news, "write", lambda project, *, conversation, event_id, facts: (
        given.append((conversation, news.said_to_it(facts, now="now"))), "told.")[1])
    monkeypatch.setattr(events, "_tell", lambda *_a, **_k: True)
    monkeypatch.setattr(events, "_meanwhile", lambda run: run())
    return given


def _kept(world, where: str) -> str:
    """What waits for that person's next message."""
    return news.untold(places.home(world.project, where))


MINUTE = count(10)


def _asked_for(world, where: str) -> None:
    """A promise of requirement 1 made there, and over since: its card was closed."""
    asked = open_loop(DELIVERY, "1", owner="product", ts=f"2026-12-23T08:{next(MINUTE)}:00+00:00",
                      context={"conversation": where, "issues": ["#7"]})
    store.write(world.project.name, [asked, replace(asked, state="closed", outcome=CANCELLED)])


def _withdrawn(world, *, by: str = ADMIN, said_in: str = "") -> None:
    done = ProductModule(world.project, via="api").drop(1, actor=by, reason="x", said_in=said_in)
    assert done.ok, done.detail


def test_whoever_asked_is_told_that_the_whole_request_is_gone_and_never_by_whom(world, told):
    _asked_for(world, HIS)
    _withdrawn(world, said_in=HERS)
    [(where, said)] = told
    assert where == HIS and "What was asked for here, “Seed” (REQ-0001), " + GONE in said
    assert ADMIN not in said and not _kept(world, HIS)


def test_whoever_withdrew_it_waits_for_no_telling_and_a_restart_loses_none(world, told,
                                                                           monkeypatch):
    later = []
    monkeypatch.setattr(events, "_meanwhile", later.append)
    _asked_for(world, HIS)
    _withdrawn(world)
    assert not told and GONE in _kept(world, HIS), "a restart now, and they hear it all the same"
    later[0]()
    assert len(told) == 1 and not _kept(world, HIS)


def test_what_the_conversation_does_not_take_is_told_with_their_next_message(world, told,
                                                                             monkeypatch):
    monkeypatch.setattr(events, "_tell", lambda *_a, **_k: False)
    _asked_for(world, HIS)
    _withdrawn(world)
    assert GONE in _kept(world, HIS)


def test_it_is_told_beside_the_act_and_not_in_it(monkeypatch):
    monkeypatch.undo()
    import threading

    ran, go = threading.Event(), threading.Event()
    events._meanwhile(lambda: (go.wait(5), ran.set()))
    assert not ran.is_set()
    go.set()
    assert ran.wait(5)


def test_it_is_told_once_and_not_to_whoever_did_it_nor_where_it_was_said(world, told):
    for where in (HERS, HERS + "~later", ROOM, HIS):
        _asked_for(world, where)
    _withdrawn(world, said_in=ROOM)
    assert [where for where, _said in told] == [HIS]
    events.requirement_gone(world.project, 1, by=ADMIN, said_in=ROOM)
    assert len(told) == 1


def test_the_yes_of_the_conversation_reaches_it_with_where_it_was_said(world, told):
    from beeverforge.product import confirm

    _asked_for(world, ROOM)
    _asked_for(world, HIS)
    entry = {"kind": "drop", "number": 1, "reason": "x", "conversation": ROOM}
    module = ProductModule(world.project, via="api")
    confirm._confirm_drop(world.project, entry, module=module, user=ADMIN, lang="en")
    assert [where for where, _said in told] == [HIS]


@pytest.mark.parametrize("row", [
    {"kind": outbox.BREAKDOWN, "id": "b1", "number": 1, "conversation": HIS},
    {"kind": outbox.HANDED, "id": "h1", "order": {"requirement": "1", "asked_in": HIS}},
])
def test_what_was_handed_to_the_tech_lead_counts_as_asked(world, told, row):
    outbox._write(world.project, {**row, "state": outbox.ENDED, "since": 1.0})
    outbox._write(world.project, {**row, "id": "other", "number": 2, "conversation": ROOM,
                                  "order": {"requirement": "2", "asked_in": ROOM},
                                  "state": outbox.ENDED, "since": 1.0})
    _withdrawn(world)
    assert [where for where, _said in told] == [HIS]


def test_one_that_was_replaced_says_what_carries_it_now(world, told, monkeypatch):
    _asked_for(world, HIS)
    monkeypatch.setattr(ProductModule, "_checked_write",
                        lambda self, **_k: WriteResult(ok=True, ref="REQ-0001"))
    real = ProductModule.context

    def replaced(self, **given):
        found = real(self, **given)
        one = found.corpus.by_number(1)
        object.__setattr__(one, "status", "superseded")
        object.__setattr__(one, "superseded_by", 9)
        return found

    monkeypatch.setattr(ProductModule, "context", replaced)
    assert ProductModule(world.project, via="api").supersede(1, by=9, actor=ADMIN).ok
    [(where, said)] = told
    assert where == HIS and "was replaced by REQ-0009, which carries it from now on." in said


def test_a_step_closed_after_it_says_that_the_request_is_gone_too(world, told):
    [ref] = existing(world, n=1)
    told.clear()
    events.card_moved(world.project, card=ref, notice="will_not_be_built", conversation=HIS, event_id="1")
    assert "The whole request it was a step of" not in told[-1][1], "it stands"
    _withdrawn(world)
    events.card_moved(world.project, card=ref, notice="will_not_be_built", conversation=HIS, event_id="2")
    assert "The whole request it was a step of, “Seed” (REQ-0001), " + GONE in told[-1][1]


def test_a_card_that_cannot_be_read_is_told_all_the_same(world, told, monkeypatch, caplog):
    def down(*_a):
        raise RuntimeError("the board is away")

    monkeypatch.setattr(ProductModule, "read_unwatched", down)
    events.card_moved(world.project, card="7", notice="will_not_be_built", conversation=HIS, event_id="1")
    assert told and "BEEVERFORGE_REQUIREMENT_OF_A_CARD_UNREAD" in caplog.text


def test_a_ledger_that_does_not_answer_leaves_the_withdrawal_written(world, told, monkeypatch,
                                                                     caplog):
    monkeypatch.setattr(events, "_asked_for_in",
                        lambda *_a: (_ for _ in ()).throw(OSError("away")))
    _withdrawn(world)
    assert "BEEVERFORGE_REQUIREMENT_GONE_NOT_TOLD" in caplog.text and not told


def test_a_product_whose_role_is_no_session_is_told_as_before(world, told, monkeypatch):
    monkeypatch.setattr(events, "_a_session_tells", lambda _p: False)
    monkeypatch.setattr(events, "_tell", lambda *_a, **given: told.append(given) or True)
    _asked_for(world, HIS)
    _withdrawn(world)
    assert not told and events._and_its_requirement(world.project, "7") == ""


def test_a_requirement_in_force_is_told_to_nobody(world, told):
    _asked_for(world, HIS)
    assert events.requirement_gone(world.project, 1) == 0 and not told


def test_a_card_whose_job_has_begun_is_not_closed_though_the_board_still_shows_it_queued(world,
                                                                                         told):
    """The start is on the card's record about a minute before the board's column shows it."""
    begun, waiting = existing(world)
    assert column_of(world, begun) == column_of(world, waiting)
    assert record_start(world.project, begun, by="the factory")
    done = ProductModule(world.project, via="api").drop(1, actor=ADMIN, reason="x")
    assert done.ok and f"Already begun, and going on to its delivery: #{begun}." in done.also
    is_open = {str(t.number).lstrip("#"): t.state for t in world.session.board()}
    assert (is_open[begun], is_open[waiting]) == ("open", "closed")


def test_a_card_whose_start_cannot_be_read_is_left_for_a_person_to_close(world, told, monkeypatch):
    def unread(*_a, **_k):
        raise RuntimeError("the store does not answer")

    one, two = existing(world)
    monkeypatch.setattr("beeverforge.lifecycle.a_job_began", unread)
    done = ProductModule(world.project, via="api").drop(1, actor=ADMIN, reason="x")
    assert done.ok and f"#{one}, #{two} could not be closed" in done.also
