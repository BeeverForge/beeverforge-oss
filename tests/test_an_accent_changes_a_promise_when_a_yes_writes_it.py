# ruff: noqa: F811
"""An accent can change a promise ("a secretaria aprova" is the office, "a secretária aprova" the
person): the text a person's yes writes is compared exactly, so the card written from the text of
before is held. The loose reading stays for what was mended by hand in the document."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import authoring, new_text
from beeverforge.product.module import ProductModule
from beeverforge.product.role import IssueDraft, ProductAnswer, RequirementDraft
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401


def _cards_say(monkeypatch, criterion: str) -> None:
    """What the writer of the cards answers."""
    def issues_for(*, requirement=None, **_):
        return ProductAnswer(ok=True, issues=[IssueDraft(
            title="Write the pack", objective=f"The pack: {criterion}.",
            acceptance_criteria=[criterion], proves_with=["test"], depends_on=[],
            cites=requirement.number)])

    monkeypatch.setattr(ProductModule, "_role",
                        lambda self, **_: SimpleNamespace(issues_for=issues_for))


@pytest.mark.parametrize("was, now", [
    ("a secretaria aprova o pedido", "a secretária aprova o pedido"),
    ("o relatório sai para cada pais", "o relatório sai para cada país")])
def test_one_accent_written_by_a_yes_is_another_text_for_the_cards(session, monkeypatch, was, now):
    monkeypatch.setattr(authoring, "_MERGE_DELAY", 0)
    monkeypatch.setattr(ProductModule, "_vetter", lambda self, *a, **k: (lambda d: (d, "")))
    _cards_say(monkeypatch, was)

    def module():
        return session.desk().module(fresh=True)

    number = module().propose(
        ProductAnswer(ok=True, draft=RequirementDraft(
            title="Close pack", why="finance closes the month", must_be_true=[was])),
        actor=ADMIN, asked_by=ADMIN, date="2026-12-18", on_own_behalf=True).number
    [card] = module().open_cards_for(number, actor=ADMIN)
    ref = card.ref.lstrip("#")
    session.wrote("that is not what I said, write it right")

    said, refused = session.call(
        session.desk(turn="m2"), "propose_requirement", title="Close pack",
        why="finance closes the month", must_be_true=[now], replaces=number, at_once=True)

    assert not refused, said
    written = module()._tracker().get_ticket(ref)
    assert [c.text for c in written.acceptance_criteria] == [now] or written.earlier_text, (
        "the card still asks the text of before and may start")
    assert now in module().context(refresh=True).corpus.by_number(number).body


def test_the_loose_reading_is_for_a_mend_by_hand():
    before = "# Pack\n\n## Acceptance criteria\n\n- a secretaria aprova\n"
    mended = "# Pack\n\n## Acceptance criteria\n\n- A secretária aprova.\n"
    assert not new_text.is_new_text(before, mended)
    assert new_text.is_new_text(before, mended, exact=True), "the accent"
    assert not new_text.is_new_text(before, mended.replace("secretária", "secretaria"), exact=True)
    assert authoring.terms_digest(before) == authoring.terms_digest(mended)
    assert authoring.terms_digest(before, exact=True) != authoring.terms_digest(mended, exact=True)
