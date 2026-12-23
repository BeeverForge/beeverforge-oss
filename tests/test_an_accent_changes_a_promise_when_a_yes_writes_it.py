# ruff: noqa: F811
"""An accent can change a promise ("a secretaria aprova" is the office, "a secretária aprova" the
person): the text a person's yes writes is compared exactly, so the card written from the text of
before is held. The loose reading stays for what was mended by hand in the document."""

from __future__ import annotations

import pytest

from beeverforge.product import authoring, new_text
from tests.a_product_session import ADMIN, git_bed  # noqa: F401
from tests.test_what_was_read_before_the_yes_decides_the_write import (
    _card,
    _criteria,
    _draft,
    _front,
    _module,
    _one,
    _proposed,
    _says,
    _writes,
    session,  # noqa: F401
)


@pytest.mark.parametrize("was, now", [
    ("a secretaria aprova o pedido", "a secretária aprova o pedido"),
    ("o relatório sai para cada pais", "o relatório sai para cada país")])
def test_one_accent_written_by_a_yes_is_another_text_for_the_cards(session, monkeypatch, was, now):
    _writes(monkeypatch, _front(was))
    number = _proposed(session, was)
    [card] = _module(session).open_cards_for(number, actor=ADMIN)
    ref = card.ref.lstrip("#")
    _writes(monkeypatch, _front(now, already_on_board=ref))
    theirs = _draft(now, supersedes=[number])
    _says(session, "não é a secretaria, é a secretária", theirs, language="pt-BR")
    _says(session, "sim", theirs, language="pt-BR")
    assert _criteria(session, ref) == [now] or _card(session, ref).earlier_text, (
        "the card still asks the text of before and may start")
    assert now in _one(session, number).body


def test_the_loose_reading_is_for_a_mend_by_hand():
    before = "# Pack\n\n## Acceptance criteria\n\n- a secretaria aprova\n"
    mended = "# Pack\n\n## Acceptance criteria\n\n- A secretária aprova.\n"
    assert not new_text.is_new_text(before, mended)
    assert new_text.is_new_text(before, mended, exact=True), "the accent"
    assert not new_text.is_new_text(before, mended.replace("secretária", "secretaria"), exact=True)
    assert authoring.terms_digest(before) == authoring.terms_digest(mended)
    assert authoring.terms_digest(before, exact=True) != authoring.terms_digest(mended, exact=True)
