"""A word two languages spell alike decides nothing, so no lexicon holds one (review of the
flow-v2 PR).

`language/spoken.py` says it leaves common words out on purpose, and its English list still held
`no` and `do`, the commonest Portuguese contractions: "Preciso do relatório no sistema" scored
English 2 against Portuguese 1, and the PO answered a Portuguese person in English.

Pinned here: the sentence, a handful of short real sentences in each language, and the rule itself
(no word in two lexicons, and none of the words other languages spell alike in the English one).
"""

from __future__ import annotations

import itertools

import pytest

from beeverforge.language import spoken

SENTENCES = [
    ("Preciso do relatório no sistema", "pt"),
    ("Quero ver tudo o que está no quadro", "pt"),
    ("Preciso de ver o ficheiro no ecrã", "pt-PT"),
    ("Isto é para o cliente e não para nós", "pt"),
    ("Show me what is in the report and how to do it", "en"),
    ("Please add the export to the report", "en"),
    ("I need to know why the build failed", "en"),
    ("Necesito el informe para el cliente", "es"),
    ("Quiero que me digas cuándo está listo", "es"),
    ("J'ai besoin du rapport pour le client", "fr"),
    ("Je veux voir pourquoi le test a échoué", "fr"),
    ("Ich brauche den Bericht für den Kunden", "de"),
    ("Wir wollen wissen, warum der Build nicht läuft", "de"),
    ("Ho bisogno del rapporto per il cliente", "it"),
    ("Voglio sapere perché la build non è passata", "it"),
]


@pytest.mark.parametrize("sentence, language", SENTENCES)
def test_a_short_real_sentence_is_read_in_its_own_language(sentence, language):
    assert spoken.read(sentence) == language


def test_the_sentence_the_review_found_is_portuguese_not_english():
    assert spoken.read("Preciso do relatório no sistema") == "pt"
    assert spoken.speaking("Preciso do relatório no sistema", project="en") == "pt-BR"


def test_no_word_is_in_two_lexicons():
    shared = {
        (a, b): sorted(spoken._LEXICON[a] & spoken._LEXICON[b])
        for a, b in itertools.combinations(spoken._LEXICON, 2)
    }
    assert {pair: words for pair, words in shared.items() if words} == {}


# the words another language spells alike and uses as often, which the English list once held
@pytest.mark.parametrize("word", ["no", "do", "so", "in", "on", "an", "or", "will", "also", "has"])
def test_the_english_list_holds_no_word_another_language_also_writes(word):
    assert word not in spoken._LEXICON["en"]


@pytest.mark.parametrize("language, word", [
    ("pt", "mas"), ("pt", "se"), ("pt", "tarde"), ("pt", "pelo"), ("es", "es"), ("es", "mi"),
    ("es", "todo"), ("fr", "plus"), ("fr", "comment"), ("fr", "la"), ("fr", "des"),
    ("it", "come"), ("it", "da"), ("it", "sei"), ("it", "il"), ("it", "lo"),
])
def test_no_lexicon_holds_a_word_the_others_also_write(language, word):
    assert word not in spoken._LEXICON[language]


# ── a short message with one foreign word keeps the conversation's language (#1028) ────────────

PT_BEFORE = ["Preciso do relatório no sistema para o cliente, pode ser?"]
EN_BEFORE = ["I need the system to let finance export the reports as CSV, please."]


@pytest.mark.parametrize("sentence", ["Manda o PDF, please", "Manda o PDF, thanks",
                                      "Pode mandar o PDF, please"])
def test_a_portuguese_conversation_keeps_its_language_for_a_short_message_with_one_english_word(
        sentence):
    assert spoken.speaking(sentence, before=PT_BEFORE, project="en") in ("pt-BR", "pt-PT")


def test_the_same_message_with_nothing_before_it_is_read_as_it_says():
    assert spoken.speaking("Manda o PDF, please", before=[], project="en") in (
        "en", "pt-BR", "pt-PT")


def test_a_message_with_enough_evidence_still_changes_the_conversations_language():
    english = "Please send me the report for the client as soon as it is ready"
    assert spoken.speaking(english, before=PT_BEFORE, project="en") == "en"
    assert spoken.speaking("Preciso do relatório pronto para o cliente na sexta",
                           before=EN_BEFORE, project="en") in ("pt-BR", "pt-PT")


# ── a letter two languages write decides nothing (third review of #1103) ──────────────────────
# The French row held `ê`, `ç` and `à`, which Portuguese writes every day ("você", "faço", "à"): each
# one scored French two, and with the shared words gone from the Portuguese list nothing cancelled
# it, so "O que você acha?" was read as French inside a Portuguese conversation.

#: Everyday words of each language with the accented letters it writes, beside its own lexicon.
EVERYDAY = {
    "pt": "você faço preço informação à às também está avô pôr lâmpada português",
    "es": "pingüino vergüenza año señor está también",
    "fr": "très déjà où ça être français noël",
    "it": "è già più città così perché",
    "de": "für über schön straße",
    "en": "",
}


def test_no_letter_is_in_two_rows():
    shared = {
        (a, b): sorted(set(spoken._LETTERS[a]) & set(spoken._LETTERS[b]))
        for a, b in itertools.combinations(spoken._LETTERS, 2)
    }
    assert {pair: letters for pair, letters in shared.items() if letters} == {}


@pytest.mark.parametrize("language", sorted(spoken._LETTERS))
def test_a_letter_one_language_claims_is_written_by_no_other(language):
    claimed = set(spoken._LETTERS[language])
    written = {
        other: sorted(claimed & set(" ".join([*spoken._LEXICON.get(other, ()), EVERYDAY[other]])))
        for other in spoken._LETTERS if other != language
    }
    assert {other: letters for other, letters in written.items() if letters} == {}, (
        f"{language!r} claims letters other languages write")


def test_the_sentences_the_review_found_are_not_french():
    assert spoken.read("O que você acha?") == "pt-BR"
    assert spoken.read("A informação está errada") == "pt"
    assert spoken.read("Como faço para exportar o relatório?") is None, (
        "no word of it says which language: the conversation decides")


@pytest.mark.parametrize("sentence", ["O que você acha?", "Como faço para exportar o relatório?",
                                      "A informação está errada", "Você viu o preço à vista?"])
def test_common_portuguese_in_a_portuguese_conversation_keeps_it_portuguese(sentence):
    assert spoken.speaking(sentence, before=PT_BEFORE, project="en") == "pt-BR"
