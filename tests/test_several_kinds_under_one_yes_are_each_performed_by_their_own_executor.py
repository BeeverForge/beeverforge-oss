"""Several acts of DIFFERENT kinds under one yes: staged once, performed by one answer, each by the
executor a classic yes runs, in the order shown (#1276, ADR-0061, ADR-0047).

WHY THIS IS PROVED BEFORE ANYTHING IS BUILT ON IT. The staging record holds several proposals under
one yes (`{"kind": "together", "parts": [...]}`), and the classic role only ever puts two kinds in
it: the decisions about what cards wait for, and the queue. A session's one door for every act in a
person's name stages what a reply shows as ONE such entry, of whatever kinds the reply holds: a
wait, a correction, an answer to the tech lead, a queue. So the executor of `together` is asked here
for exactly that, as it is: every part performed, each part's sentence in the answer, a part the
module refuses said as refused and never costing the parts after it, and one row per act of what
was performed. And the entry is plain data: another process (the panel's) thaws the same entry and
computes the same token, or every click on it would read "replaced".
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product import confirm, queueing, staging
from tests.a_product_session import ADMIN, ROOM, Session, git_bed, session  # noqa: F401
from tests.test_a_session_answers_what_the_platform_asked import _later
from tests.test_an_answer_in_a_question_conversation_reaches_the_card_on_a_session_project import (
    QUESTION,
    a_question_about,
)

ANSWER = "Euros, for every month."


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _a_card(session: Session, title: str) -> str:
    """A card as the classic pen writes one: no heading of a session's own on it."""
    made = session.desk().module(fresh=True).file_ticket(
        title=title, described=f"{title}, as finance asked for it.", reported_by=ADMIN)
    assert made.ok, made.detail
    return str(made.ref).lstrip("#")


def _card(session: Session, ref: str):
    return next(t for t in session.board() if str(t.number) == str(ref).lstrip("#"))


def _four_kinds(session: Session) -> tuple[dict, dict]:
    """`(the entry, the cards it names)`: a wait, a correction of a card that is not there, an
    answer to the tech lead's question, and a card put in the queue."""
    asked, conversation = a_question_about(session)
    _later(session)
    first, second, third = (_a_card(session, t) for t in ("Export: one", "Export: two",
                                                        "Export: three"))
    parts = [
        {"kind": "waits", "number": second, "depends_on": [f"#{first}"],
         "reason": "two reads what one writes"},
        {"kind": "correct", "number": "9999", "text": "The export holds the rate.",
         "new_title": ""},
        # ITS CARD ALSO AS `number`: the row of what a yes performed reads the card from there
        # (`confirm._performed_row`), and an answer staged with `card` alone leaves a row that
        # names no card. The door stages both.
        {"kind": "tl_answer", "thread": conversation, "card": asked, "number": asked,
         "text": ANSWER, "shown": ANSWER, "attachments": []},
        queueing.staged([{"numbers": [third], "place": queueing.ADD, "anchor": ""}],
                        channel=ROOM, limit=5),
    ]
    entry = {"kind": "together", "parts": parts, "channel": ROOM, "asked_by": ADMIN}
    return entry, {"asked": asked, "first": first, "second": second, "third": third}


def _staged(session: Session, entry: dict) -> str:
    """`entry` staged for the admin in the room, once; its token."""
    key = staging.key_for(ROOM, ADMIN)
    staging.remember(key, entry, lang="en", project=session.project, person=ADMIN)
    return staging.proposal_token(key, staging.pending_for(key, project=session.project))


def test_one_yes_performs_four_kinds_in_order_and_a_refused_part_costs_no_other(session):
    entry, cards = _four_kinds(session)
    token = _staged(session, entry)
    module = session.desk().module(fresh=True)
    outcome, said = confirm.answer_staged(session.project, token=token, approved=True, user=ADMIN,
                                          module=module, via="panel", typed=True)
    assert outcome == "done", (outcome, str(said))
    # EVERY PART WAS PERFORMED BUT THE ONE THE MODULE REFUSED, and what stands is on the board
    module = session.desk().module(fresh=True)
    assert [w.lstrip("#") for w in module.waits_held(cards["second"])] == [cards["first"]]
    assert ANSWER in _card(session, cards["asked"]).body
    assert _card(session, cards["third"]).column not in ("Backlog", "")
    # ONE ROW PER ACT, IN THE ORDER SHOWN, each with whether it was written
    rows = [(r["act"], str(r["card"]).lstrip("#"), bool(r["written"])) for r in said.performed]
    assert rows == [("waits", cards["second"], True), ("correct", "9999", False),
                    ("tl_answer", cards["asked"].lstrip("#"), True),
                    ("queue", cards["third"], True)], said.performed
    # EACH PART'S OWN SENTENCE IS IN THE ANSWER, in the order shown, the refusal among them
    parts = str(said).split("\n\n")
    assert len(parts) >= 4, str(said)
    where = [str(said).find(mark) for mark in (
        f"#{cards['second']}", "9999", "Tech Lead", f"#{cards['third']}")]
    assert all(at >= 0 for at in where) and where == sorted(where), (where, str(said))
    assert not isinstance(said, confirm.Refused)
    # NOTHING IS LEFT STAGED: no part asked for a second yes
    assert staging.pending_for(staging.key_for(ROOM, ADMIN), project=session.project) is None


def test_every_part_refused_is_a_refusal_and_not_a_done(session):
    entry = {"kind": "together", "channel": ROOM, "asked_by": ADMIN, "parts": [
        {"kind": "correct", "number": "9998", "text": "x", "new_title": ""},
        {"kind": "close", "number": "9999", "reason": "not needed"}]}
    token = _staged(session, entry)
    outcome, said = confirm.answer_staged(
        session.project, token=token, approved=True, user=ADMIN,
        module=session.desk().module(fresh=True), via="panel", typed=True)
    assert outcome == "refused" and isinstance(said, confirm.Refused), (outcome, str(said))
    assert [bool(r["written"]) for r in said.performed] == [False, False]


def test_the_entry_another_process_thaws_is_the_same_entry_with_the_same_token(session):
    entry, _cards = _four_kinds(session)
    key = staging.key_for(ROOM, ADMIN)
    token = _staged(session, entry)
    kept = staging.pending_for(key, project=session.project)
    thawed = staging._thaw(staging._freeze(kept))
    assert thawed == kept
    assert staging.proposal_token(key, thawed) == token


def test_a_part_changed_after_it_was_shown_is_another_token(session):
    """What the yes performs is what was hashed: two entries that differ in one part's content are
    two proposals, so a button drawn for one cannot perform the other."""
    entry, cards = _four_kinds(session)
    key = staging.key_for(ROOM, ADMIN)
    tokens = set()
    for change in ({}, {"text": "Dollars."}):
        parts = [dict(p, **change) if p["kind"] == "tl_answer" else dict(p)
                 for p in entry["parts"]]
        tokens.add(staging.proposal_token(key, {**entry, "parts": parts}))
    for waits in ([f"#{cards['first']}"], []):
        parts = [dict(p, depends_on=waits) if p["kind"] == "waits" else dict(p)
                 for p in entry["parts"]]
        tokens.add(staging.proposal_token(key, {**entry, "parts": parts}))
    assert len(tokens) == 3, tokens      # the unchanged entry twice, and each change its own


def test_the_question_asked_is_the_one_the_answer_reaches(session):
    """The bed's question, so the test above reads what it thinks it reads."""
    card, conversation = a_question_about(session)
    assert QUESTION and card.startswith("#") and conversation
