# ruff: noqa: F811,F401
"""A card says who asked each change of it, what it said before and what it says now, and whoever
asked for what a later request took off it is told.

WHAT HAPPENED (the twelfth hard conversation, 2026-12-23). Ana and Omar changed different things
on one card. The note each change left was the same sentence, with nobody in it, so the product role
found on the card a change the person in front of it had not asked for, called it a mistake and
offered to undo it: they said yes, and the other's request was gone with nobody told. Four cards of
six. Of two opposite orders, 60 days and 90, the later stood and neither person heard of the other.
"""

from datetime import timedelta

import pytest

from beeverforge.product import card_changes, events
from beeverforge.roles import news, open_questions, places, techlead_tools
from beeverforge.roles.desk import Desk
from beeverforge.roles.factory_turn import CannotBeAsked
from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import (
    ADMIN,
    CHANGE,
    ROOM,
    _run_order,
    _the_start_check_is_ready,
    body_of,
    call,
    existing,
    git_bed,
    notes_on,
    session,
    world,
)
from tests.test_a_question_asked_before_a_correction_says_so import _asked

FIVE = {"must": "5 suggestions are shown", "proof": "test"}
SIXTY = {"must": "it goes 60 days ahead", "proof": "test"}
NINETY = {"must": "it goes 90 days ahead", "proof": "test"}
GREY = {"must": "a booking with no colour is grey", "proof": "test"}
BRUNO, HIS_ROOM = "bruno", "panel:bruno"
MINE = {**CHANGE, "id": "aaaa000011112222", "actor": ADMIN, "asked_in": ROOM}
HIS = {**CHANGE, "id": "bbbb000011112222", "actor": BRUNO, "by": BRUNO, "asked_in": HIS_ROOM}


@pytest.fixture
def heard(world, monkeypatch):
    """Every turn the product role is given to tell something: (conversation, what it is told of)."""
    got = []

    def write(project, *, conversation, event_id, facts):
        got.append((conversation, f"{facts.asked} {facts.needs}"))
        return "Told."

    monkeypatch.setattr(news, "write", write)
    monkeypatch.setattr(events, "_tell", lambda *_a, **_k: True)
    monkeypatch.setattr("beeverforge.product.module.may_act", lambda *_a, **_k: True)
    return got


def _change(world, order, ref, *criteria, **parts):
    def plan(_turn, call):
        call("look", do="card", number=ref)
        said, refused = call("correct_card", card=ref, criteria=list(criteria), **parts)
        assert not refused, said
        return "Done."

    asked = {"requester": order["actor"], "actor": order["actor"],
             "conversation": order["asked_in"], "room": order["asked_in"]}
    return _run_order(world, plan, order=order, **asked)


def _on(heard, conversation) -> list[str]:
    return [said for where, said in heard if where == conversation]


def test_the_card_says_who_asked_what_it_said_before_and_what_it_says_now(world, heard):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    _change(world, HIS, ref, SIXTY, GREY)
    first, second = notes_on(world, ref).split("Corrected at the request of ")[1:]
    assert first.startswith(f"{ADMIN}.") and second.startswith(f"{BRUNO}.")
    before, now = first.split("It says now:")
    assert "It said before:" in before and "- 5 suggestions are shown" in before
    assert "- it goes 60 days ahead" in now
    assert "It said before:" not in second, "he took nothing off it"
    assert "- a booking with no colour is grey" in second and "60 days" not in second


def test_what_somebody_else_changed_is_told_as_asked_and_nobody_is_told_theirs_went(world, heard):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, FIVE, SIXTY)
    _change(world, HIS, ref, FIVE, SIXTY, GREY)
    assert len(_on(heard, ROOM)) == 1, "nothing she asked for went"
    [his] = _on(heard, HIS_ROOM)
    assert "It says now: “a booking with no colour is grey”." in his
    assert "Somebody else asked for another change of it, and it stands. " \
           "It says now: “it goes 60 days ahead”." in his
    assert "conversation of their own" not in his and "UTC" not in his, "ADR-0060, 5: no when"
    assert ADMIN not in his.replace("dashboard", ""), "nobody is named in another's conversation"
    assert "had been asked by somebody else" not in his


def test_of_two_opposite_orders_both_people_hear(world, heard):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    _change(world, HIS, ref, NINETY)
    assert "90 days" in body_of(world, ref) and "60 days" not in body_of(world, ref)
    hers = _on(heard, ROOM)
    assert len(hers) == 2 and "It says now: “it goes 60 days ahead”." in hers[0]
    assert "was written on it, and was changed since by a request of somebody else" in hers[1]
    assert "It said: “it goes 60 days ahead”. It says now: “it goes 90 days ahead”." in hers[1]
    assert BRUNO not in hers[1]
    [his] = _on(heard, HIS_ROOM)
    assert "It said: “it goes 60 days ahead”. It says now: “it goes 90 days ahead”." in his
    assert "What it said before had been asked by somebody else" in his
    assert "asked for another change" not in his, "hers does not stand"


def test_only_whoever_asked_what_went_is_told_and_once(world, heard):
    [ref] = existing(world, n=1)
    third = {**HIS, "id": "cccc000011112222", "actor": "carla", "by": "carla",
             "asked_in": "panel:carla"}
    _change(world, MINE, ref, SIXTY)
    _change(world, HIS, ref, NINETY)
    _change(world, third, ref, GREY)
    assert len(_on(heard, ROOM)) == 2, "hers had gone before"
    assert len(_on(heard, HIS_ROOM)) == 2
    card_changes.tell_whose_went(world.project, ref, third["id"])
    assert len(_on(heard, HIS_ROOM)) == 2, "told already"


def test_an_order_that_writes_a_card_twice_is_judged_by_what_it_came_to(world, heard):
    """The Tech Lead left her line out, read what the card said then, and put it back: she was told
    that her text was gone, with the card saying it."""
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, FIVE, SIXTY)

    def plan(_turn, call):
        call("look", do="card", number=ref)
        assert not call("correct_card", card=ref, criteria=[FIVE, GREY])[1]
        assert not call("correct_card", card=ref, criteria=[FIVE, SIXTY, GREY])[1]
        return "Done."

    _run_order(world, plan, order=HIS, requester=BRUNO, actor=BRUNO, conversation=HIS_ROOM,
               room=HIS_ROOM)
    assert "60 days" in body_of(world, ref)
    assert len(_on(heard, ROOM)) == 1, "nothing of hers went"
    [his] = _on(heard, HIS_ROOM)
    assert "had been asked by somebody else" not in his and "It said:" not in his


def test_an_order_is_not_told_for_what_somebody_else_took_off_after_it(world, heard):
    """It put her line back; then it was taken off by hand. That was not his request."""
    from beeverforge.product.module import ProductModule

    [ref] = existing(world, n=1)
    _change(world, MINE, ref, FIVE, SIXTY)

    def plan(_turn, call):
        call("look", do="card", number=ref)
        assert not call("correct_card", card=ref, criteria=[FIVE, GREY])[1]
        assert not call("correct_card", card=ref, criteria=[FIVE, SIXTY, GREY])[1]
        tracker = ProductModule(world.project, via="api")._tracker()
        body = tracker.get_ticket(ref).raw
        tracker.update_body(ref, body.replace("60 days", "a week"))
        return "Done."

    _run_order(world, plan, order=HIS, requester=BRUNO, actor=BRUNO, conversation=HIS_ROOM,
               room=HIS_ROOM)
    assert "60 days" not in body_of(world, ref)
    assert not [said for said in _on(heard, ROOM) if "a request of somebody else" in said]


FIRST, THEN = "2026-12-23 08:41:11+00:00", "2026-12-23 08:41:14+00:00"


def test_who_asked_first_is_told_by_when_they_asked_and_not_by_what_was_written_last(world, heard):
    """She asked three seconds before him and hers was written after his: both were told that hers
    was asked last."""
    [ref] = existing(world, n=1)
    _change(world, {**HIS, "asked_at": THEN}, ref, NINETY)
    assert "Asked at 2026-12-23 08:41:14 UTC." in notes_on(world, ref)
    _change(world, {**MINE, "asked_at": FIRST}, ref, SIXTY)

    hers, his = _on(heard, ROOM)[0], _on(heard, HIS_ROOM)[1]
    assert "had been asked by somebody else, after this person asked: this one was written last " \
           "all the same." in hers
    assert "changed since by a request of somebody else, asked BEFORE this one and written after " \
           "it" in his


def test_who_asked_last_is_told_so_too(world, heard):
    [ref] = existing(world, n=1)
    _change(world, {**MINE, "asked_at": FIRST}, ref, SIXTY)
    _change(world, {**HIS, "asked_at": THEN}, ref, NINETY)
    hers, his = _on(heard, ROOM)[1], _on(heard, HIS_ROOM)[0]
    assert "had been asked by somebody else, before this person asked." in his
    assert "changed since by a request of somebody else, asked after this one" in hers


def _untold(world) -> str:
    return news.untold(places.home(world.project, ROOM))


@pytest.mark.parametrize("turns", [("m1", "m1"), ("m1", "m2")])
def test_what_the_tech_lead_put_back_is_not_told_as_gone(world, heard, turns):
    """In the same turn or in its next one: her line is on the card when she writes again."""
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    first, then = (_the_tech_leads_own(world, turn) for turn in turns)
    _by_the_tech_lead(first, ref, GREY)
    assert "it goes 60 days ahead" in _untold(world)
    _by_the_tech_lead(then, ref, SIXTY, GREY)
    assert _untold(world) == ""


def test_one_whose_text_was_taken_off_put_back_and_taken_off_is_told(world, heard):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)

    def plan(_turn, call):
        call("look", do="card", number=ref)
        for criteria in ([NINETY], [SIXTY], [GREY]):
            said, refused = call("correct_card", card=ref, criteria=criteria)
            assert not refused, said
        return "Done."

    _run_order(world, plan, order=HIS, requester=BRUNO, actor=BRUNO, conversation=HIS_ROOM,
               room=HIS_ROOM)
    [_done, theirs] = _on(heard, ROOM)
    assert "it goes 60 days ahead" in theirs and "a request of somebody else" in theirs


class _Reads:
    """A tracker whose single read of a card is `read`."""

    def __init__(self, inner, read):
        self.inner, self.get_ticket = inner, read

    def __getattr__(self, name):
        return getattr(self.inner, name)


def _reading(monkeypatch, read) -> None:
    from beeverforge.product.module import ProductModule, _WatchedWrites

    real = ProductModule._tracker
    monkeypatch.setattr(ProductModule, "_tracker", lambda self: _WatchedWrites(
        _Reads(real(self), read), self._write_outcome))


def test_a_board_that_answers_late_does_not_take_back_what_was_just_written(
        world, heard, monkeypatch):
    from types import SimpleNamespace

    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    old = SimpleNamespace(title=world.session.board()[-1].title, raw=body_of(world, ref))
    _change(world, HIS, ref, NINETY)
    _reading(monkeypatch, lambda _ref: old)
    now = card_changes._as_it_is_now(world.project, ref)
    assert any("90 days" in line for _part, line in now)
    assert not any("60 days" in line for _part, line in now)
    monkeypatch.setattr(card_changes, "JUST_WRITTEN", card_changes.JUST_WRITTEN * 0)
    assert any("60 days" in line for _part, line in card_changes._as_it_is_now(world.project, ref))


def test_a_hand_that_puts_a_line_back_in_the_same_minute_is_no_late_answer(world, heard,
                                                                          monkeypatch):
    from types import SimpleNamespace

    [ref] = existing(world, n=1)
    first = body_of(world, ref)
    _change(world, MINE, ref, SIXTY)
    by_hand = first.replace("- [ ] 5 suggestions are shown",
                            "- [ ] 5 suggestions are shown\n- [ ] by hand")
    assert by_hand != first
    _reading(monkeypatch, lambda _ref: SimpleNamespace(
        title=world.session.board()[-1].title, raw=by_hand))
    said = " ".join(line for _part, line in card_changes._as_it_is_now(world.project, ref))
    assert "by hand" in said and "5 suggestions" in said and "60 days" not in said


def test_a_read_that_fails_files_nothing_on_the_board(world, heard, monkeypatch):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    before = [t.number for t in world.session.board()]

    def broken(_ref):
        raise RuntimeError("503 from the board")

    _reading(monkeypatch, broken)
    assert any("60 days" in line for _part, line in card_changes._as_it_is_now(world.project, ref))
    assert [t.number for t in world.session.board()] == before


def test_who_was_told_the_second_time_is_not_told_again(world, heard, monkeypatch):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    monkeypatch.setattr(events, "_tell", lambda *_a, **_k: False)
    _change(world, HIS, ref, NINETY)
    assert "it goes 60 days ahead" in _untold(world)
    monkeypatch.setattr(events, "_tell", lambda *_a, **_k: True)
    assert card_changes.tell_whose_went(world.project, ref, HIS["id"]) == 1
    assert _untold(world) == ""


def test_who_asked_on_both_sides_of_it_is_told_neither(world, heard):
    """What went was asked in two messages, one before the other person's and one after it: no one
    word is true of both."""
    [ref] = existing(world, n=1)
    _change(world, {**HIS, "asked_at": FIRST}, ref, NINETY)
    _change(world, {**HIS, "id": "eeee000011112222", "asked_at": "2026-12-23 08:41:20+00:00"},
            ref, NINETY, GREY)
    _change(world, {**MINE, "asked_at": THEN}, ref, SIXTY)
    his, hers = _on(heard, HIS_ROOM)[-1], _on(heard, ROOM)[0]
    assert "it goes 90 days ahead" in his and "a booking with no colour is grey" in his
    assert "by a request of somebody else. It said" in his
    assert "had been asked by somebody else." in hers


def test_another_change_that_stands_says_which_was_asked_first(world, heard):
    [ref] = existing(world, n=1)
    _change(world, {**MINE, "asked_at": THEN}, ref, SIXTY)
    _change(world, {**HIS, "asked_at": FIRST}, ref, SIXTY, GREY)
    assert "Somebody else asked for another change of it, after this person asked, and it " \
           "stands." in _on(heard, HIS_ROOM)[0]


def test_the_tech_lead_is_told_which_of_the_two_was_asked_first(world, heard):
    [ref] = existing(world, n=1)
    turns, answers = [], []

    def plan(turn, call):
        turns.append(turn)
        call("look", do="card", number=ref)
        _change(world, {**HIS, "asked_at": THEN}, ref, NINETY)
        answers.append(call("correct_card", card=ref, criteria=[SIXTY]))
        return "Done."

    with pytest.raises(CannotBeAsked):
        _run_order(world, plan, order={**MINE, "asked_at": FIRST})
    assert "In their words at 2026-12-23 08:41:11 UTC (material" in str(turns[0])
    text, refused = answers[0]
    assert refused and "The last change asked for on it was asked after what you write now." in text


def test_a_moment_that_is_not_known_or_does_not_read_says_nothing_of_it(world, heard):
    [ref] = existing(world, n=1)
    _change(world, {**MINE, "asked_at": "some day"}, ref, SIXTY)
    _change(world, {**HIS, "asked_at": THEN}, ref, NINETY)
    assert "had been asked by somebody else." in _on(heard, HIS_ROOM)[0]
    assert "by a request of somebody else. It said" in _on(heard, ROOM)[1]
    assert card_changes.last_asked(world.project, ref, None) == ""


def test_what_is_handed_over_carries_the_moment_the_person_asked(world, monkeypatch):
    from beeverforge.roles import handing

    handed = []
    monkeypatch.setattr(handing, "start_now", lambda _project, order: handed.append(order))
    [ref] = existing(world, n=1)
    world.session.wrote("60 days, not 30")
    desk = world.session.desk(turn="h1")
    text, refused = call(world, desk, "hand_to_the_tech_lead", what_they_said="60 days, not 30",
                         card=ref)
    assert not refused, text
    [order] = handed
    assert order["asked_at"] == str(desk.answering().at) and card_changes.at_said(order)


def test_who_asked_again_before_it_ended_is_not_told_that_it_went(world, heard):
    """Her line went, and she asked for it again while his order was still being written."""
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)

    def his(_turn, call):
        call("look", do="card", number=ref)
        assert not call("correct_card", card=ref, criteria=[NINETY])[1]
        _change(world, {**MINE, "id": "dddd000011112222"}, ref, SIXTY)
        return "Done."

    _run_order(world, his, order=HIS, requester=BRUNO, actor=BRUNO, conversation=HIS_ROOM,
               room=HIS_ROOM)
    assert "60 days" in body_of(world, ref)
    assert not [said for said in _on(heard, ROOM) if "was changed since" in said]
    told = [said for said in _on(heard, HIS_ROOM) if "It says now: “it goes 90" in said]
    assert not told, "the card says 60"
    assert any("It was changed again since, and does not say this any more: “it goes 90 days "
               "ahead”." in said for said in _on(heard, HIS_ROOM))


def test_a_card_nobody_acted_on_is_said_though_anothers_receipt_names_it(world, heard):
    first, second = existing(world, n=2)
    _change(world, MINE, first, {"must": f"it opens after #{second} is there", "proof": "test"})
    [hers] = _on(heard, ROOM)
    assert "Not acted on, so still saying what they said before the change: " in hers
    assert f"#{second} [" in hers.split("Not acted on", 1)[1]
    assert f"#{first} [" not in hers.split("Not acted on", 1)[1]


def test_what_the_conversation_did_not_take_is_told_with_the_next_message(world, heard,
                                                                          monkeypatch):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    monkeypatch.setattr(events, "_tell", lambda *_a, **_k: False)
    _change(world, HIS, ref, NINETY)
    assert "a request of somebody else" in news.untold(places.home(world.project, ROOM))


def test_a_card_that_cannot_be_read_when_it_is_told_is_as_it_was_left(world, heard, monkeypatch):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    real = card_changes._lines
    monkeypatch.setattr(card_changes, "_lines", lambda card: real(card) if hasattr(
        card, "number") else 1 / 0)
    _change(world, HIS, ref, NINETY)
    assert "It says now: “it goes 90 days ahead”." in _on(heard, ROOM)[1]


def test_a_run_cut_before_it_told_them_is_run_again_to_tell_and_not_to_write(world, heard,
                                                                             monkeypatch):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    real = card_changes.tell_the_others

    def lost(*_a):
        raise SystemExit("the worker went away")

    monkeypatch.setattr(card_changes, "tell_the_others", lost)
    with pytest.raises(SystemExit):
        _change(world, HIS, ref, NINETY)
    assert len(_on(heard, ROOM)) == 1
    monkeypatch.setattr(card_changes, "tell_the_others", real)
    runs = len(world.lead.runs)
    _run_order(world, order=HIS, requester=BRUNO, actor=BRUNO, conversation=HIS_ROOM, room=HIS_ROOM)
    assert len(world.lead.runs) == runs, "it was written again"
    assert len(_on(heard, ROOM)) == 2 and "somebody else" in _on(heard, ROOM)[1]


@pytest.mark.parametrize("again", [{"asked_in": ROOM}, {"actor": ADMIN, "by": ADMIN}])
def test_a_person_is_not_told_of_their_own_change_nor_where_it_was_asked(world, heard, again):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    _change(world, {**HIS, **again}, ref, NINETY)
    assert not [said for _where, said in heard if "somebody else" in said]


def test_a_role_that_could_not_be_asked_says_it_with_the_next_message(world, monkeypatch):
    monkeypatch.setattr(news, "_written", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.product.module.may_act", lambda *_a, **_k: True)
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    _change(world, HIS, ref, NINETY)
    later = news.untold(places.home(world.project, ROOM))
    assert "was changed since by a request of somebody else" in later


def _the_tech_leads_own(world, turn: str = "t9") -> Desk:
    return Desk(world.project, person=BRUNO, conversation="techlead:bruno", turn=turn,
                home=places.home(world.project, "techlead:bruno"),
                shelf=places.shelf(world.project), via="techlead")


def _by_the_tech_lead(desk, ref, *criteria):
    """A person asked the Tech Lead itself, in its own conversation."""
    from beeverforge.roles import product_tools

    product_tools.read_card(desk, ref)
    return techlead_tools.correct_card(desk, ref, why="They asked for it.", criteria=list(criteria))


def test_a_correction_asked_of_the_tech_lead_says_what_the_card_said(world, heard):
    [ref] = existing(world, n=1)
    _by_the_tech_lead(_the_tech_leads_own(world), ref, NINETY)
    note = notes_on(world, ref)
    assert "They asked for it." in note
    assert "It said before:\n\n- 5 suggestions are shown" in note
    assert "It says now:\n\n- it goes 90 days ahead" in note


def test_who_asked_what_the_tech_lead_changed_is_told_with_their_next_message(world, heard):
    """The Tech Lead is answering somebody: nobody else's turn is waited for inside its own."""
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    _by_the_tech_lead(_the_tech_leads_own(world), ref, NINETY)
    assert len(_on(heard, ROOM)) == 1
    later = news.untold(places.home(world.project, ROOM))
    assert "changed since by the tech lead, who says why on the card" in later
    assert "somebody else" not in later, "nobody knows that somebody asked it"
    assert "It said: “it goes 60 days ahead”. It says now: “it goes 90 days ahead”." in later


def test_a_question_open_about_the_card_shows_what_was_changed_since(world, heard):
    [ref] = existing(world, n=1)
    _asked(world, ref)
    desk = world.session.desk(turn="w1")
    [before] = [q.line() for q in open_questions._asked_by_the_techlead(desk)]
    assert "Changed on the card" not in before
    _change(world, MINE, ref, SIXTY)
    [after] = [q.line() for q in open_questions._asked_by_the_techlead(desk)]
    assert "Changed on the card since, or just before: It said: “5 suggestions are shown”. " \
           "It says now: “it goes 60 days ahead”." in after


def _asks(_turn, call):
    assert not call("no_card_for", because="two people want two things",
                    question="How many days ahead: 60 or 90?", proposed="90")[1]
    return "Done."


SAYS_NOW = "What the cards it is about say NOW, where that was changed lately"


@pytest.mark.parametrize("about_the_card", [True, False])
def test_a_question_put_instead_of_writing_says_what_the_card_says_now(world, heard,
                                                                      about_the_card):
    """The thirteenth hard conversation: with her 60 days on the card, he was asked to choose and
    told that it still said 5, as he had last been told."""
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    his = {**HIS, **({"requirement": 0, "card": ref} if about_the_card else {})}
    _run_order(world, _asks, order=his, requester=BRUNO, actor=BRUNO, conversation=HIS_ROOM,
               room=HIS_ROOM)
    [said] = _on(heard, HIS_ROOM)
    assert (f"whatever was said here before: #{ref}: It said: “5 suggestions are shown”. "
            "It says now: “it goes 60 days ahead”.") in said
    assert ADMIN not in said


def test_a_breakdown_that_asks_says_what_its_cards_say_now(world, heard):
    from beeverforge.product.authoring import WriteResult
    from beeverforge.roles import prepared
    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import ProductBreakdownInput

    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    asked = WriteResult(ok=False, front="x", because="two answers", question="60 or 90?")
    for results in ([asked], [WriteResult(ok=True, ref=f"#{ref}", existed=True, front="x")]):
        activities._the_work_is_told(world.project, ProductBreakdownInput(
            project="acme", number=1, actor=BRUNO, conversation=HIS_ROOM, language="en"),
            results, prepared.Queued(), False, "")
    with_a_question, with_none = _on(heard, HIS_ROOM)
    assert f"{SAYS_NOW}" in with_a_question and "It says now: “it goes 60 days ahead”." in (
        with_a_question)
    assert SAYS_NOW not in with_none


def test_a_question_about_cards_nobody_changed_says_nothing_of_them(world, heard, monkeypatch):
    [ref] = existing(world, n=1)
    assert card_changes.lately(world.project, [ref]) == ""
    _change(world, MINE, ref, SIXTY)
    assert SAYS_NOW in card_changes.lately(world.project, [ref])
    monkeypatch.setattr(card_changes, "RECENT", timedelta(0))
    assert card_changes.lately(world.project, [ref]) == "", "long ago"


def test_what_the_card_says_now_is_read_from_it_changes_by_hand_too(world, heard, monkeypatch):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    monkeypatch.setattr(card_changes, "_as_it_is_now", lambda _p, _ref: {
        (part, line.replace("60", "30"))
        for part, line in card_changes._flat(card_changes._rows(world.project, ref)[-1]["says"])})
    said = card_changes.lately(world.project, [ref])
    assert "It said: “5 suggestions are shown”. It says now: “it goes 30 days ahead”." in said
    since = card_changes.since(world.project, ref, "2020-01-01T00:00:00+00:00")
    assert "It says now: “it goes 30 days ahead”." in since


def test_a_card_whose_changes_cannot_be_read_is_said_as_not_read(world, heard, monkeypatch):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    monkeypatch.setattr(card_changes, "_net", lambda _rows: 1 / 0)
    assert "could not be read now: read it before saying it" in card_changes.lately(
        world.project, [ref])


def test_a_change_that_cannot_be_kept_leaves_the_card_written_and_told(world, heard, monkeypatch):
    [ref] = existing(world, n=1)
    monkeypatch.setattr(card_changes, "_lines", lambda _card: 1 / 0)
    _change(world, MINE, ref, SIXTY)
    assert "60 days" in body_of(world, ref)
    assert f"Corrected at the request of {ADMIN}." in notes_on(world, ref)
    assert "Changed on it: the criteria" in _on(heard, ROOM)[0]


def test_a_record_that_does_not_read_leaves_the_correction_as_it_is(world, heard):
    """A line cut in the middle, and one of another shape."""
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    path = card_changes._file(world.project, ref)
    path.write_text(path.read_text() + '{"at": "2026\n{"id": "x"}\n[1]\n')
    _change(world, HIS, ref, NINETY)
    assert "90 days" in body_of(world, ref)
    assert "It said before:\n\n- it goes 60 days ahead" in notes_on(world, ref)
    assert len(_on(heard, ROOM)) == 2


def test_the_readers_of_the_record_never_break_what_was_written(world, heard, monkeypatch):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    monkeypatch.setattr(card_changes, "_net", lambda _rows: 1 / 0)
    _change(world, HIS, ref, NINETY)
    assert "90 days" in body_of(world, ref)
    assert f"Corrected at the request of {BRUNO}." in notes_on(world, ref)
    assert card_changes.since(world.project, ref, "2020-01-01T00:00:00+00:00") == ""


def test_what_was_taken_off_by_hand_is_not_told_as_standing(world, heard):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, FIVE, SIXTY)
    tracker = world.session.desk().module(fresh=True)._tracker()
    tracker.update_body(ref, body_of(world, ref).replace("it goes 60 days ahead",
                                                         "it goes 45 days ahead"))
    _change(world, HIS, ref, FIVE, {"must": "it goes 45 days ahead", "proof": "test"}, GREY)
    [his] = _on(heard, HIS_ROOM)
    assert "It says now: “it goes 60 days ahead”" not in his
    assert "It was changed another way too, and it stands. It said: “it goes 60 days ahead”. " \
           "It says now: “it goes 45 days ahead”." in his


def test_a_long_change_is_told_whole_on_the_card_and_with_its_count_elsewhere(world, heard):
    [ref] = existing(world, n=1)
    many = [{"must": f"rule {n} " + "of the export " * 12, "proof": "test"} for n in range(12)]
    _change(world, MINE, ref, *many)
    assert all(f"- rule {n} " in notes_on(world, ref) for n in range(12))
    [hers] = _on(heard, ROOM)
    assert "rule 0 " in hers and "rule 11 " not in hers and "more, on the card" in hers


def test_a_line_put_on_and_taken_off_by_the_same_order_is_neither(world, heard):
    [ref] = existing(world, n=1)

    def plan(_turn, call):
        call("look", do="card", number=ref)
        assert not call("correct_card", card=ref, criteria=[SIXTY])[1]
        assert not call("correct_card", card=ref, criteria=[NINETY])[1]
        return "Done."

    _run_order(world, plan, order=MINE)
    [hers] = _on(heard, ROOM)
    assert "60 days" not in hers
    assert "It said: “5 suggestions are shown”. It says now: “it goes 90 days ahead”." in hers


def test_the_note_is_in_the_language_of_the_project(world, heard):
    [ref] = existing(world, n=1)
    _change(world, MINE, ref, SIXTY)
    world.project.language = "pt-BR"
    said = card_changes.note(world.project, ref, MINE)
    assert said.startswith(f"Corrigido a pedido de {ADMIN}.\n\nAntes dizia:\n\n- 5 suggestions")
    assert "\n\nAgora diz:\n\n- it goes 60 days ahead" in said
