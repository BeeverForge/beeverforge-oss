"""A word or a letter another language writes is no evidence of a language (review of #1081).

MEASURED ON THE REVIEW'S THREE MESSAGES, on a Brazilian project: "Erro no relatório" and "O filtro do
relatório no painel sumiu" were read as English, "Erro da nota" as Italian, and the person was
answered in that language. `no`, `do` and `da` are the commonest Portuguese contractions, and the
English and Italian rows of `language/spoken.py` claimed them.

Taking three words out mends three words. The rule is pinned here instead: A CLAIM COUNTS ONLY WHEN
NO OTHER LANGUAGE OF THE LIST WRITES IT, where "writes" is the language's claims and its everyday
words (`spoken._EVERYDAY`), with their accents or without. The same holds for a letter.

What the tests read: the three messages through a whole turn; short everyday messages of each
language, none of which may count for another; the rule, worked out again here from the tables; and
the claims that count for nobody, by name, so that the next one somebody adds is seen.
"""

from __future__ import annotations

import itertools
import unicodedata
from types import SimpleNamespace

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.language import spoken
from beeverforge.memory import transcript
from beeverforge.product import engine, voice

LANGUAGES = sorted(spoken._LEXICON)

#: The review's scenarios, word for word.
REVIEW = ["Erro no relatório", "O filtro do relatório no painel sumiu", "Erro da nota"]

#: Short messages of two to six words, as people send them, by the language they are written in.
#: Several were read as another language before the rule: "Erro das notas" and "Se der erro" as
#: German, "Quando for possível" as English, "Buenos dias" and "La sua richiesta" as Portuguese,
#: "Invia ai clienti" as French, "Riunione alle dieci" and "Depuis hier" as German, "Limit per
#: user" as Italian.
EVERYDAY = {
    "pt": ["Erro no relatório", "Erro da nota", "Erro das notas", "Se der erro",
           "Quando for possível", "Se for preciso", "Falha no login",
           "Preciso do relatório no sistema", "Você viu o preço à vista?",
           "Como faço para exportar o relatório?", "O que você acha?", "Bom dia",
           "A fatura do cliente sumiu", "O total da nota fiscal", "Me ajuda com isso",
           "Erro ao salvar o pedido", "Um erro no cadastro", "Um par de dias", "A lei mudou",
           "Ai sim", "Deu certo", "Sem data ainda"],
    "es": ["Error en el informe", "El filtro del informe desapareció", "No puedo entrar",
           "Hay un error en la factura", "Falta el campo de fecha", "Buenos días", "Buenos dias",
           "Me ayudas con esto", "El botón no funciona", "No me deja guardar",
           "Se cayó el sistema", "Una cosa mas", "Zona sur", "La prima del seguro", "Es mio",
           "Sin fecha todavía"],
    "it": ["Errore nel rapporto", "La sua richiesta", "Il filtro del rapporto è sparito",
           "Non riesco ad entrare", "Manca il campo della data", "Mi aiuti con questo",
           "Il pulsante non funziona", "Quando sarà pronto", "Errore da correggere",
           "Riunione alle dieci", "Invia ai clienti", "La voce di menu", "Però non funziona",
           "Qual è il problema", "Senza data ancora", "Ciao a tutti"],
    "fr": ["Erreur dans le rapport", "Le filtre du rapport a disparu", "Je ne peux pas entrer",
           "Il y a une erreur", "Il manque le champ date", "Aide-moi avec ça",
           "Le bouton ne marche pas", "J'ai eu un problème", "Le but du projet", "Depuis hier",
           "Les clients attendent", "Sur la page", "Par exemple", "Pas de date encore",
           "Quel est le problème", "Ciao à tous"],
    "de": ["Fehler im Bericht", "Der Filter ist weg", "Ich kann mich nicht anmelden",
           "Um die Ecke gedacht", "Das Feld fehlt", "Hilf mir damit", "Der Knopf geht nicht",
           "Was ist los", "Hier ist der Fehler", "Alle Felder fehlen", "Ich bin dran",
           "Der Bericht war leer", "Noch kein Datum", "Die IT ist dran", "Ciao zusammen"],
    "en": ["Error in the report", "The filter is gone", "I cannot log in", "Move it to the bin",
           "The date field is missing", "Help me with this", "The button does not work",
           "No way to save", "Do it again", "So what now", "Limit per user", "AI summary",
           "The job dies silently", "No date yet", "For the record"],
}
MESSAGES = [(code, message) for code in LANGUAGES for message in EVERYDAY[code]]


def _bare(word: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", word) if not unicodedata.combining(ch))


def _writes(code: str) -> set[str]:
    """Every word a language writes, with its accents and without: worked out here from the tables,
    not asked of `spoken._evidence`."""
    words = set(spoken._LEXICON[code]) | set(spoken._EVERYDAY[code])
    return words | {_bare(word) for word in words}


def _spells(code: str) -> set[str]:
    return set(spoken._LETTERS[code]) | set(spoken._ACCENTS[code])


# ── the review's three messages ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("message", REVIEW)
def test_a_message_of_the_review_is_read_as_no_other_language(message):
    assert spoken.read(message) in (None, "pt", "pt-BR")
    assert spoken.speaking(message, project="pt-BR") == "pt-BR"
    assert spoken.speaking(message, project="pt-PT") == "pt-PT"


def _project(language: str) -> Project:
    return Project(name="books", repo_path="/t", language=language, channel_id="C0OPS",
                   product=ProductConfig(docs_repo="a/b", channel_id="C0PROD", agent_name="Nina"))


class _Blind:
    """A module that cannot see the product: what the turn then says is the platform's own
    sentence, in the language the turn was held in."""

    project = None

    def settle_acceptance(self, text):
        return None

    def confirmed(self, reply, *, proposal):
        return "neither"

    def close_decisions_answered(self, *, channel=""):
        return 0

    def context(self, **_kw):
        return SimpleNamespace(available=False, reason="x", corpus=None)

    def release(self):
        pass


@pytest.fixture
def nothing_said_before(monkeypatch):
    """A conversation's first message: nothing earlier can lend it a language."""
    monkeypatch.setattr(transcript, "record", lambda *a, **k: "ts1")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    monkeypatch.setattr(transcript, "recent_window",
                        lambda *a, **k: transcript.Window(turns=[]))


@pytest.mark.parametrize("message", REVIEW)
def test_a_brazilian_project_answers_the_reviews_message_in_portuguese(
        message, nothing_said_before):
    asked = engine.Message(project="books", conversation="C0PROD", room="C0PROD",
                           speaker="U1", text=message)

    replies = engine.turn(_project("pt-BR"), asked, module=_Blind())

    assert voice.unavailable(language="pt-BR") != voice.unavailable(language="en")
    assert replies[-1].text == voice.unavailable(language="pt-BR")


# ── short everyday messages ──────────────────────────────────────────────────────────────────

def test_the_messages_are_short_and_every_language_has_some():
    assert all(2 <= len(spoken._WORDS.findall(message)) <= 6 for _code, message in MESSAGES)
    assert all(len(EVERYDAY[code]) >= 15 for code in LANGUAGES)


@pytest.mark.parametrize("code, message", MESSAGES)
def test_a_short_message_is_never_read_as_another_language(code, message):
    read = spoken.read(message)

    assert read is None or read.split("-")[0] == code, f"{message!r} is {code}, read as {read}"


@pytest.mark.parametrize("code, message", MESSAGES)
def test_no_word_or_letter_of_a_message_counts_for_another_language(code, message):
    """Stricter than the reading: a point for another language is a wrong answer waiting for a
    message one word shorter."""
    score = spoken._score(message)

    assert {other: n for other, n in score.items() if other != code and n} == {}, message


@pytest.mark.parametrize("message", ["Erro no relatório", "Erro da nota", "Se der erro"])
def test_a_first_message_with_no_evidence_takes_the_projects_language(message):
    assert spoken.read(message) is None
    assert spoken.speaking(message, project="pt-BR") == "pt-BR"
    assert spoken.speaking(message, before=["I need the export, please, and the report with it."],
                           project="pt-BR") == "en", "the conversation decides before the project"


# ── the rule, worked out from the tables ─────────────────────────────────────────────────────

@pytest.mark.parametrize("code, other", list(itertools.permutations(LANGUAGES, 2)))
def test_no_word_that_counts_for_a_language_is_written_by_another(code, other):
    assert sorted(spoken._COUNTED[code] & _writes(other)) == []


@pytest.mark.parametrize("code, other", list(itertools.permutations(LANGUAGES, 2)))
def test_no_letter_that_counts_for_a_language_is_written_by_another(code, other):
    assert sorted(set(spoken._MARKS[code]) & _spells(other)) == []


@pytest.mark.parametrize("code", LANGUAGES)
def test_every_letter_only_one_language_writes_counts_for_it(code):
    others = set().union(*(_spells(other) for other in LANGUAGES if other != code))

    assert set(spoken._MARKS[code]) == _spells(code) - others


def test_the_letters_that_count_are_these():
    assert {code: "".join(sorted(marks)) for code, marks in spoken._MARKS.items()} == {
        "en": "", "pt": "ãõ", "es": "¡¿ñ", "fr": "æëîïûÿœ", "de": "ßäö", "it": "ìò"}


def test_a_claim_counts_exactly_when_no_other_language_writes_it():
    for code in LANGUAGES:
        others = set().union(*(_writes(other) for other in LANGUAGES if other != code))
        assert spoken._COUNTED[code] == spoken._LEXICON[code] - others, code


def test_every_language_has_everyday_words_and_keeps_most_of_its_claims():
    assert sorted(spoken._EVERYDAY) == sorted(spoken._ACCENTS) == LANGUAGES
    for code in LANGUAGES:
        assert len(spoken._EVERYDAY[code]) > 150, code
        assert len(spoken._COUNTED[code]) > 40, f"{code} has too little left to be recognised by"


#: THE CLAIMS THAT COUNT FOR NOBODY, and who else writes each. A row of `spoken._LEXICON` should
#: not hold one: it is listed, so it reads as evidence, and it is none. They are named here so
#: that the next one fails this test where its author sees it: take the word out of the row, or
#: say here who else writes it. The list only shrinks when a row is cleaned.
COUNT_FOR_NOBODY = {
    "en": {"but": ["fr"], "for": ["pt"], "it": ["de", "it"], "show": ["pt"]},
    "pt": {"aqui": ["es"], "dia": ["es"], "dias": ["es"], "eu": ["fr"], "qual": ["it"],
           "queria": ["es"], "sua": ["it"], "um": ["de"], "uns": ["de"], "voce": ["it"]},
    "es": {"los": ["de"], "pero": ["it"]},
    "fr": {"ai": ["en", "it", "pt"], "ce": ["it"], "les": ["es"], "par": ["es", "pt"],
           "quel": ["it"], "sa": ["it"], "sur": ["es"]},
    "de": {"alle": ["it"], "bin": ["en"], "das": ["pt"], "der": ["pt"], "die": ["en"],
           "dies": ["en"], "hier": ["fr"], "war": ["en"]},
    "it": {"ciao": ["de", "fr"], "cosa": ["es"], "lei": ["pt"], "mio": ["es"], "per": ["en"],
           "prima": ["es"], "uno": ["es"]},
}


def test_the_claims_that_count_for_nobody_are_the_ones_named_here():
    found = {
        code: {word: [other for other in LANGUAGES if other != code and word in _writes(other)]
               for word in sorted(spoken._LEXICON[code] - spoken._COUNTED[code])}
        for code in LANGUAGES
    }

    assert found == COUNT_FOR_NOBODY


@pytest.mark.parametrize("word", ["no", "do", "da", "das", "der", "for", "ai", "per", "los"])
def test_a_word_two_languages_write_scores_for_none(word):
    assert set(spoken._score(word).values()) == {0}


# ── the accents people leave out ─────────────────────────────────────────────────────────────

def test_a_spelling_without_its_accents_is_no_evidence_and_the_accented_one_is():
    # "días" is Spanish and typed "dias" every day, so `dia` and `dias` say nothing of Portuguese
    assert spoken._score("dias")["pt"] == 0 and spoken.read("Buenos dias") in (None, "es")
    # only a Portuguese types `já`, although `ja` is German
    assert spoken._score("já")["pt"] == 1 and spoken._score("ja") == dict.fromkeys(LANGUAGES, 0)
    # and only a Spaniard `aquí`, although `aqui` is Portuguese
    assert spoken._score("aquí")["es"] == 1 and spoken._score("aqui")["pt"] == 0


# ── what is left is enough ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("message, code", [
    ("Preciso que o sistema exporte isso", "pt"),
    ("Necesito el informe para usted", "es"),
    ("Ho bisogno del rapporto", "it"),
    ("J'ai besoin du rapport, merci", "fr"),
    ("Ich brauche den Bericht", "de"),
    ("I need the report", "en"),
    ("Não funciona", "pt"),
    ("Mañana lo miro", "es"),
    ("Però non funziona", "it"),
    ("Noël approche", "fr"),
    ("Größe ändern", "de"),
])
def test_a_message_with_evidence_is_still_read_in_its_language(message, code):
    assert spoken.read(message) == code
