"""What the platform would refuse is said BEFORE the person is asked to confirm, for every act.

WHAT HAPPENED. A person asked for the design record of a decision an accepted requirement had
already settled. The role drafted the card, the person read it whole and said yes, and only then
heard that it was not opened: "it belongs to requirement 1, and its work is in the cards #27, #28,
#26". Two things were wrong: none of those cards writes the record, and the question had been asked
of an answer the platform already had.

THE RULES.
  1. A card that delivers the record of a decision is not the requirement's implementation work, and
     its breakdown does not hold it. One that also changes code, or only mentions a record, still is.
  2. Whatever a write would refuse is refused before the question, by the same check the write runs:
     the card that is an accepted requirement's work, the one closed already or not on the board, a
     circle of waits, criteria that are there already, a card the factory took up.
  3. The check still runs at the write, where the board may have moved, and a board that cannot be
     read refuses nothing before the yes.
  4. An act with no such check is named here with why.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.product import confirm
from beeverforge.product.module import ProductModule
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    _board,
    _tracker,
    deployment,
)

ROOM = "the-room"
RECORD = {"title": "Design record: a connection is one line",
          "objective": "Write the design record `design-records/0006-a-connection.md` of the "
                       "decision REQ-0001 settled.",
          "description": "The decision of REQ-0001 about what a connection is, the alternative not "
                         "chosen and why it was not.",
          "done_when": ["The record states the decision and why."], "out_of_scope": [],
          "related": [], "source_quote": "", "questions": []}


# ── 1. the record of a decision is not the requirement's work ──────────────────────────────────


@pytest.mark.parametrize("title, objective, criteria, records", [
    ("ADR: prices are kept a week", "", ["The record says why."], True),
    ("Design record ADR-0006: a connection is one line", "", ["It says why."], True),
    ("Registo de design: uma ligação é uma linha", "", ["Diz porquê."], True),
    ("Keep the decision", "Write the design record of it.", ["It says why."], True),
    ("Implement the cache", "Implement what ADR-0012 describes.", ["It answers in a second."],
     False),
    ("Show the design records in the page", "", ["They are listed."], False),
    ("ADR: prices are kept a week", "Write the ADR and change `src/prices.py`.", ["x"], False),
])
def test_what_records_a_decision_and_what_only_mentions_one(title, objective, criteria, records):
    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
    from beeverforge.product.delivery import records_a_decision

    card = Ticket(id="1", title=title, objective=objective, repo="",
                  acceptance_criteria=[AcceptanceCriterion(text=c) for c in criteria])

    assert records_a_decision(card) is records


# ── 2. every act whose write may be refused ────────────────────────────────────────────────────


WITH_CRITERIA = "## Acceptance criteria\n\n- [ ] It is listed\n"


# ── 3. the write asks again, and an unread board refuses nothing early ─────────────────────────


# ── 4. every act is accounted for ──────────────────────────────────────────────────────────────

#: THE ACTS `refused_before` DOES NOT ASK, and what does — or why nothing can refuse them.
ASKED_ELSEWHERE = {
    "accept": "the requirement is read in its branch: agreed already, dropped, not there",
    "drop": "the requirement is read in its branch: off the table already, not there",
    "supersede": "the two requirements are read in its branch (`prepare_supersede`)",
    "decision": "the requirement is read in its branch: dropped, not there",
    "breakdown": "the requirement is read in its branch: not a promise, not there",
    "correct": "`correction_blocked`, in its branch",
    "reorder": "`queueing.plan`, at the order's staging",
    "queue": "`queueing.out_of_the_queue`, at its staging; the start check is the Tech Lead's",
    "batch": "each of its cards, as its single act (`_out_of_a_batch`)",
    "together": "each part as it is on its own: the waits card by card (`_out_of_a_batch`), the "
                "queue at its staging",
    "adjust": "the gate of the card is read before the pass is offered (`_offer_adjust`)",
    "accept_change": "the gate and the head are read before the yes is offered (`_offer_accept`)",
    "file": "the files are read before it is offered; a file that is not there is said",
    "fact": "a note is never refused",
    "manual_verify": "the platform asks it, of the person whose answer it is",
    "tl_answer": "the Tech Lead asked it, of the person whose answer it is",
    "tests": "the runs are read, and who may run one asked, before it is offered "
             "(`_the_test_evidence`)",
    "session": "each act's own refusal, asked by `confirm._may_say_yes` before it is shown and "
               "again before its first write (`roles/door_acts.refused`)",
}


def test_every_act_a_yes_performs_is_asked_before_or_said_why_not():
    asked = set(ProductModule._ASKED_BEFORE)                       # noqa: SLF001
    acts = set(confirm._EXECUTORS)                                 # noqa: SLF001

    assert asked.isdisjoint(ASKED_ELSEWHERE)
    assert acts == asked | set(ASKED_ELSEWHERE), (
        "an act's write may be refused and nothing asks it before the yes: "
        f"{acts - asked - set(ASKED_ELSEWHERE)}")
    assert all(callable(getattr(ProductModule, check)) for check in
               ProductModule._ASKED_BEFORE.values())               # noqa: SLF001
