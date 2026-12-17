"""The product owner's list of what is stopped is Needs Business Review; the board's column for
cards a person must intervene on is Needs Tech Intervention.

Both were called "Needs action", and people confused the two. The screens' proper names stay in
English inside a Portuguese sentence. What a person may still WRITE is understood as before, and
more: the old words and both new names.
"""

from __future__ import annotations

import pytest

from beeverforge.product import voice as product_voice
from beeverforge.product.intents import match_intent
from beeverforge.techlead import voice as techlead_voice

BUSINESS, TECH = "Needs Business Review", "Needs Tech Intervention"

#: Every word a person may say for either thing, in the sentence that asks the role to look.
SAID = ["olha o needs action", "olha o precisa de ação", "olha a revisão de negócio",
        "olha o needs business review", "olha a intervenção técnica",
        "olha o needs tech intervention", "look at needs business review",
        "check needs tech intervention", "check needs action"]


@pytest.mark.parametrize("said", SAID)
def test_a_person_is_understood_in_the_old_words_and_in_both_new_names(said):
    assert match_intent(said) == ("needs_action", {}), said


def _every_text(entry) -> list[str]:
    if isinstance(entry, str):
        return [entry]
    if isinstance(entry, dict):
        return [t for value in entry.values() for t in _every_text(value)]
    return []


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_the_gate_of_a_requirement_sends_the_person_to_needs_business_review(language):
    said = _every_text(product_voice._pick(product_voice._QUESTIONS_OPEN, language))

    assert said and all(BUSINESS in text for text in said), said
    assert not any("Needs action" in text or "Needs Action" in text for text in said)


@pytest.mark.parametrize("key", ["ask.asked-gate", "board.needs-person"])
@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_the_tech_leads_questions_say_where_the_answer_is_given(key, language):
    text = techlead_voice.NARRATION[key][language]

    assert BUSINESS in text, text
    for old in ("Needs action", "Needs Action", "Precisa de ação"):
        assert old not in text, text


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_a_card_that_could_not_be_parked_says_the_column_by_its_name(language):
    text = techlead_voice.NARRATION["gather.not-parked"][language]

    assert TECH in text and "Needs Action" not in text, text
