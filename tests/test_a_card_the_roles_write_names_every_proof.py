"""A card the roles write names every criterion's proof, or it is refused with the five choices
(proof at the source, part 3).

WHAT HAPPENED. The roles' cards named a check for some criteria and none for others, and an ADR card
named `new test` for every criterion of a prose document — no test was written, and at the end the
merge was held for a person.

THE RULE PINNED HERE. Whoever writes a card through a role — the product owner role's breakdown, the
Tech Lead's — names each criterion's proof. The write floor refuses a card with a criterion that
names none, with ONE sentence that says which criterion and the five choices; nothing is decided
for such a card at writing. A hand-written card is not refused at writing: its proofs are decided at
its start. Both writers are told the five, and that what a run builds, publishes or records is a
test the card adds, never a green run.
"""

from __future__ import annotations

from pathlib import Path

import beeverforge
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.product import readiness as r

TESTS = "test: pytest -q"


def card(*criteria) -> Ticket:
    items = [AcceptanceCriterion(text=x) if isinstance(x, str)
             else AcceptanceCriterion(text=x[0], verified_by=x[1]) for x in criteria]
    return Ticket(id="#9", title="Refunds", objective="Refund an order.", repo="o/shop",
                  acceptance_criteria=items)


def test_a_role_card_with_a_criterion_that_names_no_proof_is_refused_with_the_five_choices():
    found = r.readiness(card(("The refund endpoint returns 404", "test"),
                             "The refund total is 3"), gates=[TESTS], written=True)

    [problem] = found
    assert problem.kind == r.NO_PROOF_NAMED and problem.kind in r.WRITE_REFUSES
    assert problem.text.startswith("Criterion 2 “The refund total is 3” names no proof")
    for choice in ("`test`", "`gate:<name>`", "`reading`", "`after-merge[:what]`",
                   "`manual-verify`"):
        assert choice in problem.text


def test_nothing_is_decided_for_a_role_card_at_writing():
    """Its unnamed criterion is not given a proof the floor then judges: it is refused, once."""
    found = r.readiness(card("The refunds page looks good"), gates=[TESTS], written=True)

    assert [p.kind for p in found] == [r.NO_PROOF_NAMED]


def test_a_role_card_whose_every_criterion_names_an_achievable_proof_is_written():
    assert r.readiness(card(("The refund endpoint returns 404", "new test: tests/test_r.py"),
                            ("The refund is deployed to staging", "after-merge")),
                       gates=[TESTS], watch=True, written=True) == []


def test_a_named_proof_outside_the_set_is_refused_at_writing_too():
    [problem] = r.readiness(card(("The refund total is 3", "verified by eye")), gates=[TESTS],
                            written=True)

    assert problem.kind == r.NO_PROOF and "verified by eye" in problem.text


def test_a_hand_written_card_is_not_refused_at_writing():
    assert r.NO_PROOF_NAMED not in r.START_BLOCKS
    assert r.readiness(card("The refund total is 3"), gates=[TESTS]) == [], (
        "its proof is decided at its start")


def test_the_write_floor_asks_the_role_written_question():
    from beeverforge.product.cards import CardDraft, floor

    draft = CardDraft(title="Refunds", objective="Refund an order.",
                      done_when=["The refund total is 3"])
    body = ("## Objective\n\nRefund an order.\n\n## Acceptance criteria\n\n"
            "- [ ] The refund total is 3\n")

    refused = floor(draft, body, request="", conversation="", described=False, ready=True,
                    gates=[TESTS])
    assert any("names no proof" in str(p) for p in refused), refused
    assert not any("names no proof" in str(p) for p in floor(
        draft, body, request="", conversation="", described=False, ready=False, gates=[TESTS]))


def test_both_writers_are_told_the_five_proofs_and_what_a_green_run_does_not_prove():
    from beeverforge.product import role

    cards = (Path(beeverforge.__file__).parent / "org_defaults" / "roles" /
             "techlead_cards.md").read_text()
    for text in (cards, role._ISSUES_SCHEMA):  # noqa: SLF001
        for proof in ("`test`", "`gate:<name>`", "`reading`", "`after-merge`",
                      "`manual-verify`"):
            assert proof in text, proof
        assert "refused" in text
        assert "fails without it" in text
