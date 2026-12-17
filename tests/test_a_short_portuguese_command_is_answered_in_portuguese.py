"""A short Portuguese command is answered in Portuguese, and a message whose words do not say is
answered in the language its person writes in before the project's.

WHAT HAPPENED (a test product). "Mete o #41 no fim da fila e faz o #92 esperar pelo #93." opened a
new conversation and was answered in English. Two causes:
  1. the language reader counted no word of it for Portuguese: "mete", "faz", "fim", "fila",
     "esperar", "pelo" — the verbs and words a product owner writes to order a queue — were not
     known to it, and a message of eleven words needs two;
  2. a message whose words do not say takes the conversation's earlier messages, and a NEW
     conversation has none: it fell to the project's language, English, though the same person had
     written Portuguese in every conversation before.

THE RULES.
  1. The short commands a product owner writes are read in their language, both ways, and English
     is never read as Portuguese.
  2. When the message and its conversation do not say, the language the person last wrote in, in
     their earlier conversations, comes before the project's; then the project's.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.language import spoken
from beeverforge.memory import transcript
from beeverforge.product import engine, language

THE_MESSAGE = "Mete o #41 no fim da fila e faz o #92 esperar pelo #93."

PORTUGUESE = [
    THE_MESSAGE,
    "Mete o #41 na fila",
    "Mete o #12 antes do #7",
    "Mete o #41 no fim",
    "Põe o #28 em primeiro",
    "Faz o #92 esperar pelo #93",
    "Tira o #5 da fila",
    "Passa o #7 para o fim da fila",
    "O #41 vai para o fim da fila",
    "Faz o #9 esperar pelo #8 e mete o #10 na fila",
    "Bota o #3 no topo da fila",
    "Começa pelo #14",
    "Aprova o #11",
    "Coloca o #5 em primeiro lugar na fila",
]
ENGLISH = [
    "Put #41 at the end of the queue and make #92 wait for #93.",
    "Put #41 in the queue",
    "Put #28 first",
    "Move #3 after #4",
    "Make #92 wait for #93",
    "Take #5 out of the queue",
    "Approve #11",
    "Start with #14",
    "Queue #12 before #7",
    "Send #41 to the end",
    "Move #7 to the end of the queue",
    "Bump #9 to the top",
    "Let #12 go first",
    "Remove #20 from the queue and put #21 in its place",
    "Wait for #5 before #6",
    "Drop #3 from the queue",
]


@pytest.mark.parametrize("text", PORTUGUESE)
def test_a_short_portuguese_command_is_read_as_portuguese(text):
    found = spoken.read(text)

    assert found is not None and found.startswith("pt"), (text, found)


@pytest.mark.parametrize("text", ENGLISH)
def test_a_short_english_command_is_read_as_english(text):
    assert spoken.read(text) == "en", text


@pytest.mark.parametrize("text", ENGLISH + [
    "Fix the login page", "Show me the queue", "Update the faz module", "The fila column",
    "Please put the meeting notes in the wiki", "What is the status of #12?"])
def test_english_is_never_read_as_portuguese(text):
    found = spoken.read(text)

    assert found is None or not found.startswith("pt"), (text, found)


@pytest.mark.parametrize("text", [
    "Mete el #12 en la fila", "Pon el #41 al final de la fila y haz que el #92 espere al #93",
    "Hay que esperar al #5", "Tira el #5 de la cola", "Metti il #41 in fondo alla fila",
    "Mueve el #3 o el #4 a la fila", "#3 o #4"])
def test_a_word_portuguese_shares_with_spanish_or_italian_reads_none_of_them_as_portuguese(text):
    """"mete", "fila", "esperar", "tira" are Spanish or Italian too: what tells a Portuguese
    command is its article before the card ("mete o #12"), never after one ("#3 o #4": "or")."""
    found = spoken.read(text)

    assert found is None or not found.startswith("pt"), (text, found)


def test_THE_CONVERSATION_is_answered_in_portuguese_in_an_english_project():
    assert spoken.speaking(THE_MESSAGE, project="en") == "pt-BR"


# ── 2. the person's own language before the project's ─────────────────────────────────────────────

def _row(thread: str, actor: str, text: str, ts: str, role: str = "person") -> dict:
    return {"ticket": thread, "role": role, "ts": ts, "extra": {"text": text, "actor": actor}}


@pytest.fixture
def their_rows(monkeypatch):
    """Every row of the product's conversations — a test sets `.rows`; this conversation's own
    earlier turns are `.here`."""
    held = SimpleNamespace(rows=[], here=[])
    monkeypatch.setattr(transcript, "rows", lambda project, limit=0: (list(held.rows), False))
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: list(held.here))
    return held


def _project(lang: str = "en"):
    return SimpleNamespace(name="podbeam", language=lang, recorded_language="", portuguese="")


def _message(text: str, speaker: str = "ana") -> engine.Message:
    return engine.Message(project="podbeam", conversation="new-one", room="", speaker=speaker,
                          text=text)


def test_a_new_conversation_takes_the_language_its_person_last_wrote_in(their_rows):
    their_rows.rows = [
        _row("older", "ana", "Preciso que o relatório saia em CSV para o financeiro.", "1"),
        _row("older", "ana", "Obrigada, está ótimo.", "2"),
        _row("other", "rui", "Please add the totals to the report.", "3")]

    assert language.of_the_turn(_project("en"), _message("ok")) == "pt-BR"


def test_the_newest_language_the_person_wrote_in_wins(their_rows):
    their_rows.rows = [
        _row("older", "ana", "Preciso que o relatório saia em CSV para o financeiro.", "1"),
        _row("later", "ana", "Please add the totals to the monthly report as well.", "2")]

    assert language.of_the_turn(_project("pt-BR"), _message("ok")) == "en"


def test_somebody_elses_words_and_the_platforms_are_not_the_persons(their_rows):
    their_rows.rows = [
        _row("other", "rui", "Preciso que o relatório saia em CSV para o financeiro.", "1"),
        _row("older", "ana", "Preciso que o relatório saia em CSV para o financeiro.", "2",
             role="agent")]

    assert language.of_the_turn(_project("en"), _message("ok")) == "en"


def test_the_conversations_own_words_come_before_the_persons_others(their_rows):
    their_rows.here = [transcript.Turn(role="person", text="Please add the totals as well.")]
    their_rows.rows = [
        _row("older", "ana", "Preciso que o relatório saia em CSV para o financeiro.", "1")]

    assert language.of_the_turn(_project("pt-BR"), _message("ok")) == "en"


def test_a_message_that_says_its_language_needs_nobody_elses(their_rows):
    their_rows.rows = [
        _row("older", "ana", "Please add the totals to the monthly report as well.", "1")]

    assert language.of_the_turn(_project("en"), _message(THE_MESSAGE)) == "pt-BR"


def test_with_nothing_the_person_wrote_the_projects_language_is_spoken(their_rows):
    assert language.of_the_turn(_project("pt-PT"), _message("ok")) == "pt-PT"


def test_an_unreadable_record_falls_to_the_projects_language(monkeypatch):
    def broken(project, limit=0):
        raise RuntimeError("the store is down")

    monkeypatch.setattr(transcript, "rows", broken)
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])

    assert language.of_the_turn(_project("en"), _message("ok")) == "en"
