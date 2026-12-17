"""The product owner's answer about a card whose pull request a person completed by hand says, once,
the column the board shows now, that it was merged, by whom (by name) and by hand, and that
delivery is still to come.

SEEN ON A LIVE CHECK: the answer did not name the column, did not say who merged, and said
"merged" twice: the model's own sentence, then the platform's fixed closing line.

THE RULE, held on the PLATFORM'S LINE and never on the model's obedience: the platform's line is the
one statement of the board's facts about the merge (column, who, by hand, delivery still to come);
the model's own sentence that says the change is merged is dropped under it. One composition of the
person's name serves this line and the Tech Lead's (`story.merged_by_name`).
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.identity import people
from beeverforge.lifecycle import record, story
from beeverforge.product import board_claims, engine
from beeverforge.product.role import read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    deployment,
)
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import ROOM


def _module(project):
    board = {"board": True, "stage_of": {"In review": "review"}, "queue": [],
             "standing": None,
             "cards": [{"ref": "8", "title": "card 8", "column": "In review", "state": "open"}]}
    model = SimpleNamespace(history={"acme": {"board": board}},
                            now={"acme": {"states": {"8": {"kind": "merged"}}}})
    ctx = SimpleNamespace(available=True, corpus=SimpleNamespace(requirements=[]), docs_path="",
                          domain=None)
    return SimpleNamespace(project=project, context=lambda: ctx, _product_model=model,
                           record_decisions=lambda *_a, **_k: None)


def _exchange(project, asked: str, language: str):
    ex = engine.Exchange(project, engine.Message(project=ROOM, conversation="c1", speaker=ADMIN,
                                                 text=asked), module=_module(project))
    ex.lang = language
    ex.ask_again = lambda note: None
    return ex


@pytest.fixture
def merged_by_hand(monkeypatch):
    row = SimpleNamespace(event="merged", ts="2026-12-01T10:00:00", by="ana.s", why="",
                          facts={"merged_by": "ana.s"})
    monkeypatch.setattr(record, "keyed_sink", lambda: object())
    monkeypatch.setattr(record, "read", lambda _s, _p, _c: record.History(rows=(row,)))
    monkeypatch.setattr(people, "as_people", lambda logins, **_k: ["Ana Souza"
                                                                  if x == "ana.s" else x
                                                                  for x in logins])


def test_the_answer_names_the_column_who_merged_and_that_it_was_by_hand(deployment, merged_by_hand):
    ex = _exchange(deployment, "Where is #8?", "en")

    reply = str(engine._the_reply(ex, read_answer("The change was merged at 10:00.")))

    assert ("#8 is in «In review»; its change is merged by Ana Souza, by hand, and its delivery "
            "is still to come.") in reply, reply


def test_a_reply_that_repeats_the_merge_says_it_once(deployment, merged_by_hand):
    ex = _exchange(deployment, "Where is #8?", "en")

    reply = str(engine._the_reply(ex, read_answer(
        "Good news. The change was merged at 10:00. Nothing holds it.")))

    assert reply.lower().count("merged") == 1, reply
    assert "Good news." in reply and "Nothing holds it." in reply


def test_the_same_in_portuguese(deployment, merged_by_hand):
    ex = _exchange(deployment, "Onde está o #8?", "pt-BR")

    reply = str(engine._the_reply(ex, read_answer("A alteração foi integrada às 10:00.")))

    assert ("#8 está em «In review»; a mudança dele foi integrada por Ana Souza, à mão, e a "
            "entrega ainda está por vir.") in reply, reply
    assert reply.count("integrada") == 1, reply


def test_a_card_whose_record_names_nobody_is_said_merged_without_a_person(deployment, monkeypatch):
    monkeypatch.setattr(record, "keyed_sink", lambda: object())
    monkeypatch.setattr(record, "read", lambda _s, _p, _c: record.History(rows=()))
    ex = _exchange(deployment, "Where is #8?", "en")

    reply = str(engine._the_reply(ex, read_answer("Fine.")))

    assert "#8 is in «In review»; its change is merged and its delivery is still to come." in reply


@pytest.mark.parametrize("sentence", ["It is not merged yet.", "Was it merged?",
                                      "#8 and #9 were both merged."])
def test_a_sentence_that_denies_asks_or_names_another_card_is_kept(sentence):
    assert board_claims.without_the_merge(sentence) == sentence


def test_the_name_is_one_composition_for_both_roles(merged_by_hand):
    rows = (SimpleNamespace(event="merged", ts="2026-12-01T10:00:00", by="x", why="",
                            facts={"merged_by": "ana.s"}),)
    lines = story.key_lines(record.History(rows=rows), card="8", language="en")

    assert "- Merged by Ana Souza, by hand." in lines
    assert story.who_merged(record.History(rows=rows)) == "Ana Souza"
