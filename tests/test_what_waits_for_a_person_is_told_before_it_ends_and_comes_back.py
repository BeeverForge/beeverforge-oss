"""What the classic role puts in front of a person waits two hours. They are told before the two
hours end, once, and what it was comes back as it was afterwards, whatever restarted in between
(#1270) — the way a session's proposal does .

THE DEFECT. A proposal that expired was offered again only by the process that had staged it, and a
card's question that expired was gone with its draft: the answer that came late started the card
over, from nothing. Nobody was told that the time was running out.
"""

# ruff: noqa: F811 — the fixtures are imported to be used by name
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest

from beeverforge.memory import messages, transcript
from beeverforge.product import cards, last_asked, showings, staging, voice
from beeverforge.product.role import ProductAnswer, RequirementDraft
from beeverforge.roles import session as sessions
from beeverforge.runtime.temporal import activities
from tests.a_product_session import said  # noqa: F401
from tests.test_what_the_role_waits_for_survives_a_restart import (  # noqa: F401
    ADMIN,
    ANSWER,
    ASK,
    GESTURE,
    GOOD,
    KEY,
    LANG,
    NAME,
    PLAIN,
    _past_every_deadline,
    _project,
    _Role,
    _say,
    store,
)

TITLE = GOOD["title"]
MINE = staging.key_for(KEY, ADMIN)
MINUTE = timedelta(minutes=1)


def _restarted() -> None:
    """The worker's memory, gone with its process."""
    staging._reset_for_tests()
    cards._OPEN.clear()


def _a_round(monkeypatch, minutes: float) -> int:
    """The hourly round, `minutes` from now."""
    ending, told, now = showings.ending, showings.told, datetime.now(UTC) + minutes * MINUTE
    with monkeypatch.context() as clock:
        clock.setattr(showings, "ending", lambda project: ending(project, now=now))
        clock.setattr(showings, "told", lambda *a: told(*a, now=now))
        return activities._the_showings_that_end(_project())


def _a_draft(title: str) -> dict:
    return {"kind": "draft", "channel": KEY, "answer": ProductAnswer(
        ok=True, draft=RequirementDraft(title=title, must_be_true=["o CSV sai"]))}


# ── told before it ends ─────────────────────────────────────────────────────────────────────────

def test_a_proposal_is_told_before_its_time_ends_once_where_it_was_shown(said, monkeypatch):
    _say(_Role(GOOD), GESTURE)

    assert _a_round(monkeypatch, 30) == 0 and said == []
    assert _a_round(monkeypatch, 60) == 1
    [one] = said
    assert one["conversation"] == KEY and one["asks"] == ""
    assert f"“{TITLE}” espera pelo seu sim até às" in one["text"]
    assert _a_round(monkeypatch, 90) == 0 and len(said) == 1


def test_a_cards_question_is_told_before_its_time_ends(said, monkeypatch):
    _say(_Role(GOOD, GOOD, blocks=2), GESTURE)

    assert _a_round(monkeypatch, 60) == 1
    assert "A pergunta que fiz sobre o cartão" in said[0]["text"] and TITLE in said[0]["text"]
    assert "retomar o cartão" in said[0]["text"]


def test_one_that_ended_while_no_round_ran_is_told_after(said, monkeypatch):
    _say(_Role(GOOD), GESTURE)

    assert _a_round(monkeypatch, 150) == 1 and "deixou de esperar" in said[0]["text"]
    assert _a_round(monkeypatch, 60 * 27) == 0


@pytest.mark.parametrize("answer", ["sim", "não"])
def test_one_that_was_answered_is_not_told(said, monkeypatch, answer):
    role = _Role(GOOD)
    _say(role, GESTURE)
    _say(role, answer)

    assert _a_round(monkeypatch, 60) == 0 and said == []


def test_a_question_that_was_answered_is_not_told(said, monkeypatch):
    role = _Role(GOOD, GOOD, GOOD, blocks=2)
    _say(role, GESTURE)
    _say(role, ANSWER)

    assert _a_round(monkeypatch, 60) == 1 and "proposta" in said[0]["text"], (
        "what waits now is the card its answer wrote")


def test_the_yes_written_after_the_telling_is_still_the_yes(said, monkeypatch):
    role = _Role(GOOD)
    _say(role, GESTURE)
    _a_round(monkeypatch, 60)
    row = {"role": "agent", "extra": {"text": said[0]["text"],
                                      transcript.ASKS_MARK: last_asked.SAID}}
    assert last_asked.asks_nothing(row)
    _say(role, "sim")
    assert [f["title"] for f in role.filed] == [TITLE]


def test_a_project_whose_role_is_a_session_is_told_of_its_own_alone(said, monkeypatch):
    _say(_Role(GOOD), GESTURE)
    monkeypatch.setattr(sessions, "chosen", lambda project: True)

    assert _a_round(monkeypatch, 60) == 0 and said == []


@pytest.mark.parametrize("language", ["pt-BR", "en"])
def test_every_sentence_names_it_and_asks_nothing(language):
    told = [voice.stops_waiting(title="X", until="17:00", over=over, question=question,
                                language=language)
            for over in (False, True) for question in (False, True)]
    told.append(voice.card_question_ended(title="X", language=language))

    assert len(set(told)) == 5 and not [t for t in told if "?" in t or "X" not in t]
    assert all("17:00" in t for t in told[:4])


# ── it comes back, whatever restarted ───────────────────────────────────────────────────────────

def test_a_card_that_expired_comes_back_word_for_word_after_a_restart():
    role = _Role(GOOD)
    _say(role, GESTURE)
    card = staging.pending_for(MINE, project=_project())["card"]
    with _past_every_deadline():
        _restarted()
        heard = _say(role, "quantos cartões temos?")
        assert heard.startswith(PLAIN) and heard.count(TITLE) == 1 and "registrar" in heard
        _restarted()
        assert _say(role, "e quantos estão feitos?") == PLAIN, "said once, whoever answers"
        back = _say(role, "registrar")
        assert card in back and TITLE in back
        assert staging.pending_for(MINE, project=_project())["card"] == card
        _restarted()
        _say(role, "sim")
    assert [f["card"] for f in role.filed] == [card]


def test_a_requirement_that_something_took_the_place_of_comes_back_after_a_restart():
    project = _project()
    staging.remember(MINE, _a_draft("Exportar em CSV"), project=project, person=ADMIN)
    notice = staging.remember(MINE, {"kind": "close", "number": 3, "channel": KEY},
                              project=project, person=ADMIN, lang=LANG)
    assert "Exportar em CSV" in notice
    _restarted()
    key, entry, why, mentioned = staging.peek_lapsed(KEY, person=ADMIN, project=project)

    assert (key, why, mentioned) == (MINE, "set_aside", False)
    assert entry["answer"].draft.must_be_true == ["o CSV sai"]
    staging.take_lapsed(KEY, person=ADMIN, project=project)
    _restarted()
    assert staging.peek_lapsed(KEY, person=ADMIN, project=project) is None, "offered twice"


def test_the_one_set_aside_by_the_text_that_came_back_is_kept_too():
    project = _project()
    staging.remember(MINE, _a_draft("Novo"), project=project, person=ADMIN)
    assert staging.set_aside(MINE, staging.pending_for(MINE, project=project), project=project)
    staging.remember(MINE, _a_draft("Antigo"), project=project, person=ADMIN)
    _restarted()

    assert staging.title_of(staging.peek_lapsed(KEY, person=ADMIN, project=project)[1]) == "Novo"


def test_a_text_set_aside_is_kept_while_a_new_one_waits():
    project = _project()
    staging.remember(MINE, _a_draft("Antigo"), project=project, person=ADMIN)
    staging.remember(MINE, {"kind": "close", "number": 3}, project=project, person=ADMIN)
    staging.remember(MINE, _a_draft("Novo"), project=project, person=ADMIN)
    _restarted()

    assert staging.title_of(staging.peek_lapsed(KEY, person=ADMIN, project=project)[1]) == "Antigo"


@pytest.mark.parametrize("answer", ["approve", "reject"])
def test_one_a_person_decided_is_never_offered_again(answer):
    project = _project()
    staging.remember(MINE, _a_draft("Exportar"), project=project, person=ADMIN)
    entry = staging.pending_for(MINE, project=project)
    messages.answer(NAME, token=staging.proposal_token(MINE, entry), answer=answer)
    _restarted()

    assert staging.peek_lapsed(KEY, person=ADMIN, project=project) is None


def test_somebody_elses_is_not_offered_and_neither_is_one_of_last_month(monkeypatch):
    project = _project()
    staging.remember(MINE, _a_draft("Exportar"), project=project, person=ADMIN)
    with _past_every_deadline():
        staging.pending_for(MINE, project=project)
    _restarted()
    assert staging.peek_lapsed(KEY, person="U2", project=project) is None
    assert staging.peek_lapsed(KEY, person=ADMIN, project=project)
    monkeypatch.setattr(staging, "LAPSED_KEPT_S", -1)
    assert staging.peek_lapsed(KEY, person=ADMIN, project=project) is None


def test_a_store_that_cannot_be_read_leaves_this_processs_copy(monkeypatch, caplog):
    staging._LAPSED[MINE] = (_a_draft("Exportar"), "expired", False)
    monkeypatch.setattr(messages, "read", lambda *a, **k: 1 / 0)
    with caplog.at_level(logging.INFO):
        assert staging.peek_lapsed(KEY, project=_project(), person=ADMIN)[0] == MINE


def test_a_question_that_ended_is_said_once_and_asked_again_with_its_draft():
    role = _Role(GOOD, GOOD, GOOD, blocks=2)
    _say(role, GESTURE)
    with _past_every_deadline():
        _restarted()
        heard = _say(role, "quantos cartões temos?")
        assert heard.startswith(PLAIN) and voice.card_question_ended(
            title=TITLE, language=LANG) in heard
        _restarted()
        assert _say(role, "e quantos estão feitos?") == PLAIN
        drafted = len(role.prompts)
        assert _say(role, "retomar o cartão") == voice.card_needs(ask=ASK, language=LANG)
        assert len(role.prompts) == drafted, "no model is paid to ask it again"
        offered = _say(role, ANSWER)
    assert TITLE in offered and len(role.prompts) == drafted + 1, "one redraft, not a new card"
    assert ANSWER in role.prompts[-1] and GOOD["objective"] in role.prompts[-1]


def test_a_question_that_was_answered_or_declined_does_not_come_back():
    role = _Role(GOOD, GOOD, blocks=2)
    _say(role, GESTURE)
    _say(role, "não")
    with _past_every_deadline():
        assert cards.ended_question(MINE, project=_project()) is None
        assert _say(role, "retomar o cartão") == PLAIN
    assert cards.ended_question(MINE) is None


def test_a_question_of_last_month_and_a_store_nobody_can_read_are_no_question(monkeypatch):
    _say(_Role(GOOD, GOOD, blocks=2), GESTURE)
    with _past_every_deadline():
        cards.held_question(MINE, project=_project())
    assert cards.ended_question(MINE, project=_project())[1] is False
    with monkeypatch.context() as old:
        old.setattr(staging, "LAPSED_KEPT_S", -1)
        assert cards.ended_question(MINE, project=_project()) is None
    monkeypatch.setattr(messages, "held", lambda *a, **k: 1 / 0)
    assert cards.ended_question(MINE, project=_project()) is None


@pytest.mark.parametrize("text, goes", [
    ("retomar o cartão", True), ("Retomar.", True), ("continuar com o cartão", True),
    ("go on with the card", True), ("resume", True), ("continua a chover", False),
    ("retomar o cartão 12 amanhã", False), ("go on holiday", False), ("", False)])
def test_which_words_go_on_with_it(text, goes):
    assert staging.goes_on(text) is goes


def test_only_a_text_is_kept_and_only_once_asked_for():
    assert not staging.set_aside(MINE, {"kind": "close", "number": 3})
    assert staging._has_a_text({"kind": "ticket", "title": "T", "card": "## x"})
    assert not staging._has_a_text({"kind": "ticket", "title": "T"})
