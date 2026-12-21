"""What a card waits for is a decision, never a mention (#1025, correcting how #1025's first cut
read a card's text, and #1024's readiness at writing and at start).

THE DEFECT, ON ONE DEPLOYMENT, IN ONE AFTERNOON. A criterion said "the decision tables are NOT
delivered by this card; they belong to #146": the pickup read `#146` and held the card behind it,
and nobody had decided that. A title that named "the #30 inbox" was shown as waiting for #30. A
card was returned to the backlog at its start because "a criterion names #65 without waiting on
it". The product owner could not lift the first hold (`depends_on` was already empty) and sent the
person to the factory's owner.

THE ROOT CAUSE. A structured fact (card A needs card B delivered first) was INFERRED from free text
by a pattern, used as a hard gate in seven doors, and nobody could say no. A mention means many
things — belongs to, see also, unlike, supersedes, a feature's nickname, another tracker's number —
in every language. So the defect is not a wrong pattern: a guess was treated as a decision.

WHAT THESE TESTS PIN — the rule, and the design's proof:

  1. no door holds, returns, blocks or reorders a card because a text names another card;
  2. the decision has three states on the card — not decided, decided nothing, decided these —
     and every tracker reads back what was written; "decided nothing" survives every poll;
  3. the cards the Tech Lead writes are decided when they are written;
  4. an undecided card whose text names OPEN cards of its board is decided ONCE at its start, by
     the Tech Lead's judgement carried in the sizing call, written on the card with ONE comment;
     when the judgement cannot run the card is neither started nor returned, is said once, and a
     person is asked after a bounded number of tries;
  5. a person's `none` or list sticks, and both roles know the door;
  6. every wait says who decided it, when, from which sentence, and how to change it.
"""
# ruff: noqa: F811 — imported fixtures are used as arguments

from __future__ import annotations

import asyncio
import json
import logging
import re
import subprocess as sp
from pathlib import Path
from types import SimpleNamespace

import pytest

import beeverforge.runtime.temporal.activities as acts
from beeverforge.adapters.tracker.base import TicketComment
from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket, WaitsDecision
from beeverforge.runtime import waits
from tests.a_rehearsed_plan import planned
from tests.test_a_cards_dependencies_hold_it_and_its_split_can_be_corrected import (
    _floor,
    _scan,
    _world,
)
from tests.test_card_maintenance import _isolate, world  # noqa: F401 — fixtures
from tests.test_the_product_role_lives_outside_slack import (  # noqa: F401 — fixtures
    _actor,
    resolvable_product,
)

ROOT = Path(__file__).resolve().parent.parent

BELONGS = "the decision tables are NOT delivered by this card; they belong to #146"
ONCE = "works once #47 and #48 are delivered"

#: Sentences that name another card and say nothing of waiting for it, in four languages — and
#: one that does. A pattern cannot tell them apart; the tests below never ask one to.
MENTIONS = (
    BELONGS,
    "see #12 for the wording",
    "unlike #9, the totals are rounded",
    "supersedes #5",
    "shows the top #10 clients",
    "the tables belong to #146",                                   # en
    "as tabelas de decisão pertencem ao #146",                     # pt
    "las tablas de decisión pertenecen a #146",                    # es
    "die Entscheidungstabellen gehören zu #146",                   # de
    ONCE,
)


def card(*criteria, id="#134", title="A card", depends_on=None, decided=None, raw="",
         objective="Do the thing.", state="open"):
    return Ticket(id=id, title=title, objective=objective, repo="o/app", state=state,
                  acceptance_criteria=[AcceptanceCriterion(text=c) for c in criteria],
                  depends_on=list(depends_on or []), waits_decided=decided, raw=raw)


def decision(by="tech-lead", at="2026-12-10T14:03:00+00:00", because=BELONGS):
    return WaitsDecision(by=by, at=at, because=because)


# ── 1. no door reads a mention as a wait ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("sentence", MENTIONS)
def test_a_card_waits_for_what_its_decision_says_and_never_for_what_its_text_names(sentence):
    undecided = card(sentence, title=f"Route {sentence}")
    assert waits.waits_of(undecided) == [], sentence
    assert waits.waits_of(card(sentence, depends_on=["#7"], decided=decision())) == ["#7"]


def test_the_pickup_starts_a_card_whose_criterion_says_another_card_owns_part_of_it(
        monkeypatch, tmp_path):
    said, _ = _world(monkeypatch, tmp_path, cards=[("134", [], [BELONGS]), ("146", [], ["x"])])
    _floor(monkeypatch, 3)

    assert _scan() == ["134", "146"], "a sentence held a card nobody decided to hold"
    assert said == [], "a card was told it waits for a card it does not wait for"


def test_the_pickup_starts_a_card_whose_title_names_a_features_nickname(monkeypatch, tmp_path):
    said, _ = _world(monkeypatch, tmp_path, cards=[("31", [], ["the list shows new items"]),
                                                   ("30", [], ["x"])])
    titled = Ticket(id="31", title="Show the #30 inbox to the team", objective="x",
                    repo="acme/api", state="open")
    real = acts._tracker_for(None)
    monkeypatch.setattr(acts, "_tracker_for", lambda p: SimpleNamespace(
        get_ticket=lambda ref: titled if str(ref).lstrip("#") == "31" else real.get_ticket(ref),
        comment=real.comment, comments=real.comments))
    _floor(monkeypatch, 3)

    assert _scan() == ["31", "30"] and said == []


def test_the_old_chain_written_only_in_criteria_is_no_longer_a_chain(monkeypatch, tmp_path):
    """The legacy card that said "works once #47 and #48 are delivered" and declared nothing is
    decided at its start by the Tech Lead (section 4), never held by a pattern at pickup."""
    _world(monkeypatch, tmp_path, cards=[("53", [], [ONCE]), ("47", [], ["a"]), ("48", [], ["b"])])
    _floor(monkeypatch, 3)

    assert _scan() == ["53", "47", "48"]


def test_what_is_not_a_card_in_depends_on_holds_nothing_and_is_said_once(caplog):
    """A sentence somebody typed in the list names no card: no door shows it as one, and the log names
    the card and the value, cut short, once for every read of the board."""
    typed = "when the pricing team has answered the questions of last month"
    both = card("x", id="#917", depends_on=["#146", typed, "acme/web#1", "CONT-412", "12"])

    with caplog.at_level(logging.WARNING):
        assert waits.waits_of(both) == ["#146", "acme/web#1", "CONT-412", "12"]
        assert waits.waits_of(both) == ["#146", "acme/web#1", "CONT-412", "12"]

    [said] = [r.getMessage() for r in caplog.records if waits.NOT_A_CARD in r.getMessage()]
    assert "#917" in said and typed[:30] in said and typed not in said


@pytest.mark.parametrize("written", ["# 12", " #12 ", "## 12", "12", 12, "#acme/web#12"])
def test_every_way_the_pickup_reads_a_card_is_a_wait(written):
    """The list is read as the pickup reads it: a value it matches to a card is never dropped as "not a
    card", which would start this card beside the one it waits for."""
    assert waits.waits_of(card("x", id="#917", depends_on=[str(written)])) == [str(written)]


def test_a_card_declared_with_a_space_after_the_hash_still_holds_the_card(monkeypatch, tmp_path):
    _world(monkeypatch, tmp_path, cards=[("13", ["# 12"], ["a"]), ("12", [], ["b"])])
    _floor(monkeypatch, 2)

    assert _scan() == ["12"]


@pytest.mark.parametrize("answer, decided", [
    ({"card": "#12", "waits": False}, ([], "x")), ({"card": "#12", "waits": True}, (["#12"], "x")),
    ({"card": "#12"}, None), ({"card": "#12", "waits": "no"}, None),
    ({"card": "#12", "waits": None}, None), ({"card": "#13", "waits": True}, None)])
def test_an_answer_that_says_neither_yes_nor_no_is_no_judgement(answer, decided):
    assert waits.judged([answer], [("#12", "x")]) == decided


def test_readiness_has_no_refusal_for_a_card_a_criterion_names():
    from beeverforge.product import readiness as r

    assert not hasattr(r, "UNDECLARED_REFERENCE")
    assert "undeclared_reference" not in r.START_BLOCKS | r.WRITE_REFUSES
    named = card("Shows what #29 and #30 produce, filtered by #65")
    assert r.readiness(named, gates=["test: pytest -q"]) == []
    assert r.readiness(named, board={"#29": "open", "#65": "open"},
                       gates=["test: pytest -q"]) == []


def test_the_floor_of_a_written_card_refuses_nothing_for_a_card_it_names():
    from beeverforge.product import readiness as r

    found = r.readiness(card("Reuses what #61 writes"), [card("x", id="#61")], board={},
                        gates=["test: pytest -q"])
    assert [p for p in found if p.kind in r.WRITE_REFUSES] == []


def test_the_board_shows_no_wait_for_a_mention_and_the_cause_of_a_decided_one():
    from beeverforge.product import board_view

    tickets = [SimpleNamespace(number=n, title=f"Card {n}", body="", column="To do",
                               state="open") for n in ("134", "135")]
    todo = [card(BELONGS, id="134"),
            card("x", id="135", depends_on=["#146"], decided=decision(because=ONCE))]
    board = board_view.compose(SimpleNamespace(name="acme"), tickets=tickets,
                               stages={"To do": "todo"}, verdicts={}, todo=todo, language="en")
    first, second = board["columns"]["todo"]

    assert first["waits_for"] == [] and first["waits_cause"] is None
    assert second["waits_for"] == ["#146"], "the list keeps its shape"
    cause = second["waits_cause"]
    assert cause["by"] == "tech-lead" and cause["at"].startswith("2026-12-10")
    assert cause["because"] == ONCE
    assert "Tech Lead" in cause["said"] and ONCE in cause["said"]
    assert "product owner" in cause["said"] and "does not wait for #146" in cause["said"]


def test_asking_to_reorder_reads_the_decision_and_not_the_text():
    from beeverforge.product import techlead_asks

    assert techlead_asks._waits_of(card(BELONGS)) == set()
    assert techlead_asks._waits_of(card(BELONGS, depends_on=["#146"], decided=decision())) == {
        "#146"}


async def test_a_refused_reorder_says_why_the_card_waits_and_how_to_change_it():
    from beeverforge.product import techlead_asks

    queue = [card("x", id="146"), card("y", id="134", depends_on=["#146"],
                                       decided=decision(by="ana", because="it reads #146's"))]

    class _World:
        language = "en"

        def todo(self):
            return queue

    answer = await techlead_asks._reorder(_World(), "134", "146", "before", False)

    assert answer["ok"] is False and answer["waits_for"] == ["#146"]
    assert "ana" in answer["said"] and "it reads #146's" in answer["said"]
    assert "product owner" in answer["said"]
    assert answer["waits_cause"]["by"] == "ana"


@pytest.mark.parametrize("ref, other, side", [("134", "146", "before"), ("146", "134", "after")])
async def test_a_refused_reorder_names_the_one_wait_that_refuses_it(ref, other, side):
    """A card that waits for two is told how to undo the wait that refuses THIS move, whichever of
    the two cards was asked to move, in the project's language."""
    from beeverforge.product import techlead_asks

    class _World:
        language = "pt-BR"

        def todo(self):
            return [card("w", id="10"), card("x", id="146"),
                    card("y", id="134", depends_on=["#10", "#146"], decided=decision(by="ana"))]

    answer = await techlead_asks._reorder(_World(), ref, other, side, False)

    assert answer["ok"] is False and answer["waits_cause"]["by"] == "ana"
    assert "o #134 não espera pelo #146" in answer["said"] and "pelo #10" not in answer["said"]


async def test_a_jira_key_is_one_card_however_it_was_typed_and_is_shown_bare():
    """`depends_on: dar-7` is a wait on `DAR-7`: a move that breaks it is refused, and neither the
    refusal nor the Tech Lead's list writes the key with a hash nobody on that board types."""
    from beeverforge.product import techlead_asks
    from beeverforge.techlead import sight

    queue = [card("x", id="DAR-7"),
             card("y", id="DAR-9", depends_on=["dar-7"], decided=decision(by="ana"))]

    class _World:
        language = "en"

        def todo(self):
            return list(queue)

    answer = await techlead_asks._reorder(_World(), "DAR-9", "DAR-7", "before", False)

    assert answer["ok"] is False and answer["waits_for"] == ["DAR-7"]
    listed = sight.render_edges(queue)
    assert "- DAR-9 waits for dar-7" in listed and "#DAR" not in listed + answer["said"]


async def test_a_second_repositorys_card_is_said_by_its_own_reference_everywhere(monkeypatch):
    """Two cards number 4, in two repositories, and a tracker that answers either as `#4`: the board, a
    refused reorder and the Tech Lead's list each say the wait, and how to change it, of the card
    that waits."""
    import beeverforge.product.board as board_module
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product import board_view, techlead_asks
    from beeverforge.techlead import sight

    tracker = _TwoRepositories([])
    tracker.cards = {c.id: c for c in (
        card("x", id="acme/web#7"),
        card("y", id="acme/web#4", depends_on=["acme/web#7"], decided=decision(by="ana")),
        card("the default repository's fourth card", id="#4"))}
    tracker.cards["4"] = tracker.cards["#4"]
    tickets = [SimpleNamespace(number=n, title=n, body="", column="To do", state="open", labels=[])
               for n in ("acme/web#7", "acme/web#4", "4")]
    monkeypatch.setattr(board_module, "read_board", lambda *a, **kw: (tickets, ""))
    monkeypatch.setattr(board_module, "stages_for", lambda *a, **kw: {"To do": "todo"})
    project = Project(name="books", repo_path="/work/books",
                      tracker=ProviderRef(kind="github", repo="o/app"))

    todo, why = sight.todo_cards(project, tracker=tracker)

    # each under its own reference, in the order the pickup starts them (`pickup_order.start_order`)
    assert sorted(str(c.id).lstrip("#") for c in todo) == ["4", "acme/web#4", "acme/web#7"], why
    board = board_view.compose(project, tickets=tickets, stages={"To do": "todo"}, verdicts={},
                               todo=todo, language="en")
    web, default = (next(c for c in board["columns"]["todo"] if c["ref"] == ref)
                    for ref in ("acme/web#4", "4"))
    assert "acme/web#4" in web["waits_cause"]["said"]
    assert default["waits_for"] == [] and default["waits_cause"] is None
    assert "acme/web#4 waits for acme/web#7" in sight.render_edges(todo)

    class _World:
        language = "en"

        def todo(self):
            return todo

    answer = await techlead_asks._reorder(_World(), "acme/web#4", "acme/web#7", "before", False)
    assert answer["ok"] is False and answer["waits_for"] == ["acme/web#7"]
    assert "acme/web#4" in answer["waits_cause"]["said"] and "acme/web#4" in answer["said"]


def test_the_tech_lead_reads_each_wait_with_its_cause_and_the_door_that_changes_it():
    from beeverforge.techlead import sight

    edges = sight.render_edges([card(BELONGS),
                                card("x", id="#53", depends_on=["#47"],
                                     decided=decision(because=ONCE))])

    assert "#134" not in edges, "a card that only names another was drawn as waiting"
    assert "#53 waits for #47" in edges and ONCE in edges and "Tech Lead" in edges
    assert "product_correct_split" in edges and "depends_on=none" in edges
    assert edges.count("factory's owner") == 1 and "Never send them to the factory's owner" in edges


def test_the_product_owner_reads_a_cards_wait_with_its_cause_in_the_cards_file():
    from beeverforge.product import model
    from beeverforge.product.authoring import with_depends_on

    body = with_depends_on("## Objective\n\nx\n", ["#146"], by="ana", at="2026-12-10T10:00Z",
                           because="it reads the tables #146 writes")
    rendered = model._render_card("acme", {"ref": "134", "title": "t", "body": body},
                                  [], [], model.Names())
    assert "waits for: #146" in rendered and f"{model.SOMEONE} decided it" in rendered
    assert "ana" not in rendered.split("## What it says")[0], "a person's id in the role's file"
    assert "[[ESPERA:" in rendered, "the role is not told the act that changes it"
    theirs = model._render_card("acme", {"ref": "134", "title": "t", "body": body},
                                [], [], model.Names(speaker="ana"))
    assert f"{model.YOU} decided it" in theirs
    by_the_lead = body.replace("depends_on_decided_by: ana", "depends_on_decided_by: tech-lead")
    assert "The Tech Lead decided it" in model._render_card(
        "acme", {"ref": "134", "title": "t", "body": by_the_lead}, [], [], model.Names())


@pytest.mark.parametrize("language, front_matter", [("en", "front matter"), ("pt-BR", "cabeçalho")])
def test_a_project_with_no_product_owner_is_told_a_way_to_change_a_wait_that_it_has(language,
                                                                                    front_matter):
    """The product owner role is opt-in: every sentence that says how a wait is changed names the
    card's own `depends_on` beside it, or a person on such a project has no way at all."""
    named = [("#146", "they belong to #146")]
    by = decision(by="tech-lead")
    for said in (waits.said_waits(["#146"], decision=by, card="#134", language=language),
                 waits.said_no_wait(named, decision=by, card="#134", language=language),
                 waits.asked_of_a_person(named, card="#134", language=language)):
        assert "`depends_on`" in said and front_matter in said and "#134" in said


@pytest.mark.parametrize("asked, cards", [
    ("#146, #147", ["146", "147"]), ("146, 147", ["146", "147"]), ("146 e 147", ["146", "147"]),
    ("#146, 147", ["146", "147"]), ("it waits for #146", ["146"]), ("DAR-7", ["DAR-7"]),
    ("waits for 2 cards: #146, #147", []), ("2 cartões", [])])
def test_a_number_that_may_be_a_count_is_never_staged_as_a_card(asked, cards):
    from beeverforge.product.engine import _cards_waited_for

    assert _cards_waited_for(asked) == cards


# ── 2. three states, on every tracker ────────────────────────────────────────────────────────────

FENCED = ("---\nrequester: \"@ana\"\n{keys}---\n## Objective\n\nShow the list.\n\n"
          "## Acceptance criteria\n\n- " + BELONGS + "\n")


@pytest.mark.parametrize("keys, decided, refs", [
    ("", False, []),
    ("depends_on:\n", False, []),
    ("depends_on: []\n", True, []),
    ("depends_on: none\n", True, []),
    ("depends_on: \"#146\"\n", True, ["#146"]),
    ("depends_on: [\"#146\", \"#147\"]\n", True, ["#146", "#147"]),
    ("depends_on: []\ndepends_on_decided_by: \"tech-lead\"\n", True, []),
    # `none` is never a card called none, written bare, in a flow list or in a block list
    ("depends_on: [none]\n", True, []),
    ("depends_on:\n  - none\n", True, []),
    ("depends_on: [\"#146\", NONE]\n", True, ["#146"]),
    # a shape that is no ref and no list is no answer, with or without a decider beside it
    ("depends_on: 47\n", False, []),
    # …and a key left blank is an answer only when the fence says who gave it
    ("depends_on:\ndepends_on_decided_by: \"ana\"\n", True, []),
    ("depends_on: 47\ndepends_on_decided_by: \"tech-lead\"\n", False, []),
])
def test_the_fence_says_one_of_three_states(keys, decided, refs):
    parsed = parse_ticket_body(id="#134", title="t", body=FENCED.format(keys=keys), repo="o/app")
    assert (parsed.waits_decided is not None) is decided, keys
    assert parsed.depends_on == refs and parsed.requester == "@ana"


def test_a_decision_is_written_with_who_when_and_the_sentence_and_keeps_every_other_key():
    from beeverforge.product.authoring import with_depends_on

    body = FENCED.format(keys="")
    nothing = with_depends_on(body, [], by="ana", at="2026-12-10T10:00:00+00:00",
                              because="the person said #134 does not need #146")
    parsed = parse_ticket_body(id="#134", title="t", body=nothing, repo="o/app")

    assert parsed.waits_decided == WaitsDecision(
        by="ana", at="2026-12-10T10:00:00+00:00",
        because="the person said #134 does not need #146")
    assert parsed.depends_on == [] and parsed.requester == "@ana"
    assert "depends_on: []" in nothing, "decided nothing must be written, not left out"
    these = with_depends_on(nothing, ["#146"], by="tech-lead", at="2026-12-11T09:00:00+00:00")
    again = parse_ticket_body(id="#134", title="t", body=these, repo="o/app")
    assert again.depends_on == ["#146"] and again.waits_decided.by == "tech-lead"
    assert again.waits_decided.because == "", "an old reason outlived the decision it explained"
    assert [c.text for c in again.acceptance_criteria] == [BELONGS]


def _three_bodies():
    from beeverforge.product.authoring import with_depends_on

    plain = "## Objective\n\nShow the list.\n\n## Acceptance criteria\n\n- " + BELONGS + "\n"
    return {"not decided": (plain, None, []),
            "decided nothing": (with_depends_on(plain, [], by="ana", at="2026-12-10T10:00Z",
                                                because="ana: #146 is the other half"),
                                "ana", []),
            "decided these": (with_depends_on(plain, ["#146"], by="tech-lead",
                                              at="2026-12-10T11:00Z", because=BELONGS),
                              "tech-lead", ["#146"])}


def _same(ticket, by, refs):
    assert (ticket.waits_decided.by if ticket.waits_decided else None) == by
    assert ticket.depends_on == refs
    assert [c.text for c in ticket.acceptance_criteria] == [BELONGS]


@pytest.mark.parametrize("state", ["not decided", "decided nothing", "decided these"])
def test_the_local_board_reads_back_each_state(tmp_path, state):
    from beeverforge.adapters.board_db import connect
    from beeverforge.adapters.tracker.local import LocalTracker

    body, by, refs = _three_bodies()[state]
    db = tmp_path / "board.db"
    with connect(db, write=True):
        pass
    tracker = LocalTracker("acme", db_path=db)
    ref = tracker.create_ticket(title="Show the list", body=body)
    _same(tracker.get_ticket(ref), by, refs)
    tracker.update_body(ref, body)
    _same(tracker.get_ticket(ref), by, refs)


@pytest.mark.parametrize("state", ["not decided", "decided nothing", "decided these"])
def test_github_reads_back_each_state(monkeypatch, state):
    from beeverforge.adapters.tracker.github import GitHubIssuesTracker

    body, by, refs = _three_bodies()[state]
    tracker = GitHubIssuesTracker("acme/api", token="t")
    out = json.dumps({"number": 134, "title": "Show the list", "body": body, "labels": [],
                      "author": {"login": "ana"}, "state": "OPEN", "stateReason": None})
    monkeypatch.setattr(tracker, "_gh", lambda argv, **kw: sp.CompletedProcess(argv, 0, out, ""))
    _same(tracker.get_ticket("#134"), by, refs)


@pytest.mark.parametrize("state", ["not decided", "decided nothing", "decided these"])
def test_azure_devops_reads_back_each_state_stored_as_markdown_and_as_html(state):
    from beeverforge.adapters.tracker.azure_devops import description_text, for_storage

    body, by, refs = _three_bodies()[state]
    stored = description_text(for_storage(body), "markdown")
    _same(parse_ticket_body(id="134", title="t", body=stored, repo="Acme"), by, refs)
    html = "".join(f"<div>{line}</div>" if line else "<div><br></div>"
                   for line in for_storage(body).splitlines())
    edited = description_text(html, "html")
    _same(parse_ticket_body(id="134", title="t", body=edited, repo="Acme"), by, refs)


@pytest.mark.parametrize("state", ["not decided", "decided nothing", "decided these"])
def test_jira_reads_back_each_state(state):
    from beeverforge.adapters.tracker.jira import JiraTracker

    body, by, refs = _three_bodies()[state]
    stored = JiraTracker._text(JiraTracker._adf(body))
    _same(parse_ticket_body(id="DAR-7", title="t", body=stored, repo="DAR"), by, refs)


def test_a_persons_none_written_in_a_real_fence_survives_ten_polls(monkeypatch, tmp_path):
    """The decision is read from the card's own fence, as the trackers hand it back, and it is
    what keeps the card from being asked about: the same card without the key IS asked."""
    said, _ = _world(monkeypatch, tmp_path, cards=[("134", [], [BELONGS]), ("146", [], ["x"])])
    tracker = acts._tracker_for(None)
    project = SimpleNamespace(forge=SimpleNamespace(repo="o/app"),
                              tracker=SimpleNamespace(repo="o/app"))

    def read(keys):
        return parse_ticket_body(id="134", title="t", repo="o/app", body=FENCED.format(keys=keys))

    decided = read("depends_on: none\ndepends_on_decided_by: ana\n")
    undecided = read("")
    monkeypatch.setattr(acts, "_tracker_for", lambda p: SimpleNamespace(
        get_ticket=lambda ref: decided if str(ref).lstrip("#") == "134" else tracker.get_ticket(
            str(ref).lstrip("#")), comment=tracker.comment, comments=tracker.comments))
    _floor(monkeypatch, 3)

    assert acts._waits_to_judge(project, acts._tracker_for(None), undecided), "control: it is asked"
    for _ in range(10):
        assert _scan() == ["134", "146"]
        assert acts._waits_to_judge(project, acts._tracker_for(None), decided) == []
    assert said == []


# ── 3. the Tech Lead's cards are decided when they are written ───────────────────────────────────

def test_a_card_of_a_breakdown_is_decided_even_when_it_waits_for_nothing():
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    draft = IssueDraft(title="t", objective="o", acceptance_criteria=["see #12"], cites=6,
                        depends_on=[])
    alone = issue_body(draft, requirement_path="r/0006.md", docs_repo="a/docs",
                       waits_by="tech-lead", waits_at="2026-12-10T10:00:00+00:00")
    after = issue_body(draft, requirement_path="r/0006.md", docs_repo="a/docs",
                       depends_on=("#700",), waits_by="tech-lead",
                       waits_at="2026-12-10T10:00:00+00:00")

    assert "depends_on: []" in alone, "decided nothing was left to the decider's key alone"
    first = parse_ticket_body(id="#701", title="t", body=alone, repo="a/b")
    second = parse_ticket_body(id="#702", title="t", body=after, repo="a/b")
    assert first.waits_decided is not None and first.depends_on == []
    assert first.waits_decided.by == "tech-lead"
    assert second.depends_on == ["#700"] and second.waits_decided.by == "tech-lead"
    plain = issue_body(draft, requirement_path="r/0006.md", docs_repo="a/docs")
    assert "depends_on" not in plain, "a body nobody decided for gained a decision"


def test_the_breakdown_files_every_card_decided(tmp_path, monkeypatch):
    from tests.test_a_refused_front_files_its_dependents_as_waiting import (
        EXPORT,
        HISTORY,
        STORAGE,
        _breakdown,
        _front,
    )

    _, tracker, _ = _breakdown(tmp_path, monkeypatch,
                               [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT)])
    for title in (STORAGE, HISTORY, EXPORT):
        parsed = parse_ticket_body(id="", title=title, body=tracker.body_of(title), repo="a/b")
        assert parsed.waits_decided is not None, f"{title} was filed undecided"
        assert parsed.waits_decided.by == "tech-lead" and parsed.waits_decided.at
    assert parse_ticket_body(id="", title=EXPORT, body=tracker.body_of(EXPORT),
                             repo="a/b").depends_on == []


def test_a_breakdown_the_product_role_writes_is_decided_under_its_name(tmp_path, monkeypatch):
    """`cards.author: product` keeps a project's breakdown the product role's, its decisions too."""
    from tests.test_a_refused_front_files_its_dependents_as_waiting import (
        EXPORT,
        _front,
        _module,
        _Tracker,
    )

    tracker = _Tracker()
    mod, requirement = _module(tmp_path, monkeypatch, tracker, [_front(EXPORT)])
    mod.project = type(mod.project).model_validate(
        {**mod.project.model_dump(), "cards": {"author": "product"}})
    monkeypatch.setattr(mod, "_vetter", lambda *a, **kw: lambda draft: (draft, ""))
    mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None)

    parsed = parse_ticket_body(id="", title=EXPORT, body=tracker.body_of(EXPORT), repo="a/b")
    assert parsed.waits_decided is not None and parsed.waits_decided.by == "product-owner"


def test_the_writer_of_the_cards_is_told_to_decide_for_every_card_a_text_names():
    from beeverforge.product import role

    text = (ROOT / "beeverforge/org_defaults/roles/techlead_cards.md").read_text()
    for said in (text, role._ISSUES_SCHEMA):
        assert "without declaring it is refused" not in said
        assert "names without declaring" not in said
        assert "decide" in said.lower() and "depends_on" in said
        assert "\"depends_on\": []" in said or "`[]`" in said, said[-600:]


def test_a_child_of_a_split_is_decided_by_the_tech_lead():
    parent = {"requester": "@ana", "depends_on": ["#3"], "depends_on_decided_by": "ana",
              "depends_on_decided_at": "2026-12-01T00:00:00+00:00"}
    first = acts._child_body({"title": "a", "objective": "o", "criteria": ["c"]}, "#9", 1, 2,
                             front={})
    second = acts._child_body({"title": "b", "objective": "o", "criteria": ["c"]}, "#9", 2, 2,
                              front=dict(parent), after=["#10"])

    one = parse_ticket_body(id="#10", title="a", body=first, repo="o/app")
    two = parse_ticket_body(id="#11", title="b", body=second, repo="o/app")
    assert one.waits_decided is not None and one.depends_on == []
    assert one.waits_decided.by == "tech-lead"
    assert two.depends_on == ["#3", "#10"] and two.waits_decided.by == "tech-lead"
    assert two.requester == "@ana"


# ── 4. an undecided card is decided once, at its start, by the Tech Lead ────────────────────────

def _origin(tmp_path, *, enabled=True):
    from beeverforge import namespace
    from tests.test_preflight import _make_origin

    origin = _make_origin(tmp_path)
    (origin / namespace.DIR).mkdir()
    (origin / namespace.MANIFEST).write_text(
        "version: 1\nbase_branch: main\nvalidate:\n  test: pytest -q\npreflight:\n"
        f"  enabled: {'true' if enabled else 'false'}\n  code_check: false\n")
    sp.run(["git", "add", "-A"], cwd=origin, check=True, capture_output=True)
    sp.run(["git", "commit", "-m", "manifest"], cwd=origin, check=True, capture_output=True)
    return origin


class _Board:
    """The tracker of one board: its cards by number, what was written to them, what was said."""

    def __init__(self, cards):
        self.cards = {str(c.id).lstrip("#"): c for c in cards}
        self.bodies: list[tuple[str, str]] = []
        self.said: list[tuple[str, str]] = []

    def get_ticket(self, ref):
        found = self.cards.get(str(ref).split("#")[-1])
        if found is None:
            raise KeyError(f"not found: {ref}")
        return found

    def update_body(self, ref, body):
        bare = str(ref).lstrip("#")
        self.bodies.append((bare, body))
        old = self.cards[bare]
        # THIS BOARD'S CARDS CARRY THEIR CRITERIA AS FIELDS, not in a body: a body rewritten
        # through the door (its fence gains the decision) leaves them as they were, as a real
        # tracker's card, whose criteria are in its text, reads after the same write
        self.cards[bare] = parse_ticket_body(id=old.id, title=old.title, body=body,
                                             repo=old.repo).model_copy(
            update={"state": old.state, "objective": old.objective,
                    "acceptance_criteria": old.acceptance_criteria})

    def comment(self, ref, body):
        self.said.append((str(ref).lstrip("#"), body))

    def comments(self, ref, *, limit=0):
        # WHAT THIS BOARD RECORDS IS WHAT THE PLATFORM SAID, signed as the platform signs (an app's
        # `…[bot]` login): a comment by a bare "bot" reads as a person's, which a card that never
        # ran is handed as its instruction — and a verdict is not reused once somebody spoke
        return [TicketComment(author="beeverforge[bot]", body=b) for r, b in self.said
                if r == str(ref).lstrip("#")]

    def on(self, ref):
        return [b for r, b in self.said if r == str(ref).lstrip("#")]


class _Sizer:
    """The judging harness: what it was asked, and the verdict it answers — or a failure."""

    def __init__(self, verdict=None, fails=""):
        self.verdict, self.fails, self.prompts = verdict, fails, []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        from beeverforge.contracts import AgentRunResult

        self.prompts.append(prompt)
        if self.fails:
            raise RuntimeError(self.fails)
        return AgentRunResult(ok=True, summary=f"```json\n{json.dumps(self.verdict)}\n```")


def _judged(*answers, verdict="fit"):
    return {"verdict": verdict, "reasons": "one outcome", "children": [], "questions": [],
            "touches": [], "waits": [{"card": c, "waits": w, "because": b}
                                     for c, w, b in answers]}


@pytest.fixture
def start(tmp_path, monkeypatch):
    """`start(board, sizer)` runs the pre-flight of the board's first card and answers
    `(verdict, moves)`: what the card's door was asked to do, in order."""
    import beeverforge.credentials as bot_mod
    import beeverforge.factory as factory_mod
    import beeverforge.lifecycle as door
    from beeverforge.adapters.agent import registry as harnesses
    from beeverforge.adapters.forge import registry as forge_registry
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.runtime.temporal.io import PreflightInput

    acts._WAITS_SAID.clear()
    acts._JUDGE_TRIES.clear()
    state = {"origin": None, "language": "en", "asked": [], "emitted": []}
    moves: list[tuple] = []

    def run(board, sizer, *, enabled=True, language="en", ask=None):
        if state["origin"] is None:
            state["origin"] = _origin(tmp_path, enabled=enabled)
        project = Project(name="books", repo_path="/work/books", language=language,
                          tracker=ProviderRef(kind="github", repo="o/app"))
        monkeypatch.setattr(acts, "_tracker_for", lambda p: board)
        monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
        monkeypatch.setattr(forge_registry, "clone_url_for",
                            lambda project, repo="", *, token=None: str(state["origin"]))
        monkeypatch.setattr(bot_mod, "forge_token", lambda: None)
        monkeypatch.setattr(factory_mod, "github_app_token_from_env", lambda: None)
        monkeypatch.setattr(acts, "_pf_emit", lambda sink, project, issue, kind, message, **data: (
            state["emitted"].append((issue, kind, message, data.get("verdict")))))
        monkeypatch.setitem(harnesses.HARNESSES, "claude_code", lambda **kw: sizer)
        # WHAT THE CARD WAITS FOR is what this file pins: the proofs the start check writes on a
        # card that starts, and how it ends, are pinned in
        # `test_a_card_starts_only_with_a_proof_for_every_criterion.py`
        monkeypatch.setattr(acts, "_say_how_it_ends", lambda *a, **kw: [])

        def transition(project, ref, event, *, by="", facts=None, act=None, **kw):
            moves.append((str(ref).lstrip("#"), event.name, by, dict(facts or {})))
            if act is not None:
                answer = act()
                if answer is not None:
                    return SimpleNamespace(refused="", answer=answer, outcome=lambda k: "")
            if (facts or {}).get("note"):
                board.comment(ref, facts["note"])
            return SimpleNamespace(refused="", answer=None, outcome=lambda k: "ok")

        monkeypatch.setattr(door, "transition", transition)

        def asked(project, tracker, ticket, questions, *, trigger, lang, repo="", once=False,
                  park=True):
            from beeverforge.runtime.temporal import asks

            state["asked"].append((ticket.id, list(questions), trigger))
            return ask if ask is not None else asks.Asked(outcome=asks.ASKED, asked=1,
                                                          note="asked the requester")

        monkeypatch.setattr(acts, "_ask_the_record_first", asked)
        first = next(iter(board.cards.values()))
        # THE ONE PRE-FLIGHT CALL ALSO PLANS THE CARD (ready-before-the-lane): an answer about its
        # waits carries a plan of its criteria, or the platform refuses to start it
        if isinstance(getattr(sizer, "verdict", None), dict):
            sizer.verdict = planned(sizer.verdict, len(first.acceptance_criteria))
        return acts._do_preflight(PreflightInput(project="books", issue=first.id)), moves

    run.asked, run.emitted = state["asked"], state["emitted"]
    return run


def _first_waits_section(prompt: str) -> str:
    found = re.search(r"## Cards this card names[^\n]*\n(?P<refs>[^\n]*)", prompt)
    return found.group("refs") if found else ""


def _writes(moves):
    """The door's rows that change or speak on the card, without the sizer's `sized` record row,
    which moves nothing and tells nobody (#508)."""
    return [m for m in moves if m[1] != "SIZED"]


def test_a_card_that_says_another_card_owns_a_part_is_decided_to_wait_for_nothing(start):
    board = _Board([card(BELONGS, id="#134"), card("x", id="#146")])
    sizer = _Sizer(_judged(("#146", False, BELONGS)))

    verdict, moves = start(board, sizer)

    assert verdict.verdict == "fit", verdict
    assert "#146" in _first_waits_section(sizer.prompts[0]), "the judge was not asked about #146"
    written = board.cards["134"]
    assert written.waits_decided.by == "tech-lead" and written.depends_on == []
    assert written.waits_decided.because == BELONGS and written.waits_decided.at
    [note] = board.on("134")
    assert "no other card" in note and BELONGS in note
    assert "product owner" in note and "#134 waits for #146" in note
    assert [m[1] for m in _writes(moves)] == ["EDITED"], "the decision went around the card's door"


def test_a_card_that_works_once_two_cards_are_delivered_waits_for_both_and_is_not_started(
        start, monkeypatch, tmp_path):
    board = _Board([card(ONCE, id="#53"), card("a", id="#47"), card("b", id="#48")])
    sizer = _Sizer(_judged(("#47", True, ONCE), ("#48", True, ONCE)))

    verdict, moves = start(board, sizer)

    assert verdict.verdict == "waits", "a card that waits for open cards was started"
    assert [m[1] for m in _writes(moves)] == ["EDITED"], "the card was returned, not left in its queue"
    assert board.cards["53"].depends_on == ["#47", "#48"]
    [note] = board.on("53")
    assert note == waits.said_waits(["#47", "#48"], decision=board.cards["53"].waits_decided,
                                    card="#53", language="en")
    assert ONCE in note and "Tech Lead" in note and "does not wait for #47" in note
    assert "#47" in verdict.reasons and "#48" in verdict.reasons


def test_the_pickup_then_holds_it_and_says_nothing_it_has_not_already_said(start, monkeypatch,
                                                                           tmp_path):
    board = _Board([card(ONCE, id="#53"), card("a", id="#47"), card("b", id="#48")])
    start(board, _Sizer(_judged(("#47", True, ONCE), ("#48", True, ONCE))))
    decided = board.cards["53"]
    first_comment = board.on("53")

    said, _ = _world(monkeypatch, tmp_path, cards=[("53", ["#47", "#48"], [ONCE]),
                                                   ("47", [], ["a"]), ("48", [], ["b"])])
    said.extend(("53", b) for b in first_comment)
    real = acts._tracker_for(None)
    monkeypatch.setattr(acts, "_tracker_for", lambda p: SimpleNamespace(
        get_ticket=lambda ref: decided if str(ref).lstrip("#") == "53" else real.get_ticket(ref),
        comment=real.comment, comments=real.comments))
    _floor(monkeypatch, 3)

    assert _scan() == ["47", "48"]
    assert [b for r, b in said if r == "53"] == first_comment, "the wait was said twice"


@pytest.mark.parametrize("sentence", [m for m in MENTIONS if m not in (BELONGS, ONCE)])
def test_every_mention_reaches_the_judge_in_any_language_and_its_no_is_written(start, sentence):
    named = re.search(r"#(\d+)", sentence).group(0)
    board = _Board([card(sentence, id="#134"), card("x", id=named)])
    sizer = _Sizer(_judged((named, False, sentence)))

    verdict, _ = start(board, sizer)

    assert verdict.verdict == "fit"
    assert named in _first_waits_section(sizer.prompts[0])
    assert board.cards["134"].waits_decided is not None and board.cards["134"].depends_on == []
    assert len(board.on("134")) == 1


@pytest.mark.parametrize("sentence, other", [
    # a card of another repository — and this board holds a card of the same number, which the
    # other repository's card must never be taken for
    ("needs what acme/web#4 serves", card("same number, this board", id="#4")),
    ("as the old tracker's #90210 said", None),             # a number this board does not know
    ("the key colour is #ff0000", None),                    # no card at all
    ("totals match what #12 stored", card("closed", id="#12", state="closed")),
])
def test_a_card_named_that_is_not_open_on_this_board_needs_no_decision(start, sentence, other):
    board = _Board([card(sentence, id="#134"), *([other] if other else [])])
    sizer = _Sizer(_judged())

    verdict, moves = start(board, sizer)

    assert verdict.verdict == "fit"
    assert _first_waits_section(sizer.prompts[0]) == "", "the judge was asked about no open card"
    assert board.bodies == [] and board.said == [] and _writes(moves) == []
    assert board.cards["134"].waits_decided is None


def test_the_decision_is_written_exactly_once(start):
    board = _Board([card(BELONGS, id="#134"), card("x", id="#146")])
    sizer = _Sizer(_judged(("#146", False, BELONGS)))

    start(board, sizer)
    again, moves = start(board, sizer)

    assert again.verdict == "fit"
    # ITS VERDICT HOLDS FOR ITS TEXT AND ITS TREES (ready-before-the-lane): the second door asks
    # no model at all, so nothing is judged again
    assert len(sizer.prompts) == 1, "a card with a verdict for its text was asked again"
    assert len(board.bodies) == 1 and len(board.on("134")) == 1 and len(_writes(moves)) == 1


def test_a_decided_card_is_never_judged_whatever_its_text_names(start):
    board = _Board([card(BELONGS, id="#134", decided=decision(by="ana", because="")),
                    card("x", id="#146")])
    sizer = _Sizer(_judged())

    verdict, moves = start(board, sizer)

    assert verdict.verdict == "fit" and _writes(moves) == [] and board.said == []
    assert _first_waits_section(sizer.prompts[0]) == ""


@pytest.mark.parametrize("theirs, verdict", [([], "fit"), (["#146"], "waits")])
def test_what_a_person_decided_while_the_sizer_ran_is_never_overwritten(start, theirs, verdict):
    """The judgement is a model call, and a person may decide meanwhile: what they wrote is followed,
    and the Tech Lead's answer to the same question is neither written nor said."""
    from beeverforge.product.authoring import with_depends_on

    board = _Board([card(BELONGS, id="#134"), card("x", id="#146")])

    class _WhileAPersonDecides(_Sizer):
        def ask(self, **kw):
            answer = super().ask(**kw)
            board.update_body("134", with_depends_on("", theirs, by="ana", because="ana says so"))
            return answer

    said, moves = start(board, _WhileAPersonDecides(_judged(("#146", not theirs, BELONGS))))

    now = board.get_ticket("134")
    assert said.verdict == verdict and now.depends_on == theirs
    assert now.waits_decided.by == "ana" and now.waits_decided.because == "ana says so"
    assert len(board.bodies) == 1 and not [m for m in moves if m[1] == "EDITED"]


def test_a_card_that_cannot_be_read_again_is_told_the_decision_and_not_written(start):
    """The Tech Lead's decision is never written over a body nobody read: it is said on the card."""
    board = _Board([card(BELONGS, id="#134"), card("x", id="#146")])

    class _TheBoardGoesAway(_Sizer):
        def ask(self, **kw):
            answer = super().ask(**kw)

            def unread(ref):
                raise RuntimeError("API rate limit exceeded")
            board.get_ticket = unread
            return answer

    said, moves = start(board, _TheBoardGoesAway(_judged(("#146", False, BELONGS))))

    assert said.verdict == "fit" and board.bodies == []
    assert len(board.on("134")) == 1 and "#146" in board.on("134")[0]
    assert not [m for m in moves if m[1] == "EDITED"]


def test_an_answer_that_leaves_a_named_card_out_is_no_decision(start):
    board = _Board([card(ONCE, id="#53"), card("a", id="#47"), card("b", id="#48")])
    sizer = _Sizer(_judged(("#47", True, ONCE)))

    verdict, moves = start(board, sizer)

    assert verdict.verdict == "undecided", "a half answer was taken for a decision"
    assert board.bodies == [] and _writes(moves) == []
    assert board.cards["53"].waits_decided is None


def test_when_the_judge_cannot_run_the_card_is_neither_started_nor_returned_and_it_is_said_once(
        start):
    board = _Board([card(BELONGS, id="#134"), card("x", id="#146")])
    sizer = _Sizer(fails="the model is not reachable")

    first, moves = start(board, sizer)
    second, _ = start(board, sizer)

    for verdict in (first, second):
        assert verdict.verdict == "undecided", verdict
    assert moves == [], "the card was moved or written while nobody could decide"
    [said] = board.on("134")
    assert "#146" in said and "next poll" in said
    assert start.asked == []


def test_after_a_bounded_number_of_tries_a_person_is_asked_through_the_question_loop(start):
    board = _Board([card(BELONGS, id="#134"), card("x", id="#146")])
    sizer = _Sizer(fails="the model is not reachable")

    verdicts = [start(board, sizer)[0].verdict for _ in range(acts.JUDGE_TRIES)]

    assert verdicts == ["undecided"] * (acts.JUDGE_TRIES - 1) + ["asked"]
    [(ref, [question], trigger)] = start.asked
    assert ref == "#134" and trigger == "waits"
    assert "#146" in question and BELONGS in question and "product owner" in question
    assert board.cards["134"].waits_decided is None


def test_a_project_that_does_not_size_asks_a_person_at_once(start):
    board = _Board([card(BELONGS, id="#134"), card("x", id="#146")])

    verdict, _ = start(board, _Sizer(_judged()), enabled=False)

    assert verdict.verdict == "asked" and len(start.asked) == 1


def test_a_split_child_nobody_decided_for_is_judged_at_its_start_as_any_card_is(start):
    """A child is rehearsed before it starts, so the question rides in that call; one written before
    a split decided its children's waits is decided there, and its parent is never asked about."""
    child = card(BELONGS, id="#134", title=f"Second part {acts._SPLIT_CHILD_MARK}120]")
    board = _Board([child, card("x", id="#146"), card("the parent", id="#120")])
    sizer = _Sizer(_judged(("#146", False, BELONGS)))

    verdict, _moves = start(board, sizer)

    assert verdict.verdict == "fit" and start.asked == []
    [prompt] = sizer.prompts
    assert "#146" in prompt
    decided = board.get_ticket("#134")
    assert decided.depends_on == [] and decided.waits_decided.by == "tech-lead"


def test_a_decision_the_board_refuses_is_said_on_the_card_and_followed(start):
    """A body that cannot be written is not a decision lost: the card says it, once, and this start
    follows it."""
    class _ReadOnly(_Board):
        def update_body(self, ref, body):
            raise RuntimeError("the board takes no edits")

    board = _ReadOnly([card(ONCE, id="#134"), card("a", id="#47"), card("b", id="#48")])

    verdict, _ = start(board, _Sizer(_judged(("#47", True, ONCE), ("#48", True, ONCE))))

    assert verdict.verdict == "waits"
    [said] = board.on("134")
    assert "#47, #48" in said and "Tech Lead" in said


class _TwoRepositories(_Board):
    """A board of two repositories, answering as GitHub's adapter does: a card's id is its bare
    number whichever repository it is in, and a bare reference is the default repository's card."""

    def get_ticket(self, ref):
        found = self.cards.get(str(ref))
        if found is None:
            raise KeyError(f"not found: {ref}")
        return found.model_copy(update={"id": "#" + str(found.id).split("#")[-1]})

    def update_body(self, ref, body):
        self.bodies.append((str(ref), body))


def test_a_card_of_a_second_repository_is_judged_and_written_where_it_lives(start):
    board = _TwoRepositories([])
    board.cards = {c.id: c for c in (
        card("the tables belong to #7", id="acme/web#4"), card("x", id="acme/web#7"),
        card("the other repository's fourth card", id="#4"), card("y", id="#7", state="closed"))}

    verdict, _ = start(board, _Sizer(_judged(("acme/web#7", True, "the tables belong to #7"))))

    assert verdict.verdict == "waits"
    [(ref, body)] = board.bodies
    assert ref == "acme/web#4", "the decision was written on another repository's card"
    assert parse_ticket_body(id="4", title="", body=body, repo="acme/web").depends_on == [
        "acme/web#7"]


def test_a_card_of_a_second_repository_is_held_under_its_own_name_and_told_once(start, monkeypatch,
                                                                                tmp_path):
    """The pickup's sentence is the one the decision already said: it names `acme/web#4`, the card, and
    never `#4`, which the tracker answers it with and which is the default repository's card."""
    board = _TwoRepositories([])
    board.cards = {c.id: c for c in (card("the tables belong to #7", id="acme/web#4"),
                                     card("x", id="acme/web#7"))}
    start(board, _Sizer(_judged(("acme/web#7", True, "the tables belong to #7"))))
    [decided] = board.on("acme/web#4")
    [(_, body)] = board.bodies
    read = {"acme/web#4": parse_ticket_body(id="#4", title="t", body=body, repo="acme/web"),
            "acme/web#7": card("x", id="#7")}
    said, _ = _world(monkeypatch, tmp_path, cards=[])

    admitted = asyncio.run(acts._not_while_a_prerequisite_is_open(
        "dsk", list(read), list(read), read, tracker=acts._tracker_for(None)))

    assert admitted == ["acme/web#7"]
    assert [(ref, text) for ref, text in said] == [("acme/web#4", decided)]


def test_when_nobody_can_be_asked_the_card_goes_to_a_person_with_the_question(start, monkeypatch):
    """The card goes back to the BACKLOG awaiting refinement with the question on its record —
    what a card waits for is the card's own, the product owner's to settle, never a park in the
    column of the parked jobs — and the question that reached nobody is not put a second time."""
    from beeverforge.runtime import endings
    from beeverforge.runtime.temporal import asks

    again: list = []
    monkeypatch.setattr(endings, "ask_the_product_owner",
                        lambda *a, **kw: again.append(a) or "asked")
    board = _Board([card(BELONGS, id="#134"), card("x", id="#146")])

    verdict, moves = start(board, _Sizer(_judged()), enabled=False,
                           ask=asks.Asked(outcome=asks.NOBODY, note="nobody"))

    assert verdict.verdict == "not_ready"
    [(ref, event, _by, facts)] = moves
    assert ref == "134" and event == "REFUSED", event
    ended = facts[endings.ENDED]
    assert "#146" in ended["reason"] and ended["found_by"] == endings.START_CHECK
    assert ended["cause"] == "card-content" and again == []


def test_the_decision_and_its_comment_speak_the_projects_language(start):
    board = _Board([card("as tabelas pertencem ao #146", id="#134"), card("x", id="#146")])

    start(board, _Sizer(_judged(("#146", False, "as tabelas pertencem ao #146"))),
          language="pt-BR")

    [note] = board.on("134")
    assert "não espera" in note and "PO" in note and "as tabelas pertencem ao #146" in note


def test_portugals_portuguese_is_the_brazilian_sentence_rendered_for_portugal():
    """Through this step's own sentences: the voice serves Portugal its own spelling, and removing
    the rendering (`voice._pick`'s Portugal branch) turns this red."""
    from beeverforge.product import voice

    recorded = {lang: voice.waits_recorded(number="#134", waits=[], language=lang)
                for lang in ("pt-BR", "pt-PT")}
    assert recorded["pt-BR"].startswith("Registrado:")
    assert recorded["pt-PT"].startswith("Registado:") and "Registrado" not in recorded["pt-PT"]
    ask = {lang: voice.waits_confirmation(number="#134", waits=["#146"], language=lang)
           for lang in ("pt-BR", "pt-PT")}
    assert "registro no" in ask["pt-BR"] and "registo no" in ask["pt-PT"]
    already = {lang: voice.waits_recorded(number="#134", waits=[], already=True, language=lang)
               for lang in ("en", "pt-BR", "pt-PT")}
    assert already["pt-BR"] != already["en"]
    assert all("#134" in said for said in already.values())


def test_the_judge_is_asked_in_the_sizing_call_and_its_answer_parsed():
    from beeverforge.adapters.agent.base import AgentContext
    from beeverforge.adapters.agent.techlead import _ticket_text

    text = (ROOT / "beeverforge/org_defaults/roles/sizer.md").read_text()
    assert '"waits"' in text and "must that card be delivered before" in text.lower()
    ctx = AgentContext(ticket=card(BELONGS), waits_to_judge=["#146"])
    assert "#146" in _first_waits_section(_ticket_text(ctx))
    assert "Cards this card names" not in _ticket_text(AgentContext(ticket=card(BELONGS)))
    parsed = acts._parse_verdict("```json\n" + json.dumps(
        _judged(("#146", "no", BELONGS), ("#147", True, "x" * 900))) + "\n```")
    assert parsed.waits[0] == {"card": "#146", "waits": False, "because": BELONGS}
    assert parsed.waits[1]["waits"] is True and len(parsed.waits[1]["because"]) <= 300


def test_the_claude_brief_carries_the_same_question():
    from beeverforge.adapters.agent.base import AgentContext, ticket_brief

    assert "#146" in _first_waits_section(ticket_brief(AgentContext(
        ticket=card(BELONGS), waits_to_judge=["#146"])))


# ── 5. a person overrules, and it sticks ─────────────────────────────────────────────────────────

ADMIN = "U0ADMIN"


@pytest.fixture
def held(monkeypatch, world):
    """Card 134, typed straight on the board, decided by the Tech Lead to wait for 146."""
    from beeverforge.product.authoring import with_depends_on

    world.board.tickets.clear()
    world.board._add(146, "Decision tables", "## Objective\n\nthe tables\n")
    world.board._add(134, "Show the list", with_depends_on(
        "## Objective\n\nshow it\n\n## Acceptance criteria\n\n- " + BELONGS + "\n", ["#146"],
        by="tech-lead", at="2026-12-10T10:00:00+00:00", because=BELONGS))
    world.board._add(135, "Typed by hand", "## Objective\n\nnobody decided\n")
    return world


def _parsed(world, number):
    return parse_ticket_body(id=str(number), title="", body=world.board.tickets[number].body,
                             repo="a/b")


def test_a_persons_none_on_a_card_typed_by_hand_is_a_decision_that_sticks(held):
    mod, _ = held()

    res = mod.correct_split(134, actor=ADMIN, depends_on=[],
                            because="#146 is the other half, not a prerequisite")

    assert res.ok, res
    parsed = _parsed(held, 134)
    assert parsed.depends_on == [] and parsed.waits_decided.by == ADMIN
    assert parsed.waits_decided.because == "#146 is the other half, not a prerequisite"
    note = next(b for r, b in held.tracker.comments if r.lstrip("#") == "134")
    said = note.replace("#146 is the other half, not a prerequisite", "<why>")
    assert ADMIN in said and "#146" in said and "<why>" in said, note
    assert "requirement" not in said.lower(), "a card typed by hand carries out no requirement"


def test_a_persons_none_on_a_card_nobody_decided_for_is_written(held):
    mod, _ = held()

    res = mod.correct_split(135, actor=ADMIN, depends_on=[])

    assert res.ok and not res.existed, res
    assert _parsed(held, 135).waits_decided.by == ADMIN
    [note] = [b for r, b in held.tracker.comments if r.lstrip("#") == "135"]
    assert "Nobody had decided what it waits for before" in note


def test_a_persons_list_is_a_decision_and_a_cycle_is_refused(held):
    mod, _ = held()

    assert mod.correct_split(135, actor=ADMIN, depends_on=["#134"]).ok
    assert _parsed(held, 135).depends_on == ["#134"] and _parsed(held, 135).waits_decided.by == ADMIN
    cycle = mod.correct_split(146, actor=ADMIN, depends_on=["#135"])
    assert cycle.ok is False and "#135" in cycle.detail


def test_a_wait_this_board_does_not_show_never_keeps_another_from_being_taken_out(held):
    """The pickup lets a card of another repository stand in the list. Correcting the rest must not be
    refused for it, while a NEW wait on a card nobody can find still is."""
    from beeverforge.product.authoring import with_depends_on

    held.board._add(137, "Waits for two", with_depends_on(
        "## Objective\n\nx\n", ["#146", "other/lib#4"], by="tech-lead",
        at="2026-12-10T10:00:00+00:00"))
    mod, _ = held()

    taken_out = mod.correct_split(137, actor=ADMIN, depends_on=["other/lib#4"])
    added = mod.correct_split(137, actor=ADMIN, depends_on=["other/lib#4", "#999"])

    assert taken_out.ok, taken_out
    assert _parsed(held, 137).depends_on == ["other/lib#4"]
    assert _parsed(held, 137).waits_decided.by == ADMIN
    assert added.ok is False and "999" in added.detail, added


@pytest.mark.parametrize("stood, said", [
    ("#137", "itself"), ("#138", "already waits for it")])
def test_itself_and_a_circle_are_refused_even_when_the_card_already_carries_them(held, stood, said):
    """A fence typed by hand can hold either: said again by a person, it would stand in their name."""
    from beeverforge.product.authoring import with_depends_on

    text = "## Objective\n\nx\n"
    held.board._add(137, "Holds it", with_depends_on(text, [stood], by="", at=""))
    held.board._add(138, "Waits for 137", with_depends_on(text, ["#137"], by="", at=""))
    mod, _ = held()

    refused = mod.correct_split(137, actor=ADMIN, depends_on=[stood, "#146"])
    taken_out = mod.correct_split(137, actor=ADMIN, depends_on=["#146"])

    assert refused.ok is False and said in refused.detail, refused
    assert taken_out.ok and _parsed(held, 137).depends_on == ["#146"], taken_out


def test_a_depends_on_of_another_shape_on_one_card_stops_no_other_from_being_corrected(held):
    held.board._add(137, "Typed by hand", "---\ndepends_on: 7\n---\n\n## Objective\n\nx\n")
    held.board._add(138, "Undecided", "## Objective\n\nx\n")
    mod, _ = held()

    assert mod.correct_split(138, actor=ADMIN, depends_on=[]).ok
    assert mod.correct_split(138, actor=ADMIN, depends_on=["#146"]).ok


def test_on_a_board_of_two_repositories_each_card_is_found_by_its_own_reference():
    from beeverforge.product.module import _a_wait_that_cannot_be

    # a board's card as `circles.of_the_board` reads it: with its state and its title
    board = [SimpleNamespace(number="acme/web#7", title="", body="", state="open"), SimpleNamespace(
        number="12", title="", state="open",
        body="---\ndepends_on: [\"acme/web#7\"]\n---\n\n## Objective\n\nx\n")]

    def why(number, *waits):
        return _a_wait_that_cannot_be(number, list(waits), board, default_repo="o/app")

    assert why("12", "acme/web#7") == ""
    assert "not on the board" in why("12", "#7")
    assert "itself" in why("acme/web#7", "acme/web#7")
    assert "already waits for it" in why("acme/web#7", "#12")


def test_the_criteria_of_a_card_typed_by_hand_are_still_not_split_corrected(held):
    mod, _ = held()

    for asked in ({"criteria": ["x"]}, {"criteria": ["x"], "depends_on": ["#146"]}):
        res = mod.correct_split(135, actor=ADMIN, **asked)
        assert res.ok is False and "straight on the board" in res.detail, asked
    assert _parsed(held, 135).waits_decided is None, "half of a refused correction was written"


async def test_the_row_carries_the_persons_reason(monkeypatch):
    from beeverforge.actions import catalog
    from tests.test_a_cards_dependencies_hold_it_and_its_split_can_be_corrected import (
        _splitting,
    )

    module, run = _splitting(monkeypatch)
    out = await run(project="acme", number="134", by=_actor(), yes=True, depends_on="none",
                    reason="146 is the other half")
    assert out.ok and module.asked[0]["depends_on"] == []
    assert module.asked[0]["because"] == "146 is the other half"
    assert "reason" in catalog.CATALOG["product_correct_split"].optional
    assert "wait" in catalog.CATALOG["product_correct_split"].choose_when


def test_the_product_owner_has_the_act_that_says_what_a_card_waits_for():
    from beeverforge.product import acts as po_acts
    from beeverforge.product import role

    answer = role.read_answer("You are right: #134 does not need #146 first.\n"
                               "[[ESPERA: #134; nenhum; 146 is the other half]]")
    assert answer.gesture == "waits" and answer.gesture_args["number"] == "#134"
    assert answer.gesture_args["waits"] == "nenhum"
    assert answer.gesture_args["reason"] == "146 is the other half"
    assert "[[ESPERA" not in answer.text
    listed = role.read_answer("[[ESPERA: #134; #146, acme/web#4]]")
    assert listed.gesture_args["waits"] == "#146, acme/web#4"
    procedure = po_acts.procedure("waits")
    assert "[[ESPERA:" in procedure and "factory's owner" in procedure
    assert role.STAGED_AFTER_YOUR_REPLY in procedure
    assert "[[ESPERA:" in po_acts.grammar("facts") and "[[ESPERA:" in po_acts.inline()


def test_the_act_is_staged_for_a_yes_and_the_yes_writes_the_decision(monkeypatch):
    from beeverforge.product import confirm, engine

    staged: list[dict] = []
    monkeypatch.setattr(engine, "remember", lambda thread, entry, **kw: staged.append(entry) or "")
    monkeypatch.setattr(engine, "offer", lambda project, thread, text: text)
    project = SimpleNamespace(name="acme", language="en", product=SimpleNamespace(
        agent_name="", admins=[], accept_on_behalf=False))
    monkeypatch.setattr("beeverforge.product.module.may_act", lambda *a, **k: True)

    asked = engine._run_intent(project, "waits",
                               {"number": "#134", "waits": "none", "reason": "other half",
                                "preamble": "", "later": ""},
                               module=SimpleNamespace(), lang="en", user="U1", thread="t")

    assert staged and staged[0]["kind"] == "waits" and staged[0]["depends_on"] == []
    assert "#134" in asked and "no other card" in asked

    calls: list[dict] = []

    class _Module:
        def correct_split(self, number, **kw):
            from beeverforge.product.authoring import WriteResult

            calls.append({"number": number, **kw})
            return WriteResult(ok=True, ref=f"#{number}")

    said = confirm._EXECUTORS["waits"](project, staged[0], module=_Module(), user="U1", lang="en")
    assert calls == [{"number": "134", "actor": "U1", "depends_on": [],
                      "because": "other half"}]
    assert "#134" in str(said)


@pytest.mark.parametrize("said, staged", [
    ("nenhum", []), ("nenhum outro cartão", []), ("No other card.", []),
    ("#146, acme/web#4", ["146", "acme/web#4"]), ("DAR-7", ["DAR-7"]),
    ("the tables", None), ("", None), ("nenhum, #146 é a outra metade", None),
    ("none (it does not wait for #146)", None)])
def test_what_the_act_stages_is_the_cards_named_or_none_and_nothing_it_cannot_read(
        said, staged, monkeypatch):
    """An answer that names no card and does not say "none" is no decision: nothing waits for a yes."""
    from beeverforge.product import engine

    kept: list[dict] = []
    monkeypatch.setattr(engine, "remember", lambda thread, entry, **kw: kept.append(entry) or "")
    monkeypatch.setattr(engine, "offer", lambda project, thread, text: text)
    monkeypatch.setattr("beeverforge.product.module.may_act", lambda *a, **k: True)

    engine._run_intent(_a_project(), "waits", {"number": "#134", "waits": said, "reason": "",
                                               "preamble": "", "later": ""},
                       module=SimpleNamespace(), lang="en", user="U1", thread="t")

    assert [e["depends_on"] for e in kept] == ([] if staged is None else [staged])


def test_the_two_languages_carry_every_sentence_of_a_wait():
    d = decision()
    for language in ("en", "pt-BR"):
        for sentence in (waits.said_waits(["#146"], decision=d, card="#134", language=language),
                         waits.said_no_wait([("#146", BELONGS)], decision=d, card="#134",
                                            language=language),
                         waits.said_undecided([("#146", BELONGS)], language=language),
                         waits.asked_of_a_person([("#146", BELONGS)], card="#134",
                                                 language=language)):
            assert "#146" in sentence and "{" not in sentence, (language, sentence)
    assert waits.said_waits(["#146"], decision=d, card="#134", language="en") != \
        waits.said_waits(["#146"], decision=d, card="#134", language="pt-BR")


# ── a reason longer than the dictated limit is refused in a sentence, never a crash ───────────

def _a_project():
    return SimpleNamespace(name="acme", language="en", product=SimpleNamespace(
        agent_name="", admins=["U1"], accept_on_behalf=False))


def test_a_reason_longer_than_the_dictated_limit_is_refused_through_the_real_act():
    """`[[ESPERA: #134; nenhum; <more than the limit>]]` once rebound `said` to a string and then
    called it: the turn failed with a TypeError. The real act, with nothing stood in for the
    staging, answers the sentence and stages nothing."""
    from beeverforge.product import engine

    too_long = "x" * (engine.DICTATED_LIMIT + 1)
    asked = engine._run_intent(
        _a_project(), "waits",
        {"number": "#134", "waits": "nenhum", "reason": too_long, "preamble": "", "later": ""},
        module=SimpleNamespace(), lang="en", user="U1", thread="t-too-long")

    assert str(engine.DICTATED_LIMIT + 1) in asked and str(engine.DICTATED_LIMIT) in asked, asked


def test_a_reason_at_the_dictated_limit_is_not_refused():
    from beeverforge.product import engine

    entry, refused = engine._waits_entry(
        {"number": "#134", "waits": "none", "reason": "y" * engine.DICTATED_LIMIT},
        channel="C1", user="U1", lang="en")

    assert refused == "" and entry is not None and len(entry["reason"]) == engine.DICTATED_LIMIT


def test_a_reason_too_long_in_a_batch_of_waits_is_refused_in_a_sentence():
    from beeverforge.product import engine

    entry, refused = engine._BATCH_ENTRIES["waits"](
        {"number": "#134", "waits": "none", "reason": "z" * (engine.DICTATED_LIMIT + 1)},
        channel="C1", user="U1", lang="en")

    assert entry is None and str(engine.DICTATED_LIMIT + 1) in refused


async def test_the_row_refuses_a_reason_longer_than_the_dictated_limit(monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.product.engine import DICTATED_LIMIT
    from tests.test_a_cards_dependencies_hold_it_and_its_split_can_be_corrected import (
        _splitting,
    )

    module, run = _splitting(monkeypatch)
    out = await run(project="acme", number="134", by=_actor(), yes=True, depends_on="none",
                    reason="r" * (DICTATED_LIMIT + 1))

    assert out.code == catalog.INVALID and module.asked == []
    assert str(DICTATED_LIMIT + 1) in out.message
    ok = await run(project="acme", number="134", by=_actor(), yes=True, depends_on="none",
                   reason="r" * DICTATED_LIMIT)
    assert ok.ok and len(module.asked) == 1


# ── a person's decision that equals the one on the card is still theirs ───────────────────────

def _decided_by_the_tech_lead(world, number, refs):
    from beeverforge.product.authoring import with_depends_on

    world.board._add(number, "Decided", with_depends_on(
        "## Objective\n\nx\n", refs, by="tech-lead", at="2026-12-10T10:00:00+00:00",
        because="the sizer's sentence"))


def test_a_persons_none_on_a_card_the_tech_lead_decided_none_is_written_in_their_name(held):
    """Same list, new decider: the card says the person decided it, with their reason."""
    _decided_by_the_tech_lead(held, 136, [])
    mod, _ = held()

    res = mod.correct_split(136, actor=ADMIN, depends_on=[], because="it is the other half")

    assert res.ok and not res.existed, res
    decided = _parsed(held, 136).waits_decided
    assert decided.by == ADMIN and decided.because == "it is the other half"


def test_a_persons_list_equal_to_the_tech_leads_is_written_in_their_name(held):
    mod, _ = held()

    res = mod.correct_split(134, actor=ADMIN, depends_on=["#146"], because="yes, it waits")

    assert res.ok and not res.existed, res
    assert _parsed(held, 134).waits_decided.by == ADMIN


def test_an_equal_list_with_a_card_this_board_does_not_show_is_still_theirs(held):
    _decided_by_the_tech_lead(held, 138, ["other/lib#4"])
    mod, _ = held()

    res = mod.correct_split(138, actor=ADMIN, depends_on=["other/lib#4"], because="yes, it waits")

    assert res.ok and not res.existed, res
    assert _parsed(held, 138).waits_decided.by == ADMIN


def test_a_key_typed_in_lowercase_is_the_boards_card(held, monkeypatch):
    """`dar-9 waits for dar-7`, as people type it: both are the board's own cards."""
    cards = held.board.tickets
    held.board._add("DAR-7", "The tables", "## Objective\n\nx\n")
    held.board._add("DAR-9", "The list", "## Objective\n\nx\n")
    monkeypatch.setattr(held.tracker, "get_ticket", lambda ref: cards[ref.lstrip("#")])
    monkeypatch.setattr(held.tracker, "update_body", lambda ref, body: cards.update(
        {ref.lstrip("#"): cards[ref.lstrip("#")].model_copy(update={"body": body})}))
    mod, _ = held()

    written = mod.correct_split("dar-9", actor=ADMIN, depends_on=["dar-7"])
    itself = mod.correct_split("DAR-9", actor=ADMIN, depends_on=["dar-9"])

    assert written.ok, written
    assert _parsed(held, "DAR-9").depends_on == ["DAR-7"]
    assert itself.ok is False and "itself" in itself.detail, itself


def test_the_same_person_saying_the_same_thing_twice_writes_once_and_says_it_was_so(held):
    mod, _ = held()
    first = mod.correct_split(135, actor=ADMIN, depends_on=[], because="r")
    comments = len(held.tracker.comments)

    again = mod.correct_split(135, actor=ADMIN, depends_on=[], because="r")

    assert first.ok and not first.existed
    assert again.ok and again.existed
    assert len(held.tracker.comments) == comments


def test_the_yes_to_a_decision_already_on_the_card_claims_no_write(held):
    from beeverforge.product import confirm

    mod, _ = held()
    mod.correct_split(135, actor=ADMIN, depends_on=[], because="r")
    project = SimpleNamespace(name="acme", language="en")
    entry = {"kind": "waits", "number": "#135", "depends_on": [], "reason": "r"}

    said = str(confirm._EXECUTORS["waits"](project, entry, module=mod, user=ADMIN, lang="en"))

    assert "already" in said.lower() and "left on the card" not in said.lower(), said


async def test_the_row_through_the_real_module_says_when_nothing_was_written(held, monkeypatch):
    """A person's `none` twice: the first writes, the second answers that nothing changed, never
    "corrected the split"."""
    from beeverforge.actions import Actor, catalog

    mod, _ = held()
    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_kw: (mod, mod.project, None))
    run = catalog.CATALOG["product_correct_split"].run

    first = await run(project="acme", number="135", by=Actor(id=ADMIN, via="panel", admin=True), yes=True, depends_on="none")
    again = await run(project="acme", number="135", by=Actor(id=ADMIN, via="panel", admin=True), yes=True, depends_on="none")

    assert first.ok and "corrected the split" in first.message
    assert again.ok and again.data["existed"] is True
    assert "nothing was changed" in again.message and "corrected" not in again.message


# ── a breakdown that gave no answer, or an unreadable one, has decided nothing ─────────────────

def _filed_for(depends_on, builds_on=()):
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    draft = IssueDraft.model_validate({"title": "t", "objective": "o", "cites": 6,
                                       "acceptance_criteria": ["works once #47 is delivered"],
                                       **({} if depends_on is ABSENT else {"depends_on": depends_on})})
    body = issue_body(draft, requirement_path="r/0006.md", docs_repo="a/docs", depends_on=builds_on,
                      waits_by="tech-lead", waits_at="2026-12-10T10:00:00+00:00")
    return parse_ticket_body(id="#9", title="t", body=body, repo="a/b")


ABSENT = object()


@pytest.mark.parametrize("answer", [ABSENT, None, {"x": 1}, True, "", [None], [True],
                                    [{"ref": "#12"}], ["#12", ""]],
                         ids=["absent", "null", "an-object", "a-boolean", "an-empty-string",
                              "a-list-of-null", "a-list-of-a-boolean", "a-list-of-an-object",
                              "a-list-with-a-blank"])
def test_a_breakdown_that_gave_no_readable_answer_files_the_card_undecided(answer):
    parsed = _filed_for(answer)

    assert parsed.waits_decided is None, "an answer nobody gave was filed as 'waits for nothing'"


def test_a_card_that_builds_on_another_of_its_breakdown_is_decided_by_the_breakdowns_writer():
    """The draft gave no `depends_on`, but the breakdown said which of its cards it builds on: that
    wait is the writer's decision, never one with nobody's name on it."""
    parsed = _filed_for(ABSENT, builds_on=("#31",))

    assert parsed.depends_on == ["#31"]
    assert parsed.waits_decided.by == "tech-lead" and parsed.waits_decided.at


@pytest.mark.parametrize("answer, refs", [([], []), (["#12"], ["#12"]), ("#47", ["#47"]),
                                          ([12], ["#12"]), (12, ["#12"])])
def test_a_breakdown_that_answered_decided_it_even_for_nothing(answer, refs):
    parsed = _filed_for(answer)

    assert parsed.waits_decided is not None and parsed.waits_decided.by == "tech-lead"
    assert parsed.depends_on == refs


@pytest.mark.parametrize("answer, refs", [("#47", ["#47"]), (12, ["#12"]), ([], []),
                                          ({"x": 1}, None), (True, None), ("", None)])


def test_a_card_written_again_is_read_as_its_first_draft_was(answer, refs):
    """The floor or the judge sends a draft back: what the second one says the card waits for goes
    through the reader the first one went through, and no answer is still no answer."""
    from tests.test_a_card_is_drafted_and_judged_before_the_yes import (
        ISSUE,
        _judge_says,
        _vet_ready,
    )

    verdicts = iter([_judge_says(1, findings=["say which month"]), _judge_says(5)])
    kept, why = _vet_ready({**ISSUE, "depends_on": ["#9"]}, judge=lambda prompt: next(verdicts),
                           redraft=lambda prompt: {"depends_on": answer})

    assert why == "" and kept["depends_on"] == refs


# ── a card that could not be read is not a card that waits for nothing ────────────────────────

class _UnreadableBoard(_Board):
    """A board whose forge answers with a rate limit when the card is read."""

    def get_ticket(self, ref):
        raise RuntimeError("API rate limit exceeded")


def test_a_card_that_could_not_be_read_at_its_start_is_neither_started_nor_sized_as_before(
        start, caplog):
    """`to_judge` once answered `[]` for a card it could not read, so `degrade` returned a fit and
    the job started a card whose text may name open cards. 'Could not tell' is not 'nothing to
    decide': the card stays queued, and the log names it."""
    board = _UnreadableBoard([card(BELONGS, id="#134"), card("x", id="#146")])

    with caplog.at_level(logging.WARNING):
        verdict, moves = start(board, _Sizer(_judged()))

    assert verdict.verdict == "undecided", verdict
    assert moves == [] and "BEEVERFORGE_WAITS_UNREAD" in caplog.text
    assert "it is not started" in caplog.text and "as before" not in caplog.text
    [(issue, kind, said)] = [e[:3] for e in start.emitted if e[3] == "undecided"]
    assert issue == "#134" and kind == "warning" and "stays queued" in said


def test_what_a_card_names_and_the_board_cannot_say_is_logged_by_name(caplog):
    """`_waits_to_judge`'s two branches that decide nothing say so in the log, tagged: a card the
    board does not hold, and one that could not be read just now (and is then asked about)."""
    class _Tracker:
        def get_ticket(self, ref):
            if ref == "#146":
                raise KeyError("not found")
            raise RuntimeError("API rate limit exceeded")

    project = SimpleNamespace(forge=SimpleNamespace(repo="o/app"),
                              tracker=SimpleNamespace(repo="o/app"))
    both = card("it belongs to #146 and builds on #147", id="#134")

    with caplog.at_level(logging.INFO):
        asked = acts._waits_to_judge(project, _Tracker(), both)

    assert [ref for ref, _ in asked] == ["#147"], asked
    assert "BEEVERFORGE_WAITS_NAMED_NOT_ON_THE_BOARD" in caplog.text
    assert "BEEVERFORGE_WAITS_NAMED_UNREAD" in caplog.text
