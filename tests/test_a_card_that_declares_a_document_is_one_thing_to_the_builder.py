"""A card that declares `deliverable: document` is ONE thing everywhere, never two.

`product/readiness.py` answers two questions about the same card: whether it is the builder's at
all (`deliverable_of`, `readiness`: a document or a decision "belongs with the requirements and
not with the builder", refused at start and at writing), and how the builder delivers a document
that lives in the code repository (`document_in_the_repository`, whose first sign is the card
declaring its deliverable a document). A card cannot be both refused as not the builder's and told
how the builder delivers it.
"""

from __future__ import annotations

import pytest

from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.product import readiness as r

GATE = "test: pytest -q"


def a_card(**more) -> Ticket:
    base = {"id": "#60", "title": "Map the rules to the inputs",
            "objective": "Write docs/analysis/rule-inputs.md mapping each rule to its input.",
            "acceptance_criteria": [AcceptanceCriterion(text="every rule is mapped")],
            "repo": "x/y"}
    return Ticket(**{**base, **more})


# DECIDED (proof at the source): a card that declares a document is the builder's, proven by
# reading it; only a decision belongs with the requirements (`readiness.NOT_FOR_THE_BUILDER`)
@pytest.mark.parametrize("deliverable", ["document", "code", None])
def test_a_card_is_never_both_refused_as_not_the_builders_and_a_document_card_for_the_builder(
        deliverable):
    card = a_card(deliverable=deliverable)

    refused_as_not_the_builders = r.NOT_CODE in [p.kind for p in r.readiness(card, gates=[GATE])]
    document_card_for_the_builder = bool(r.document_in_the_repository(card))

    assert not (refused_as_not_the_builders and document_card_for_the_builder), (
        f"deliverable={deliverable!r}: readiness refuses it ({r.NOT_CODE}) while "
        f"`document_in_the_repository` says {r.document_in_the_repository(card)!r}")


def test_a_declared_document_is_the_builders_proven_by_reading_and_only_a_decision_is_not():
    document = a_card(deliverable="document")
    decision = a_card(deliverable="decision")

    assert r.NOT_CODE not in [p.kind for p in r.readiness(document, gates=[GATE])]
    assert r.document_in_the_repository(document) and r.delivers_a_document(document)
    assert [d.proof.kind for d in r.proofs_of(document)] == ["reading"]
    assert r.NOT_CODE in [p.kind for p in r.readiness(decision, gates=[GATE])]
