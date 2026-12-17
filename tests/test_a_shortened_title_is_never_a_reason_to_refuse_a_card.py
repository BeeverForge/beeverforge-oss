"""A part is never refused for its title's length: not by the floor, and not by the judge.

SEEN ON A DEPLOYMENT: a card whose title was over the limit was shortened by the platform (the whole
title kept at the top of its body) and then REFUSED by the model judge, with reasons about the title
("the title was shortened, but the requirement demands the long title exactly"; "it invokes a limit
of 80 characters nobody gave"). The platform's own rule says a part is never refused for that.

What these pin: the judge reads the card under its WHOLE title; a reason of the judge's that is
about the title's length or its shortening is dropped by the platform (and said in the log), and a
card refused for nothing else is filed shortened; a refusal for another reason stays, and says only
that reason; a reason about the title that is not about its length stays.
"""

from __future__ import annotations

import json

from beeverforge.product import cards
from beeverforge.product.cards import TITLE_LIMIT, load_rubric
from tests.test_a_card_is_drafted_and_judged_before_the_yes import _body, _scores

WHOLE = ("Add the gateway-check section to the operations guide, after the certificates section, "
         "with the on-call lead named as its owner")
FRONT = {"title": WHOLE, "objective": "The operations guide has a gateway-check section.",
         "acceptance_criteria": ["The guide's last section is the gateway check, owned by the "
                                 "on-call lead"],
         "proves_with": ["test"], "out_of_scope": [], "target_repo": "", "cites": 7,
         "already_on_board": None}
SOURCE = "REQ-0007 — Operations guide\n\nThe guide needs a gateway-check section."
ABOUT_LENGTH = ["The card's title was shortened, but the requirement demands the long title "
                "exactly as it was asked.",
                "The title invokes a limit of 80 characters that nobody gave.",
                "The title is too long."]


def _says(findings, told=(), critical=(), level=5):
    return json.dumps({"scores": _scores(level), "evidence": {}, "critical": list(critical),
                       "findings": list(findings), "told": list(told), "ask": ""})


def _vet(judge):
    return cards.vet_issue(dict(FRONT), body_of=_body, source=SOURCE, rubric=load_rubric(),
                           judge=judge, redraft=lambda prompt: None, project_name="books")


def test_the_judge_reads_the_card_under_its_whole_title():
    prompts = []
    kept, why = _vet(lambda p: prompts.append(p) or _says([]))

    assert why == "" and kept["title"] != WHOLE and kept["title_whole"] == WHOLE
    assert f"# {WHOLE}" in prompts[-1], "the judge was shown the board's label, not the title"


def test_a_reason_about_the_titles_length_does_not_refuse_the_card(caplog):
    for reason in ABOUT_LENGTH:
        caplog.clear()
        kept, why = _vet(lambda p, r=reason: _says([r], ["O título foi encurtado."],
                                                   critical=["decides_open_question"], level=2))
        assert why == "" and kept is not None and kept["title_whole"] == WHOLE, reason
        assert "BEEVERFORGE_CARD_JUDGE_TITLE_LENGTH_IGNORED" in caplog.text


def test_a_refusal_for_another_reason_stays_and_says_only_that_reason():
    other = "Criterion 1 names no proof."
    kept, why = _vet(lambda p: _says([ABOUT_LENGTH[0], other],
                                     ["O título foi encurtado.", "O critério 1 não tem prova."],
                                     level=2))

    assert kept is None
    assert "critério 1" in why and "título" not in why


def test_a_reason_about_the_title_that_is_not_about_its_length_stays():
    kept, why = _vet(lambda p: _says(["The title does not name the part of the guide it changes."],
                                     ["O título não diz que parte muda."], level=2))

    assert kept is None and "título" in why


def test_without_title_length_drops_the_told_beside_its_finding():
    said = cards.ruling(_says(ABOUT_LENGTH[:1] + ["Criterion 1 names no proof."],
                              ["Sobre o título.", "Sobre o critério."], level=2), load_rubric())
    cleaned = cards.without_title_length(said, "books")

    assert cleaned.findings == ("Criterion 1 names no proof.",)
    assert cleaned.told == ("Sobre o critério.",) and not cleaned.passed


def test_the_floor_still_asks_the_writer_for_a_shorter_title_first():
    asked = []
    shorter = {**FRONT, "title": "Add the gateway-check section to the guide"}
    kept, why = cards.vet_issue(
        dict(FRONT), body_of=_body, source=SOURCE, rubric=load_rubric(),
        judge=lambda p: _says([]), redraft=lambda p: asked.append(p) or shorter,
        project_name="books")

    assert why == "" and kept["title"] == shorter["title"] and "title_whole" not in kept
    assert f"the title has {len(WHOLE)} characters" in asked[0] and f"limit is {TITLE_LIMIT}" in asked[0]
