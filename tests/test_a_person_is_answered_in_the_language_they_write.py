"""In a session a person is answered, and reads the platform, in the language they write in (#1276,
#1028).

SEEN LIVE: on a project whose language is English a person asked in Portuguese, the role answered
in Portuguese, and the platform held the reply ("another language than their message") and had it
written again in English. The question had one word that only Portuguese writes and none that only
another language does, in fourteen; the reader asks for two, said nothing, and the project's
language was told to the role as the message's.

THE ORDER (`product/language.py`): what the message says; what this person wrote before it here,
newest first; what they wrote elsewhere; and the project's language last, which is then said of
nobody's message and holds back no reply.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from datetime import timedelta

import pytest

from beeverforge.language import spoken
from beeverforge.memory import transcript
from beeverforge.product import engine, language
from tests.a_product_session import ADMIN, Session, git_bed, session  # noqa: F401
from tests.test_a_sessions_reply_is_held_against_what_happened import (
    HERE,
    Scripted,
    on_a_session,
    turn,
)

#: fourteen words, and "Quero" is the only one no other language of the reader's writes
ASKS = {"pt": "Quero poder ordenar as salas pelo número de lugares, das maiores para as mais "
              "pequenas.",
        "en": "The steering group would like to see the rooms by their number of seats, largest "
              "first."}
SAYS = {"pt": "As salas podem ser ordenadas por lugares na página de reservas, e a ordem fica "
              "guardada para quando a pessoa volta. O que não muda é a ordem por nome, que é a "
              "que aparece quando se abre a página.",
        "en": "The rooms can be put in the order of their seats on the bookings page, and the "
              "order is kept for when the person comes back. What does not change is the order by "
              "name, which is the one that is there when the page is opened."}
BOTH_WAYS = [("en", "pt"), ("pt-BR", "en")]


def _speaks(session: Session, declared: str) -> None:
    session.project = session.project.model_copy(update={"language": declared})


def _wrote(session: Session, text: str, *, conversation: str = HERE, at=None) -> None:
    """What this person wrote before, in the record the reader reads."""
    assert transcript.record(session.project, thread=conversation, role="person", text=text,
                             actor=ADMIN, at=(at or session.tick()).isoformat())


def _message(text: str, conversation: str = HERE) -> engine.Message:
    return engine.Message(project="acme", conversation=conversation, speaker=ADMIN, text=text,
                          id="m-now")










def test_a_message_that_says_no_language_is_read_by_what_they_wrote_before(session):
    _speaks(session, "en")
    project = on_a_session(session)
    for text in (ASKS["en"], ASKS["pt"]):
        _wrote(session, text)
    assert language.of_their_words(project, _message("fecha a #7")).startswith("pt"), "newest first"
    _wrote(session, ASKS["en"])
    assert language.of_their_words(project, _message("fecha a #7")) == "en"
    assert language.of_their_words(project, _message(ASKS["pt"])).startswith("pt"), (
        "a message that says it is followed at once")


def test_a_new_conversation_is_read_by_what_they_wrote_elsewhere(session):
    _speaks(session, "en")
    _wrote(session, ASKS["pt"], conversation="another one")
    assert language.of_their_words(on_a_session(session), _message("fecha a #7")).startswith("pt")


def test_when_nothing_says_it_the_projects_is_spoken_and_no_reply_is_held(session):
    _speaks(session, "en")
    project = on_a_session(session)
    assert language.of_their_words(project, _message("fecha a #7")) == ""
    assert language.of_the_turn(project, _message("fecha a #7")) == "en"
    harness = Scripted({"say": SAYS["pt"]})
    assert turn(session, harness, "fecha a #7").text.startswith(SAYS["pt"][:40])
    assert len(harness.heard) == 1
    assert "Answer in the language their message is written in." in harness.heard[0]


def test_a_project_that_never_named_the_setting_is_read_as_one_that_did(session):
    """`product.conversation` is ignored (ADR-0061): the language of a reply is not read from it."""
    _speaks(session, "en")
    assert language.of_the_turn(session.project, _message(ASKS["pt"])).startswith("pt")
    assert language.of_the_turn(on_a_session(session), _message(ASKS["pt"])).startswith("pt")


@pytest.mark.parametrize("text, leans", [
    (ASKS["pt"], "pt"), ("O Hugo disse-te alguma coisa sobre o fornecedor dos painéis?", "pt"),
    ("Com que antecedência sai o lembrete por e-mail?", "pt"),
    # two languages, none, and too few words to say
    ("Quero o backlog, the roadmap, o dashboard semanal completo", None),
    ("Dashboard semanal, export, backlog, roadmap, sprint, deploy", None), ("quero já", None),
])
def test_a_long_message_leans_to_the_one_language_it_has_any_word_of(text, leans):
    found = spoken.leaning(text)
    assert (found or "").partition("-")[0] == (leans or ""), found


def test_the_day_before_is_not_newer(session):
    """The order is the record's, and not the order of the languages."""
    _speaks(session, "en")
    _wrote(session, ASKS["en"])
    _wrote(session, ASKS["pt"], at=session.clock - timedelta(days=1))
    assert language.of_their_words(on_a_session(session), _message("ok #12")) == "en"
