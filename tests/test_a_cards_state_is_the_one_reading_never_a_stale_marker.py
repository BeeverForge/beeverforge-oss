"""Whether a card awaits refinement is one reading, the start door's, wherever it is said.

SEEN ON A LIVE CHECK: a person's instruction on a held card lifted its hold, the Tech Lead queued it,
and the card sat in To Do while its state was still said to be "awaiting refinement with the product
owner". The state was read from the card's record alone (`card_state._from_the_record` asked
`endings.awaiting_refinement(history)` with no card), and the record keeps the ending until a run
writes another: a marker that only a later run takes away. The start door reads the hold from the
card itself — its text as the run that ended read it, and whether a person spoke on it since
(`endings.judge`) — and the board and the start reading asked about the text alone.

THE RULE, held here: a card awaits refinement while its record holds a refinement and the start door
holds it, by the door's own judgement (`endings.judge`): its text reads as it did, its requirement
is the one its ending recorded, the commits a start check's refusal was validated against have not
moved, and nobody whose word lifts it spoke on it since. Every reader asks it so — the card's state
(`card_state.of`), the start reading and the board (`endings.awaiting_in`), the product owner's
facts and the Tech Lead's sight — and each agrees with the start door (`endings.held_for`). A card
or a thread that could not be read keeps what the record says, and the log says so.

SEEN AGAIN ON A LIVE CHECK: three cards whose start-check refusals were pinned to older commits were
let through by the door and said, everywhere else, to await refinement: the reading applied the
card's text and its thread, and neither the moved commits nor a revised requirement.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.runtime import card_state, endings, startable
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    BODY,
    _instructs,
    _queued,
    _refined,
    _tracker,
    deployment,
)


@pytest.fixture
def held(deployment, monkeypatch):
    """A card whose run found it needs refinement, back in the backlog with its finding."""
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    ref = _queued(deployment)
    _refined(deployment, ref)
    return ref


def _readings(project, ref: str) -> dict[str, bool]:
    """Whether each reader says the card awaits refinement — and whether the start door holds it."""
    tracker = _tracker(project)
    ticket = tracker.get_ticket(ref)
    return {"card_state": card_state.of(project, ref).kind == card_state.AWAITING_REFINEMENT,
            "start reading": bool(startable.turned_away(project, {ref: ticket})),
            "every card": ref in endings.awaiting_in(project),
            "the start door": endings.held_for(project, ticket, tracker=tracker) is not None}


def test_a_held_card_awaits_refinement_by_every_reading(deployment, held):
    assert _readings(deployment, held) == dict.fromkeys(
        ("card_state", "start reading", "every card", "the start door"), True)


def test_a_persons_instruction_on_the_card_lifts_it_for_every_reading(deployment, held):
    """An instruction as the Tech Lead read it (`_instructs`); a question lifts nothing:
    `test_a_question_on_a_held_card_lifts_nothing.py`."""
    _instructs(deployment, held, "The spreadsheet is attached now; use the 2026 price list.",
               author=ASKER)
    assert _readings(deployment, held) == dict.fromkeys(
        ("card_state", "start reading", "every card", "the start door"), False)
    state = card_state.of(deployment, held)
    assert state.kind == card_state.ENDED, "its last run ended without delivering, and that stays"


def test_its_text_changed_on_the_tracker_lifts_it_for_every_reading(deployment, held):
    _tracker(deployment).update_body(held, BODY + "- the 2026 price list is the source\n")
    assert _readings(deployment, held) == dict.fromkeys(
        ("card_state", "start reading", "every card", "the start door"), False)


def test_the_platforms_own_comment_lifts_nothing(deployment, held):
    from beeverforge.adapters.tracker.local import BOT_AUTHOR

    _tracker(deployment).say(held, "The card is back in the backlog.", author=BOT_AUTHOR)
    assert _readings(deployment, held) == dict.fromkeys(
        ("card_state", "start reading", "every card", "the start door"), True)


def test_a_word_from_somebody_who_may_not_lift_it_leaves_it_held_for_every_reading(deployment,
                                                                                  held):
    """THE DOOR'S RULE, NOT ANY WORD (seen on a live check): the start door lifts a hold only for
    a comment whose author may (`endings._who_lifts`), while the card's state was read as lifted
    by anybody's — so a passer-by's word left the card held at the door and said, everywhere
    else, to be no longer awaiting refinement. Read as an instruction, as the Tech Lead reads an
    order to start it (`_instructs`): what holds it is who wrote it, never that nobody read it."""
    _instructs(deployment, held, "Please just start this one.", author="a-passer-by-5")
    assert _readings(deployment, held) == dict.fromkeys(
        ("card_state", "start reading", "every card", "the start door"), True)


PINNED = {"code": "c0ffee1", "context": "d0c5001"}


@pytest.fixture
def refused_by_the_start_check(deployment, monkeypatch):
    """A card the start check refused before any run, its refusal pinned to the commits it was
    validated against — and those commits, as a run would have them now (`commits[0]`)."""
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    commits = [dict(PINNED)]
    monkeypatch.setattr(endings, "_commits_now", lambda project, ticket: commits[0])
    ref = _queued(deployment)
    endings.refinement_end(deployment, ref, reason="the card names a gate the project lacks",
                           tracker=_tracker(deployment), event_id="refused-1", box_said=False,
                           found_by=endings.START_CHECK, commits=dict(PINNED))
    return ref, commits


def test_a_start_check_refusal_whose_commits_moved_is_lifted_for_every_reading(
        deployment, refused_by_the_start_check):
    """SEEN ON A LIVE CHECK: the start door let through cards whose start-check refusals were
    pinned to older commits — a refusal fixed elsewhere lifts by itself once they move — while
    their state was still said to await refinement: the reading applied neither that rule nor a
    revised requirement. One reading, the door's."""
    ref, commits = refused_by_the_start_check
    assert _readings(deployment, ref) == dict.fromkeys(
        ("card_state", "start reading", "every card", "the start door"), True)

    commits[0] = {**PINNED, "code": "c0ffee2"}

    assert _readings(deployment, ref) == dict.fromkeys(
        ("card_state", "start reading", "every card", "the start door"), False)
    assert card_state.of(deployment, ref).kind == card_state.ENDED


def test_a_revised_requirement_lifts_it_for_every_reading(deployment, held, monkeypatch):
    """The door starts a card whose requirement was revised since its ending recorded another one;
    so does every other reading."""
    monkeypatch.setattr(endings, "requirement_now", lambda project, ticket: "req-1")
    ref = _queued(deployment, "Write the pricing rules summary")
    _refined(deployment, ref, event_id="refused-2")
    assert _readings(deployment, ref) == dict.fromkeys(
        ("card_state", "start reading", "every card", "the start door"), True)

    monkeypatch.setattr(endings, "requirement_now", lambda project, ticket: "req-2")

    assert _readings(deployment, ref) == dict.fromkeys(
        ("card_state", "start reading", "every card", "the start door"), False)


def test_a_card_that_could_not_be_read_keeps_what_the_record_says(deployment, held, monkeypatch,
                                                                  caplog):
    from beeverforge.techlead import conversation

    class _Down:
        def get_ticket(self, ref):
            raise OSError("the tracker did not answer")

        def comments(self, ref, **kw):
            return None

    monkeypatch.setattr(conversation, "tracker_for", lambda project: _Down())
    with caplog.at_level("INFO"):
        found = endings.awaiting_in(deployment)
    assert held in found
    assert "BEEVERFORGE_AWAITING_AS_RECORDED" in caplog.text


def test_a_project_with_no_tracker_to_read_keeps_what_the_record_says(deployment, held,
                                                                      monkeypatch, caplog):
    """No tracker to read the card by is not "nobody holds it": the record's word stands, said."""
    from beeverforge.techlead import conversation

    monkeypatch.setattr(conversation, "tracker_for", lambda project: None)
    with caplog.at_level("INFO"):
        found = endings.awaiting_in(deployment)
    assert held in found
    assert "no tracker to read the card by" in caplog.text


def test_the_product_owner_and_the_tech_lead_read_it_so_too(deployment, held):
    from beeverforge.techlead import sight

    assert held in (sight.awaiting_refinement(deployment) or {})
    _instructs(deployment, held, "Go ahead with the 2026 price list.", author=ASKER)
    assert held not in (sight.awaiting_refinement(deployment) or {})
