"""The product owner never asks the person for something the platform knows.

WHAT HAPPENED. A person asked for the record of a decision to be written. The product owner answered
"in which repository and folder should the file go?" — and the platform knew: every other record of
the project was in one folder, and the role had been told its name. Told "where are the others?", it
found it. Then the review of the card warned that "the folder was never given in the conversation".

THE RULES.
  1. The role is told what the platform knows and never to ask for it: who asked, the requirement,
     where a design record goes, and the repository of a product that has one.
  2. Whoever drafts a card and whoever reviews it are given the same facts: they are as established
     as what was said, and no finding and no question is about them.
  3. A reply that asks for one anyway is not said: the role writes it again, told the fact; one that
     asks it twice has the question replaced by the platform's sentence.
"""
# ruff: noqa: F811 — `deployment` and friends are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import cards, engine, known
from beeverforge.product.corpus import Corpus
from beeverforge.product.design_records import IN_CODE, IN_CONTEXT, Home
from beeverforge.product.role import ProductRole, read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    deployment,
)
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import ROOM

THERE = Home(place=IN_CONTEXT, repo="acme/context", folder="design-records")
WHERE = {"en": "Which repository and folder should the ADR file go in?",
         "pt-BR": "Em que repositório e pasta deve ficar o arquivo do ADR?"}


def _knows(monkeypatch, home=THERE, repository: str = "acme/app") -> known.Known:
    facts = known.Known(home=home, repository=repository)
    monkeypatch.setattr(known, "of", lambda module: facts)
    return facts


def _exchange(project, *again: str, language: str = "en", text: str = "write the ADR"):
    said = iter(again)
    ctx = SimpleNamespace(available=True, corpus=Corpus(requirements=[]), docs_path="")
    module = SimpleNamespace(project=project, context=lambda: ctx,
                             record_decisions=lambda *_a, **_k: None)
    ex = engine.Exchange(project, engine.Message(project=ROOM, conversation="c1", speaker=ADMIN,
                                                 text=text), module=module)
    ex.lang = language
    notes: list[str] = []
    ex.ask_again = lambda note: (notes.append(note), read_answer(next(said)))[1]
    return ex, notes


# ── 1. the conversation ────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language", WHERE)
def test_THE_CONVERSATION_a_reply_that_asks_where_the_record_goes_is_written_again(
        deployment, monkeypatch, language):
    _knows(monkeypatch)
    ex, notes = _exchange(deployment, "I will write the card of the ADR.", language=language)

    reply = str(engine._the_reply(ex, read_answer(WHERE[language])))

    assert reply == "I will write the card of the ADR.", reply
    assert len(notes) == 1 and "`design-records/" in notes[0] and "acme/context" in notes[0], notes


@pytest.mark.parametrize("language, line", [
    ("en", "I know where it goes: with this project's other design records."),
    ("pt-BR", "Eu já sei onde ele fica: com os outros registros de design deste projeto.")])
def test_a_reply_that_asks_twice_has_the_question_answered_by_the_platform(
        deployment, monkeypatch, language, line):
    _knows(monkeypatch)
    ex, notes = _exchange(deployment, f"Ok. {WHERE[language]}", language=language)

    reply = str(engine._the_reply(ex, read_answer(WHERE[language])))

    assert len(notes) == 1 and reply == f"Ok.\n\n{line}", reply


@pytest.mark.parametrize("repository, held", [("acme/app", True), ("", False)],
                         ids=["one", "several"])
def test_the_repository_of_a_product_that_has_one_is_never_asked(deployment, monkeypatch,
                                                                 repository, held):
    _knows(monkeypatch, repository=repository)
    ex, notes = _exchange(deployment, "I will open the card.")

    engine._the_reply(ex, read_answer("Which repository should this change go in?"))

    assert bool(notes) is held, notes
    assert not held or "acme/app" in notes[0], notes


def test_where_the_records_go_is_asked_when_nobody_knows(deployment, monkeypatch):
    _knows(monkeypatch, home=Home(), repository="")
    ex, notes = _exchange(deployment)

    assert str(engine._the_reply(ex, read_answer(WHERE["en"]))) == WHERE["en"] and notes == []


@pytest.mark.parametrize("text", [
    *WHERE.values(), "Where should I put the design record?", "Onde quer que fique o ADR?",
    "In which folder do I write the decision record?",
    "Qual é a pasta dos registros de decisão deste projeto?",
    "Em que pasta ponho o registo de desenho?"])
def test_these_ask_where_a_record_goes(text):
    assert known.asks_where_a_record_goes(text), text


@pytest.mark.parametrize("text", [
    "The ADR goes in `design-records/`. Is the title right?",
    "Which decision should the ADR record?", "Qual das opções fica no ADR?",
    "Where do the archived rows go?", "O ADR fica na pasta dos outros. Posso abrir o cartão?"])
def test_these_do_not(text):
    assert not known.asks_where_a_record_goes(text), text


def test_a_question_about_something_in_a_repository_is_not_which_one():
    assert known.asks_which_repository("Em que repositório entra esta mudança?")
    assert not known.asks_which_repository("Does the repository already have a logo?")
    assert not known.asks_which_repository("Which report of the repository do you mean?")


# ── 2. what the role is told ───────────────────────────────────────────────────────────────────

def test_the_rule_names_every_fact_a_draft_needs_and_says_never_to_ask():
    rule = known.Known(home=THERE, repository="acme/app").rule()

    assert "never ask" in rule.lower(), rule
    for fact in ("who asked", "the requirement", "`acme/app`", "`design-records/"):
        assert fact in rule, (fact, rule)
    several = known.Known(home=Home(place=IN_CODE, folder="docs/adr"), repository="").rule()
    assert "the only repository" not in several and "`docs/adr/" in several, several


def test_the_role_of_an_answer_carries_it_and_a_role_nobody_told_claims_nothing():
    role = ProductRole(None, corpus=Corpus())
    assert "never ask" not in "\n".join(role._agency_section()).lower()

    role.known_rule = known.Known(home=THERE, repository="acme/app").rule()

    assert role.known_rule in "\n".join(role._agency_section())


def test_the_module_reads_the_facts_it_hands_over(deployment, monkeypatch, tmp_path):
    from beeverforge.product import module as module_file

    monkeypatch.setattr(module_file, "_records_home", lambda module: THERE)

    one = known.of(SimpleNamespace(_sources=lambda: ["acme/app"], project=deployment))
    two = known.of(SimpleNamespace(_sources=lambda: ["acme/app", "acme/api"], project=deployment))

    def _fails():
        raise OSError("out of reach")

    unread = known.of(SimpleNamespace(_sources=_fails, project=deployment))
    assert (one.repository, two.repository, unread.repository) == ("acme/app", "", "")
    assert one.home == THERE


# ── 3. whoever drafts the card, and whoever reviews it ─────────────────────────────────────────

RULE = known.Known(home=THERE, repository="acme/app").rule()


def _compose(asked: dict, *, known_rule: str = RULE):
    def _draft(prompt):
        asked["draft"] = prompt
        return {"title": "Record where the list is kept", "objective": "o",
                "description": "Write down the decision that the list is kept in the database.",
                "done_when": ["The record says where the list is kept"]}

    def _judge(prompt):
        asked["judge"] = prompt
        return None

    cards.compose(draft=_draft, judge=_judge, rubric=cards.load_rubric(None),
                  template=cards.load_template(None, "ticket", "en"), conversation="a decision",
                  request="write the ADR of it", records=THERE, known=known_rule, language="en")
    return asked


def test_the_drafter_and_the_reviewer_are_given_the_same_facts():
    asked = _compose({})

    assert RULE in asked["draft"] and RULE in asked["judge"], asked.keys()
    assert asked["draft"].count("DESIGN RECORDS (ADRs) LIVE") == 1, "said twice"
    judge = asked["judge"]
    given = judge[judge.index("## What the platform knows"):judge.index(RULE)]
    assert "as established as the conversation" in given and "never" in given, given


def test_a_card_reviewed_with_nothing_known_is_reviewed_as_before():
    asked = _compose({}, known_rule="")

    assert "## What the platform knows" not in asked["judge"]


def test_the_reviewer_of_a_breakdowns_card_knows_where_the_records_live():
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    seen: list[str] = []
    fields = {"title": "Record the decision",
              "objective": "Write the design record `design-records/0007-the-list.md`.",
              "acceptance_criteria": ["The record says why."], "out_of_scope": [],
              "proves_with": ["reading"], "depends_on": [], "needs": [[]]}

    cards.vet_issue(
        fields, body_of=lambda f: issue_body(IssueDraft(**f), requirement_path="requirements/1.md",
                                             docs_repo="acme/context", commit=""),
        source="REQ-0001", rubric=cards.load_rubric(), redraft=None, records=THERE, language="en",
        judge=lambda prompt: seen.append(prompt))

    assert seen and THERE.rule() in seen[0], seen
