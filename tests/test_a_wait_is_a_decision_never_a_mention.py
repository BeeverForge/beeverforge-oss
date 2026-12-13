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
  3. the cards the Tech Lead writes are decided when they are written.
"""
# ruff: noqa: F811 — imported fixtures are used as arguments

from __future__ import annotations

import json
import logging
import subprocess as sp
from pathlib import Path
from types import SimpleNamespace

import pytest

import beeverforge.runtime.temporal.activities as acts
from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket, WaitsDecision
from beeverforge.runtime import waits
from tests.test_a_cards_dependencies_hold_it_and_its_split_can_be_corrected import (
    _floor,
    _scan,
    _world,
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
    never held by a pattern at pickup."""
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
