"""Asked what needs a business review, or what needs tech intervention, the product owner is handed
the facts of THAT list, whole, composed by the platform: the count is the list's count, every item
has its line, and nothing that is not on the list is added.

SEEN LIVE: the list held ten items and the role said "7 things wait for you", named a card that is
not on it, left out a requirement and three notices, and, asked about the board's column (empty),
answered with the operators' notices and said that some items could not be detailed "under
Blocked". The two lists had one sweep for both names, anchored on a verb, so no question reached it.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import blockers, blockers_told, clock, intents, outside, parked
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)
from tests.test_every_blocker_of_a_product_is_one_list import ADMIN, _card, _job
from tests.test_the_product_owner_knows_what_holds_the_product import NOW

BUSINESS = [
    "O que precisa de uma revisão de negócio?", "O que precisa de revisão de negócio?",
    "What needs a business review?", "What is in Needs Business Review?",
    "O que está em needs action?", "O que está bloqueado?", "What is blocked?",
    "What needs me?", "o que precisa de mim", "Quais são os impedimentos?",
]
TECH = [
    "O que precisa de intervenção técnica?", "What needs tech intervention?",
    "What is in Needs Tech Intervention?", "O que está parado na fábrica?",
    "What is stuck in the factory?",
]
NOT_A_QUESTION = [
    "Unblock #12.", "The export is blocked on the vendor.", "Desbloqueia o #12.",
    "Mark #4 as needing a business review.", "Where is #7?", "What is the status of #7?",
]


@pytest.mark.parametrize("text", BUSINESS)
def test_a_question_about_the_business_review_list_is_recognised(text):
    assert intents.asks_what_needs(text) == intents.BUSINESS_REVIEW, text


@pytest.mark.parametrize("text", TECH)
def test_a_question_about_the_tech_intervention_column_is_recognised(text):
    assert intents.asks_what_needs(text) == intents.TECH_INTERVENTION, text


@pytest.mark.parametrize("text", NOT_A_QUESTION)
def test_anything_else_asks_about_neither_list(text):
    assert intents.asks_what_needs(text) == "", text


def test_a_question_is_not_the_sweep_and_an_instruction_still_is():
    assert intents.match_intent("O que precisa de uma revisão de negócio?") is None
    assert intents.match_intent("What needs tech intervention?") is None
    assert intents.match_intent("Check what needs tech intervention?") is None
    assert intents.match_intent("Vê o que precisa de revisão de negócio?") is None
    assert intents.match_intent("olha o needs action")[0] == "needs_action"


@pytest.fixture
def told(deployment, monkeypatch):
    monkeypatch.setattr(clock, "current", lambda: NOW)
    from beeverforge.memory import transcript

    monkeypatch.setattr(transcript, "rows_of", lambda _p, _t: [])
    monkeypatch.setattr(blockers, "_with_their_reviews", lambda _p, rows: rows)

    def made(question: str, *jobs, model=None, language: str | None = None) -> str:
        monkeypatch.setattr(parked, "_jobs", lambda: list(jobs))
        if language:
            deployment.language = language
        module = SimpleNamespace(project=deployment, _facts_for=ADMIN, _facts_via="panel",
                                 _conversation="conv", _question=question, mounts=lambda: [],
                                 _product_model=model)
        return "\n".join(blockers_told.for_the_role(module))

    return made


def _ten(deployment):
    """The live list: four cards, one requirement-less set of notices as requests outside, and
    enough of them to pass the cut."""
    stopped = [_card(deployment, f"Stopped card {n}") for n in range(4)]
    for n in range(blockers_told.TOLD + 4):
        outside.needed(deployment, what=f"outside action number {n}", who="the network team",
                       by="x")
    return [_job(c) for c in stopped]


@pytest.mark.parametrize("question", [BUSINESS[0], BUSINESS[2], BUSINESS[4], BUSINESS[5]])
def test_the_whole_list_is_handed_to_the_turn_that_asks_for_it(deployment, told, question,
                                                               monkeypatch):
    jobs = _ten(deployment)
    monkeypatch.setattr(parked, "_jobs", lambda: list(jobs))
    read = blockers.now(deployment, language=deployment.language, repositories={}, by=blockers_told._reader(
        SimpleNamespace(project=deployment, _facts_for=ADMIN, _facts_via="panel")))
    said = told(question, *jobs)
    n = len(read.items)
    assert n > blockers_told.TOLD
    assert f"COUNT: {n} item(s) on Needs Business Review" in said
    assert sum(line.startswith("- ") for line in said.splitlines()) == n
    for i in range(blockers_told.TOLD + 4):
        assert f"outside action number {i}" in said
    assert "…and" not in said and "Blocked" not in said and "could not detail" not in said
    assert "Needs Business Review" in said


def test_nothing_that_is_not_on_the_list_is_added(deployment, told):
    said = told("What needs a business review?")
    assert "MARKED DONE" not in said and "Requests to somebody outside" not in said


def test_the_other_turns_keep_the_cut_and_never_say_blocked(deployment, told):
    _ten(deployment)
    said = told("Thanks, that is clear.")
    assert said.count("\n- [") == blockers_told.TOLD
    assert "under Blocked" not in said and "shows as Blocked" not in said
    assert "Needs Business Review" in said and len(said) < 6_000


def _model(deployment, cards, states=None):
    board = {"board": True, "cards": [{"ref": r, "title": t, "column": col, "state": "open"}
                                      for r, t, col in cards],
             "stage_of": {"Needs Tech Intervention": "needs_action", "To do": "todo"}}
    return SimpleNamespace(history={deployment.name: {"board": board}},
                           now={deployment.name: {"states": states or {}}})


@pytest.mark.parametrize("question, empty, language", [
    ("O que precisa de intervenção técnica?", "Nenhum cartão está em Needs Tech Intervention.",
     "pt-BR"),
    ("What needs tech intervention?", "No card is in Needs Tech Intervention.", "en"),
])
def test_an_empty_column_is_said_empty_and_the_notices_are_not_it(deployment, told, question,
                                                                  empty, language):
    outside.needed(deployment, what="open the firewall", who="the network team", by="x")
    model = _model(deployment, [("27", "First in to do", "To do")])
    said = told(question, model=model, language=language)
    assert empty in said
    assert "firewall" not in said and "#27" not in said and "Blocked" not in said
    deployment.language = "en"


def test_the_column_is_handed_card_by_card_with_why_and_what_moves_it(deployment, told):
    model = _model(deployment, [("31", "Export it", "Needs Tech Intervention"),
                                ("32", "Mail it", "Needs Tech Intervention"),
                                ("27", "First in to do", "To do")],
                   states={"31": {"kind": "parked", "said": "it stopped on a failed check"},
                           "32": {"kind": "ended", "said": "its job ended without a change"}})
    outside.needed(deployment, what="open the firewall", who="the network team", by="x")
    said = told("What is stuck in the factory?", model=model)
    assert "COUNT: 2 card(s) in Needs Tech Intervention" in said
    assert "#31 Export it: it stopped on a failed check" in said
    assert "#32 Mail it: its job ended without a change" in said
    assert said.count("What moves it:") == 2
    assert "#27" not in said and "firewall" not in said and "Blocked" not in said


def test_a_board_that_could_not_be_read_is_never_said_empty(deployment, told):
    said = told("What needs tech intervention?", model=None)
    assert "never that the column is empty" in said and "No card is in" not in said


@pytest.mark.parametrize("question,language,said_of_it", [
    ("What is in needs action?", "en", "same list as Needs Business Review"),
    ("O que está em needs action?", "pt-BR", "mesma lista Needs Business Review"),
])
def test_the_old_name_of_the_list_is_said_to_be_the_same_list(told, question, language,
                                                              said_of_it):
    said = told(question, language=language)
    assert said_of_it in said


def test_the_new_name_carries_no_note_about_an_old_one(told):
    assert "old name" not in told("What needs a business review?", language="en")


def test_the_facts_forbid_regrouping_the_list(told):
    said = told("O que está em needs action?")
    assert "never regroup" in said and "Never list, count, group" in said


# ── THE PLATFORM WRITES THE LIST under the reply; the model writes the opening ─────────────────────

def _under_the_reply(deployment, monkeypatch, question: str, opening: str, language: str, *jobs):
    from beeverforge.memory import transcript
    from beeverforge.product import engine
    from beeverforge.product.role import read_answer
    from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import (
        ROOM,
    )
    from tests.test_what_the_product_owner_says_of_a_card_is_what_the_board_reads import _module

    monkeypatch.setattr(clock, "current", lambda: NOW)
    monkeypatch.setattr(transcript, "rows_of", lambda _p, _t: [])
    monkeypatch.setattr(blockers, "_with_their_reviews", lambda _p, rows: rows)
    monkeypatch.setattr(parked, "_jobs", lambda: list(jobs))
    module = _module(deployment)
    module._facts_for, module._facts_via = ADMIN, "panel"
    module._conversation, module._question = "conv", question
    module.mounts = lambda: []
    ex = engine.Exchange(deployment, engine.Message(project=ROOM, conversation="c1", speaker=ADMIN,
                                                    text=question), module=module)
    ex.lang = language
    ex.ask_again = lambda note: None
    return str(engine._the_reply(ex, read_answer(opening))), module


@pytest.mark.parametrize("language,question,count", [
    ("en", "What is in needs action?", "on Needs Business Review:"),
    ("pt-BR", "O que está em needs action?", "na Needs Business Review:")])
def test_the_list_under_the_reply_is_what_the_platform_composed_and_in_one_group(
        deployment, monkeypatch, language, question, count):
    jobs = _ten(deployment)
    reply, module = _under_the_reply(deployment, monkeypatch, question, "Here it is.", language,
                                     *jobs)

    composed = blockers_told.the_list_said(module, language)
    assert composed and reply == "Here it is.\n\n" + composed
    assert count in composed
    read = blockers_told._read_of(module)
    assert f"{len(read.items)} {count}" in composed
    assert sum(line.startswith("- ") for line in composed.splitlines()) == len(read.items)
    heads = [line for line in composed.splitlines() if line.endswith("):")]
    assert len(heads) == len([g for g, n in read.counts.items() if n]), "the list's own groups"
    for group, n in read.counts.items():
        if n:
            assert any(h.endswith(f"({n}):") for h in heads), (group, heads)


def test_the_model_cannot_regroup_what_the_platform_writes_under_it(deployment, monkeypatch):
    jobs = _ten(deployment)
    one, _ = _under_the_reply(deployment, monkeypatch, "What is in needs action?",
                              "Seven for you, five for the operators.", "en", *jobs)
    other, _ = _under_the_reply(deployment, monkeypatch, "What is in needs action?",
                                "Six and six.", "en", *jobs)

    assert one.split("\n\n", 1)[1] == other.split("\n\n", 1)[1]


def test_a_question_that_asks_for_no_list_has_none_under_it(deployment, monkeypatch):
    reply, _ = _under_the_reply(deployment, monkeypatch, "Thanks, that is clear.", "You are "
                                "welcome.", "en")

    assert reply == "You are welcome."


@pytest.mark.parametrize("language,empty", [("en", "No card is in Needs Tech Intervention."),
                                            ("pt-BR", "Nenhum cartão está na Needs Tech "
                                                      "Intervention.")])
def test_the_column_is_composed_by_the_platform_too_and_an_empty_one_is_said(
        deployment, monkeypatch, language, empty):
    reply, module = _under_the_reply(deployment, monkeypatch, "What needs tech intervention?",
                                     "Let me look.", language)

    composed = blockers_told.the_list_said(module, language)
    assert reply == "Let me look.\n\n" + composed
    assert composed in (empty, blockers_told._LIST_SAID[language]["tech_unread"])
