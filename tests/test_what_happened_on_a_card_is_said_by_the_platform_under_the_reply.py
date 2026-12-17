"""Asked what happened on a card, the platform says the key lines of its record under the reply,
and the reply never opens with what waits for the person.

SEEN LIVE: the same question on the same card was answered twice, once with nothing of the
workspace's repair, the file or the pass, once with "a dependency file" and no word of who asked for
the pass; both opened with "7 things wait for you". The account reached the role as text to
retell, so the reply was the model's mood; and the day's first answer opens with what waits for the
person whatever they asked.

THE RULES.
  1. The repair (command, failed, files), each pass (who asked, files changed or put back), the
     review's word, the merge and the deploy are said under the reply, in the person's language;
     file names are the record's own.
  2. A line the reply already says word for word is not said again.
  3. A question about a card opens with the answer: no "N things wait for you" first.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import pytest

from beeverforge.lifecycle import record, story
from beeverforge.product import engine
from beeverforge.product.role import read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    deployment,
)
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import ROOM
from tests.test_the_two_lists_are_answered_from_their_own_facts import _ten, told  # noqa: F401
from tests.test_what_happened_on_a_card_is_told_from_its_record import (
    _the_card_of_the_report,
)
from tests.test_what_the_product_owner_says_of_a_card_is_what_the_board_reads import _module


def test_the_key_lines_name_the_repair_the_file_who_asked_and_what_the_pass_put_back():
    lines = story.key_lines(_the_card_of_the_report(), card="107", language="en")

    assert lines[0] == "What the record says happened on #107:"
    text = "\n".join(lines)
    assert "`pip install -r requirements-dev.txt` failed (exit 1)" in text
    assert "the repair changed `requirements-dev.txt`" in text
    assert "Pass 1, asked by the Tech Lead: it put back `requirements-dev.txt` as it was." in text
    assert "The review's word: rejected." in text and "- Merged." in text


def test_the_key_lines_are_said_in_the_persons_language_and_the_files_stay_as_they_are():
    text = "\n".join(story.key_lines(_the_card_of_the_report(), card="107", language="pt-BR"))

    assert "O que o registro diz que aconteceu no #107:" in text
    assert "falhou (saída 1)" in text and "`requirements-dev.txt`" in text
    assert "Passada 1, pedida por the Tech Lead: ela devolveu `requirements-dev.txt` como estava." \
        in text
    assert "A mudança foi integrada." in text and "put back" not in text


def test_a_card_with_nothing_to_say_has_no_lines():
    assert story.key_lines(record.History(rows=()), card="107") == []


def _exchange(project, asked: str, language: str):
    ex = engine.Exchange(project, engine.Message(project=ROOM, conversation="c1", speaker=ADMIN,
                                                 text=asked), module=_module(project))
    ex.lang = language
    ex.ask_again = lambda note: None
    return ex


@pytest.fixture
def the_record(monkeypatch):
    monkeypatch.setattr(record, "keyed_sink", lambda: object())
    monkeypatch.setattr(record, "read", lambda _sink, _project, _card: _the_card_of_the_report())


def test_THE_CONVERSATION_the_reply_to_what_happened_carries_the_records_key_lines(
        deployment, the_record):
    ex = _exchange(deployment, "O que aconteceu no #107?", "pt-BR")
    mood = "O cartão foi mergeado e o deploy falhou."

    reply = str(engine._the_reply(ex, read_answer(mood)))

    assert reply.startswith(mood)
    assert "`requirements-dev.txt`" in reply and "Passada 1, pedida por the Tech Lead" in reply
    assert "falhou (saída 1)" in reply


def test_a_line_the_reply_already_says_is_not_said_twice(deployment, the_record):
    ex = _exchange(deployment, "What happened on #107?", "en")
    own = "Merged."

    reply = str(engine._the_reply(ex, read_answer(f"It went through.\n\n{own}")))

    assert reply.count("Merged.") == 1 and "Pass 1, asked by the Tech Lead" in reply


def test_a_reply_to_anything_else_has_no_account_under_it(deployment, the_record):
    ex = _exchange(deployment, "Thanks, that is clear.", "en")

    assert str(engine._the_reply(ex, read_answer("You are welcome."))) == "You are welcome."


def test_a_question_about_a_card_is_not_opened_with_what_waits_for_the_person(deployment, told):
    jobs = _ten(deployment)
    opens = "THIS IS YOUR FIRST ANSWER OF THE DAY"

    assert opens in told("Thanks, that is clear.", *jobs)
    for asked in ("What happened on #1?", "O que aconteceu no #1?", "Where is #2?",
                  "Has #3 started?"):
        assert opens not in told(asked, *jobs), asked
