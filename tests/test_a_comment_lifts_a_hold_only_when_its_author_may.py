"""A comment lifts a held card's hold only when its author may, by the one rule every act of a
comment is asked.

SEEN ON A DEPLOYMENT (K7): a card held because its last run ended without delivering was let
through the start door by ANY person's comment after that ending. So a word from somebody who may
not start work set the card running again. The same person's order to queue it was refused and
told who may.

THE RULE: the door counts a comment only when its author's word sends the card back
(`techlead.comments.may_lift`, act `LIFT` of `World.may`): a product admin, or the person who asked
for the card. A comment by anybody else is still read and answered on the card. The card stays
held, and the reply says who may.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from beeverforge.runtime import endings
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (
    ADMIN,
    ASKER,
    _admitted,
    _instructs,
    _queued,
    _refined,
    _requeued,
    _tracker,
    card,
    deployment,  # noqa: F401 — the fixture
    refined_history,
    said,
)

STRANGER = "rui-never-asked-9"
AFTER = "2026-12-09T09:00:00+00:00"


def _held_and_said_by(project, author: str) -> str:
    """A held card, and `author`'s instruction on it as the Tech Lead read it (`_instructs`)."""
    ref = _queued(project)
    _refined(project, ref)
    _requeued(project, ref)
    _instructs(project, ref, "the spreadsheet is in the shared drive, folder pricing",
               author=author)
    return ref


def test_THE_DEFECT_a_comment_by_somebody_who_may_not_leaves_the_card_held(deployment, caplog):  # noqa: F811
    ref = _held_and_said_by(deployment, STRANGER)

    with caplog.at_level(logging.INFO, logger="beeverforge.endings"):
        assert _admitted(deployment, [ref]) == [], "a stranger's comment lifted the hold"

    assert endings.NOT_LIFTED in caplog.text and STRANGER in caplog.text


@pytest.mark.parametrize("author", [ASKER, ADMIN], ids=["the requester", "a product admin"])
def test_a_comment_by_somebody_who_may_lifts_it(deployment, author):  # noqa: F811
    ref = _held_and_said_by(deployment, author)

    assert _admitted(deployment, [ref]) == [ref]


def test_the_requesters_word_after_a_strangers_lifts_it(deployment):  # noqa: F811
    ref = _held_and_said_by(deployment, STRANGER)
    assert _admitted(deployment, [ref]) == []

    _instructs(deployment, ref, "and use the 2026 prices", author=ASKER)

    assert _admitted(deployment, [ref]) == [ref]


def test_a_judgement_handed_no_rule_lets_no_comment_lift_it():
    after = said(ASKER, "the spreadsheet is in the shared drive", AFTER)

    assert endings.judge("67", refined_history(), card(), thread=[after]) is not None


def test_a_rule_that_could_not_be_asked_lifts_nothing_and_says_so(monkeypatch, caplog):
    from beeverforge.techlead import comments

    def broken(*_a, **_k):
        raise RuntimeError("the registry did not answer")

    monkeypatch.setattr(comments, "may_lift", broken)
    lifts = endings._who_lifts(SimpleNamespace(name="acme"), None, "67", [], None)

    with caplog.at_level(logging.INFO, logger="beeverforge.endings"):
        assert lifts({"author": ASKER, "body": "x", "created_at": AFTER}) is False

    assert endings.NOT_LIFTED in caplog.text and "could not be asked" in caplog.text


def test_a_note_in_the_platforms_form_that_is_not_proved_is_its_posters_word(monkeypatch):
    from beeverforge.techlead import comments

    asked: list[tuple[str, bool]] = []
    monkeypatch.setattr(comments, "may_lift", lambda project, tracker, card, said, *, operator:
                        asked.append((said["author"], operator)) or "nobody")
    lifts = endings._who_lifts(SimpleNamespace(name="acme"), None, "67", [], None)

    assert lifts({"author": ADMIN, "body": "x", "created_at": AFTER,
                  "posted_by": STRANGER}) is False
    assert asked == [(STRANGER, False)], asked


def test_an_operator_the_door_admitted_is_asked_as_one(monkeypatch):
    from beeverforge.techlead import comments

    asked: list[tuple[str, bool]] = []
    monkeypatch.setattr(comments, "may_lift", lambda project, tracker, card, said, *, operator:
                        asked.append((said["author"], operator)) or "")
    thread = [SimpleNamespace(author="ops-1", created_at=AFTER, body="x", operator=True)]
    lifts = endings._who_lifts(SimpleNamespace(name="acme"), None, "67", thread,
                               _read_as_an_instruction(thread[0]))

    assert lifts({"author": "ops-1", "body": "x", "created_at": AFTER}) is True
    assert asked == [("ops-1", True)], asked


def _read_as_an_instruction(comment):
    """A card's record that holds the Tech Lead's reading of `comment` as an instruction."""
    from beeverforge.lifecycle.record import History, Row
    from beeverforge.techlead.comments import comment_id

    return History(rows=(Row(card="67", seq=1, event_id="i1", event="instructed", by="ops-1",
                             facts={endings.INSTRUCTION: {"comment": comment_id(comment)}}),))


# ── the comment is still read and answered, and the reply says who may ─────────────────────────

def _world(may_lift: str):
    from beeverforge.runtime import card_state
    from beeverforge.techlead.comments import LIFT, Orders, World

    return World(state_of=lambda c: SimpleNamespace(kind=card_state.ENDED),
                 lifted=lambda c, p: True,
                 reply=lambda prompt, can: ("The spreadsheet is noted.", ""),
                 orders=lambda p, need, q, o: Orders(),
                 may=lambda p, act: may_lift if act == LIFT else "nobody")


def _pending(author: str):
    from beeverforge.techlead.comments import Pending

    return Pending(card="67", id="c1", author=author, body="the spreadsheet is in the drive",
                   at=AFTER)


def test_a_comment_by_somebody_who_may_not_is_answered_and_says_who_may():
    from beeverforge.techlead.comments import reply_to

    reply = reply_to(SimpleNamespace(name="acme", language="en"), _world("Ask po-admin-12."),
                   _pending(STRANGER))

    assert "The spreadsheet is noted." in reply.text, reply
    assert "Ask po-admin-12." in reply.text, reply


def test_a_comment_by_somebody_who_may_is_not_told_who_may():
    from beeverforge.techlead.comments import reply_to

    reply = reply_to(SimpleNamespace(name="acme", language="en"), _world(""), _pending(ASKER))

    assert "Ask" not in reply.text, reply


def test_the_live_rule_names_who_may_lift_it_in_the_cards_language(deployment):  # noqa: F811
    from beeverforge.techlead import comments

    ref = _queued(deployment)
    tracker = _tracker(deployment)
    refused = comments.may_lift(deployment, tracker, ref, {"author": STRANGER, "body": "go",
                                                           "created_at": AFTER})

    assert "stays held" in refused and ADMIN in refused, refused
    assert comments.may_lift(deployment, tracker, ref, {"author": ASKER, "body": "go",
                                                        "created_at": AFTER}) == ""
    assert comments.may_lift(deployment, tracker, ref, {"author": ADMIN, "body": "go",
                                                        "created_at": AFTER}) == ""
