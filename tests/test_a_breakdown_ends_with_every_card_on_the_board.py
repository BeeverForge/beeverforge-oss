"""A requirement's breakdown ends with every card on the board, and a card waits for a card, never
for a title.

SEEN ON A DEPLOYMENT: 48 open cards waited on 8 titles no card carried. A breakdown files a card
that builds on a refused one waiting on that one's TITLE, because it has no number yet, and nothing
ever wrote the number: the part was filed later under a better title, or could not be filed at all
("its work is already in cards …"), and the cards behind it were called ready to queue by one screen
and left out of the queue by another, with the advice to delete the wait.

What these pin, through the real `file_issues`, the real vet over the real floor, and the card's own
door: a draft is not refused for the name it gives a known proof, nor for a card it needs and did not
list; the next breakdown is told the parts with no card and why each was refused, files them, and the
cards that wait are given the number, whatever title the part got; twice is once; what nobody can
place stays a wait, said as such, and is never called ready; and the cards already on a board are
repaired by a command that writes nothing until it is told to.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts.ticket import TECH_LEAD
from beeverforge.product import cards
from beeverforge.product.role import IssueDraft
from beeverforge.product.triage import Ticket as BoardCard
from tests.test_a_refused_front_files_its_dependents_as_waiting import _module
from tests.test_a_wait_is_a_decision_never_a_mention import (  # noqa: F401 — `start` is a fixture
    _Sizer,
    start,
)

STORE = "REQ-0066: Common records of a run, insert-only, tied to the assignment they execute"
SHORT = "Insert-only run records"
SHOW, EXPORT = "Show the records of a run", "Export the records of a run"


def _front(title, *builds_on, **kw):
    return IssueDraft(**{"title": title, "objective": "Every run leaves its records.",
                         "acceptance_criteria": ["A run leaves one record for each step"],
                         "proves_with": ["test"], "cites": 66, "builds_on": list(builds_on),
                         "depends_on": [], **kw})


class _Live:
    """A board that keeps what is written to it: the tracker the breakdown files in, and the read
    of the board (`tickets`)."""

    def __init__(self, *tickets):
        self.cards = {t.number: t for t in tickets}
        self.comments_on: dict[str, list[str]] = {}
        self.writes: list[str] = []

    def _at(self, ref) -> str:
        return str(ref).lstrip("#")

    def find_ticket(self, *, title):
        return next((f"#{n}" for n, t in self.cards.items()
                     if t.title == title and t.state == "open"), None)

    def create_ticket(self, *, title, body, **_kw):
        number = str(max((int(n) for n in self.cards), default=100) + 1)
        self.cards[number] = BoardCard(number=number, title=title, body=body, column="Backlog")
        return f"#{number}"

    def ticket_url(self, ref):
        return f"https://forge/a/b/issues/{self._at(ref)}"

    def get_ticket(self, ref):
        t = self.cards[self._at(ref)]
        return parse_ticket_body(id=f"#{t.number}", title=t.title, body=t.body,
                                 repo="a/b").model_copy(update={"state": t.state})

    def update_body(self, ref, body):
        self.writes.append(self._at(ref))
        self.cards[self._at(ref)] = self.cards[self._at(ref)].model_copy(update={"body": body})

    def comment(self, ref, body):
        self.comments_on.setdefault(self._at(ref), []).append(body)

    def comments(self, ref):
        return [SimpleNamespace(body=b) for b in self.comments_on.get(self._at(ref), [])]

    def read(self, **_kw):
        return list(self.cards.values()), ""

    def titled(self, title) -> str:
        return next(n for n, t in self.cards.items() if t.title == title)


@pytest.fixture(autouse=True)
def _a_door_of_this_tests(monkeypatch, tmp_path):
    """The card's door with the board the test keeps: nothing is placed, nothing is remembered."""
    import beeverforge.lifecycle as lifecycle
    from beeverforge.memory import store as loops

    kept: dict[str, list] = {}
    monkeypatch.setattr(loops, "read", lambda name, **_k: list(kept.get(name, [])))
    monkeypatch.setattr(loops, "write", lambda name, rows: kept.setdefault(name, []).extend(rows)
                        or True)

    def door(project, ref, event, *, by, facts, act=None, tracker=None, **_kw):
        answer = act() if act is not None else None
        if answer is None and facts.get("note"):
            tracker.comment(ref, facts["note"])
        return SimpleNamespace(refused="", answer=answer, unread=False,
                               outcome=lambda _name: "placed")

    monkeypatch.setattr(lifecycle, "transition", door)


def _break_down(tmp_path, monkeypatch, live, fronts, *answers, rounds_left=0):
    """One round: the decomposition answers `fronts`, the writer's next drafts are `answers`.
    Returns `(results, what the decomposition was asked with, the writer's prompts)`."""
    asked: dict = {}
    prompts, queue = [], list(answers)
    mod, requirement = _module(tmp_path, monkeypatch, live, fronts, read_board=live.read)
    mod.project = mod.project.model_copy(update={"language": "en", "channel": "panel"})

    def issues_for(**kw):
        asked.update(kw)
        return SimpleNamespace(ok=True, issues=[f.model_copy() for f in fronts])

    monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(issues_for=issues_for))

    def in_a_room(project, harness, phase):
        def ask(prompt):
            prompts.append(prompt)
            answer = queue.pop(0) if queue else None
            return "" if answer is None else json.dumps(answer, ensure_ascii=False)
        return ask

    monkeypatch.setattr(cards, "in_a_room", in_a_room)
    results = mod.file_issues(requirement, actor="<@U1>", tracker=live, board=None,
                              rounds_left=rounds_left)
    from beeverforge.product import unfiled

    unfiled.record(mod.project, 66, results)
    return results, asked, prompts


def _card(live, title):
    return live.get_ticket(live.titled(title))


@pytest.fixture
def stuck(tmp_path, monkeypatch):
    """A board one breakdown left with two cards waiting on the title of a part it could not file:
    it names no criterion, and every rewrite of it named none either (a title over the limit is
    no longer what stops a part: it is filed cut, with the whole title on it)."""
    live = _Live()
    _break_down(tmp_path, monkeypatch, live,
                [_front(STORE, acceptance_criteria=[]), _front(SHOW, 1), _front(EXPORT, 2)],
                *[{"title": STORE}] * 3)
    assert sorted(t.title for t in live.cards.values()) == [EXPORT, SHOW]
    assert _card(live, SHOW).waits_unread == [STORE], "the title is not read as a wait"
    return live


# ── 1. a draft is not refused for a word, nor for a card it needs ────────────────────────────────

@pytest.mark.parametrize("said, kept", [
    ("review", "reading"), ("document review", "reading"), ("contract test", "test"),
    ("unit tests", "test"), ("new contract test: tests/api/test_runs.py",
                             "new test: tests/api/test_runs.py"),
    ("integration test: tests/test_runs.py", "test: tests/test_runs.py"),
    ("teste de contrato", "test"), ("novo teste de integração: tests/test_runs.py",
                                    "new test: tests/test_runs.py"),
    ("new test: tests/test_runs.py", "new test: tests/test_runs.py"),
    ("read: docs/runs.md", "read: docs/runs.md"), ("gate:suite", "gate:suite")])
def test_a_proof_under_another_name_is_the_proof_it_names(tmp_path, monkeypatch, said, kept):
    live = _Live()
    results, _, prompts = _break_down(tmp_path, monkeypatch, live,
                                      [_front(SHORT, proves_with=[said])])

    assert [r.ok for r in results] == [True], results[0].found
    assert prompts == [], "the writer was asked again for a word"
    assert _card(live, SHORT).acceptance_criteria[0].verified_by == kept


@pytest.mark.parametrize("said", ["product owner review", "review the output", "acceptance test",
                                  "automated", "pytest -q; review the output"])
def test_words_that_name_no_proof_are_still_no_proof(said):
    from beeverforge.contracts.criteria import as_a_card_says_it, parse

    assert parse(said) is None and as_a_card_says_it(said) == said


def test_a_card_a_criterion_needs_is_a_card_it_waits_for(tmp_path, monkeypatch):
    live = _Live(BoardCard(number="12", title="The list", column="Backlog"),
                 BoardCard(number="13", title="Another", column="Backlog"))
    results, _, prompts = _break_down(tmp_path, monkeypatch, live, [
        _front(SHORT, needs=[["card:#12"]], depends_on=["#13"])])

    assert [r.ok for r in results] == [True], results[0].found
    assert prompts == [] and _card(live, SHORT).depends_on == ["#13", "#12"]


def test_a_card_the_board_does_not_hold_is_not_waited_for_because_a_criterion_names_it(
        tmp_path, monkeypatch):
    live = _Live(BoardCard(number="13", title="Another", column="Backlog"))
    results, _, prompts = _break_down(tmp_path, monkeypatch, live, [
        _front(SHORT, needs=[["card:#12"]], depends_on=["#13"])])

    assert [r.ok for r in results] == [False] and "#12" in prompts[0] and "#12" in results[0].found


# ── 2. the next breakdown files what is missing, and the cards behind it get its number ──────────

def test_the_next_breakdown_is_told_the_part_its_refusal_and_who_waits_on_it(
        stuck, tmp_path, monkeypatch):
    _results, asked, _ = _break_down(tmp_path, monkeypatch, stuck, [_front(SHORT)])

    [(title, why, waiting)] = asked["missing"]
    assert title == STORE and "nothing says when the work is done" in why
    assert str(len(STORE)) not in why and "limit" not in why, "the length is never the reason"
    assert sorted(waiting) == sorted(f"#{stuck.titled(t)}" for t in (SHOW, EXPORT))


def test_the_part_filed_under_another_title_gives_its_number_to_every_card_that_waits(
        stuck, tmp_path, monkeypatch):
    results, _, _ = _break_down(tmp_path, monkeypatch, stuck, [_front(SHORT, completes=STORE)])

    ref = results[0].ref
    for title in (SHOW, EXPORT):
        card = _card(stuck, title)
        assert ref in card.depends_on and card.waits_unread == [], title
        assert card.waits_decided.by == TECH_LEAD and card.waits_decided.because == STORE
        assert "Waiting on" not in card.raw and "## Source" in card.raw
        [note] = stuck.comments_on[stuck.titled(title)]
        assert ref in note and "starts by itself once it is delivered" in note
    shown = _card(stuck, EXPORT)
    assert f"#{stuck.titled(SHOW)}" in shown.depends_on, "the wait it had on a card was lost"


def test_a_title_its_own_rewrites_shortened_needs_nobody_to_say_it_is_the_part(
        stuck, tmp_path, monkeypatch):
    results, _, _ = _break_down(tmp_path, monkeypatch, stuck, [_front(STORE)], {"title": SHORT})

    assert results[0].ok and _card(stuck, SHOW).depends_on == [results[0].ref]


def test_a_card_of_the_requirement_that_is_the_part_already_is_the_one_they_wait_for(
        stuck, tmp_path, monkeypatch):
    body = _card(stuck, SHOW).raw.split("\n\n## Waiting on")[0]
    stuck.cards["234"] = BoardCard(number="234", title=SHORT, body=body, column="Backlog")
    results, _, _ = _break_down(tmp_path, monkeypatch, stuck, [
        _front("Records", already_on_board="234", completes=STORE)])

    assert results[0].existed and len(stuck.cards) == 3, "a second card was filed for the part"
    assert _card(stuck, SHOW).depends_on == ["#234"]


def test_running_the_same_breakdown_again_files_nothing_and_writes_nothing(
        stuck, tmp_path, monkeypatch):
    _break_down(tmp_path, monkeypatch, stuck, [_front(SHORT, completes=STORE)])
    cards_then, writes_then = dict(stuck.cards), list(stuck.writes)
    _, asked, _ = _break_down(tmp_path, monkeypatch, stuck, [
        _front(SHORT, already_on_board=stuck.titled(SHORT), completes=STORE)])

    assert "missing" not in asked, "a part with a card was asked for again"
    assert stuck.cards == cards_then and stuck.writes == writes_then


def test_a_wait_a_person_decided_is_never_written_over(stuck, tmp_path, monkeypatch):
    from beeverforge.product.authoring import with_depends_on

    number = stuck.titled(SHOW)
    theirs = with_depends_on(stuck.cards[number].body, [], by="ana", at="2026-12-13T10:00:00Z")
    stuck.cards[number] = stuck.cards[number].model_copy(update={"body": theirs})
    _break_down(tmp_path, monkeypatch, stuck, [_front(SHORT, completes=STORE)])

    assert stuck.cards[number].body == theirs and number not in stuck.writes
    assert _card(stuck, EXPORT).waits_unread == []


@pytest.mark.parametrize("by, waits", [("ana", []), ("tech-lead", [STORE]),
                                       ("product-owner", [STORE])])
def test_a_title_beside_a_persons_decision_is_no_wait_and_beside_the_platforms_is_one(by, waits):
    """A card written before the decision took the section out with it still carries both."""
    from beeverforge.contracts.waiting import section

    body = (f'---\ndepends_on: ["#7"]\ndepends_on_decided_by: {by}\n---\n\n## Objective\n\nx'
            + section(STORE))
    assert parse_ticket_body(id="#1", title="t", body=body, repo="a/b").waits_unread == waits


@pytest.mark.parametrize(("by", "holds"), [("ana", False), ("tech-lead", True)])
def test_the_role_is_not_shown_a_wait_a_persons_decision_replaced(by, holds):
    """"Even after your yes, these cards will keep being left out of the queue": the role read the
    old text in the card's file, beside the decision that replaces it, and asked for it to be
    deleted on the board card by card."""
    from beeverforge.contracts.waiting import section
    from beeverforge.product import model

    body = (f'---\ndepends_on: ["#130"]\ndepends_on_decided_by: {by}\n---\n\n'
            "## Objective\n\nGenerate them."
            + section("The instance model and its lifecycle"))
    text = model._render_card("acme", {"ref": "111", "title": "Generate", "body": body}, [], [],
                              model.Names())

    waits, says = text.split("## What it says", 1)
    assert "#130" in waits and "Generate them." in says
    assert ("## Waiting on" in says) is holds, says
    assert ("holds nothing, and nobody has to take it out" in waits) is not holds, waits


def test_a_part_somebody_filed_by_hand_under_its_title_is_not_asked_for_again(
        stuck, tmp_path, monkeypatch):
    _add(stuck, "234", STORE)
    _, asked, _ = _break_down(tmp_path, monkeypatch, stuck, [_front("Another part")])

    assert "missing" not in asked
    assert _card(stuck, SHOW).depends_on == ["#234"], "its number was not written all the same"


def test_a_card_decided_while_the_breakdown_ran_is_left_as_it_is(stuck, tmp_path, monkeypatch):
    from beeverforge.product.authoring import with_depends_on

    number, real = stuck.titled(SHOW), stuck.get_ticket
    theirs = with_depends_on(stuck.cards[number].body, [], by="ana", at="2026-12-13T10:00:00Z")
    stuck.get_ticket = lambda ref: (parse_ticket_body(id=ref, title=SHOW, body=theirs, repo="a/b")
                                    if str(ref).lstrip("#") == number else real(ref))
    _break_down(tmp_path, monkeypatch, stuck, [_front(SHORT, completes=STORE)])

    assert number not in stuck.writes


def test_a_front_that_completes_a_part_nobody_listed_gives_its_number_to_nobody(
        stuck, tmp_path, monkeypatch, caplog):
    _break_down(tmp_path, monkeypatch, stuck, [_front(SHORT, completes="Another part")])

    assert _card(stuck, SHOW).waits_unread == [STORE] and stuck.writes == []
    assert "BEEVERFORGE_PRODUCT_COMPLETES_UNKNOWN" in caplog.text


def test_a_wait_still_in_words_beside_the_part_stays_and_the_card_stays_undecided():
    from beeverforge.contracts.waiting import section
    from beeverforge.product.authoring import with_wait_settled

    body = ('---\ndepends_on: ["#7"]\ndepends_on_unread: ["card 3, the list"]\n---\n\n'
            "## Objective\n\nx" + section(STORE))
    card = parse_ticket_body(id="#1", title="t", body=body, repo="a/b")
    assert card.waits_unread == ["card 3, the list", STORE]

    part = parse_ticket_body(id="#1", title="t", repo="a/b", body=with_wait_settled(
        body, card, STORE, ["#9"], by=TECH_LEAD))
    words = parse_ticket_body(id="#1", title="t", repo="a/b", body=with_wait_settled(
        body, card, "card 3, the list", ["#9"], by=TECH_LEAD))

    assert part.depends_on == words.depends_on == ["#7", "#9"]
    assert part.waits_unread == ["card 3, the list"] and part.waits_decided is None
    assert words.waits_unread == [STORE] and words.waits_decided is None


# ── 3. what is missing is said, with the exact refusal ───────────────────────────────────────────

def test_the_requirement_shows_the_part_left_out_and_what_the_checks_found(stuck):
    from beeverforge.product import unfiled

    [left] = unfiled.left_out(SimpleNamespace(name="books"))[66]
    assert left["front"] == STORE and "notice N-" in left["why"]
    assert "nothing says when the work is done" in left["found"]
    assert str(len(STORE)) not in left["found"] and "limit" not in left["found"]


def test_the_role_reads_which_part_has_no_card_and_how_it_is_filed(stuck):
    from beeverforge.product.role import Breakdowns, ProductRole

    role = ProductRole(SimpleNamespace(), cards=list(stuck.cards.values()),
                       breakdowns=Breakdowns(running=frozenset()),
                       corpus=SimpleNamespace(promises=lambda: [SimpleNamespace(number=66)]))
    said = role._breakdown_column()[66]
    assert f"INCOMPLETE, no card yet for “{STORE}”" in said and "files only that" in said


@pytest.mark.parametrize("language, words", [("en", "Ask me to break requirement 66 down again"),
                                             ("pt-BR", "quebrar o requisito 66 de novo")])
def test_a_card_asked_for_by_hand_names_the_part_with_no_card_and_the_way_to_file_it(
        stuck, tmp_path, monkeypatch, language, words):
    mod, _ = _module(tmp_path, monkeypatch, stuck, [], read_board=stuck.read)
    mod.project = mod.project.model_copy(update={"language": language})
    monkeypatch.setattr(mod, "_breakdown_running", lambda number: False)
    held = mod._held_for_its_requirement("The records (REQ-0066)", mod.context())

    assert STORE in held.detail and words in held.detail, held.detail
    assert f"#{stuck.titled(SHOW)}" in held.detail


# ── 4. nobody calls it ready ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language, words", [("en", "not on the board yet"),
                                             ("pt-BR", "ainda não está no quadro")])
def test_the_board_says_the_card_is_not_ready_and_what_it_waits_for(stuck, language, words):
    from beeverforge.product.board_view import compose

    number = stuck.titled(SHOW)
    board = compose(SimpleNamespace(name="acme"), tickets=list(stuck.cards.values()),
                    stages={"Backlog": "backlog"}, verdicts={number: None}, todo=[],
                    language=language)
    card = next(c for c in board["columns"]["backlog"] if c["ref"] == number)
    assert card["ready"] is False and STORE in card["reason"] and words in card["reason"]


def test_a_wait_in_other_words_is_not_known_to_be_ready():
    from beeverforge.product.board_view import compose

    body = '---\ndepends_on_unread: ["card 3, the list"]\n---\n\n## Objective\n\nx'
    tickets = [BoardCard(number="7", title="t", body=body, column="Backlog"),
               BoardCard(number="8", title="u", body="## Objective\n\nx", column="Backlog")]
    board = compose(SimpleNamespace(name="acme"), tickets=tickets, stages={"Backlog": "backlog"},
                    verdicts={"7": None, "8": None}, todo=[], language="en")
    words, plain = board["columns"]["backlog"]
    assert words["ready"] is None and "card 3, the list" in words["reason"]
    assert plain["ready"] is True and plain["reason"] == ""


def test_nobody_is_asked_to_delete_the_wait_to_go_on(stuck):
    from beeverforge.product.queue import waiting
    from beeverforge.product.voice import queue_left_waiting

    tickets = list(stuck.cards.values())
    for language, ask in (("en", "only what is missing is filed"),
                          ("pt-BR", "só o que falta é registrado")):
        said = queue_left_waiting(waiting(tickets, tickets), language=language)
        assert STORE in said and ask in said and "Waiting on" not in said


def test_a_card_waiting_on_a_title_does_not_start_before_the_tech_lead_says_which(start):  # noqa: F811
    """Through the start check every door asks: the card of the same requirement filed under another
    title is offered to the Tech Lead, whose answer is the number written on the card; with no
    answer nothing starts."""
    from beeverforge.contracts.waiting import section
    from tests.test_a_wait_names_its_card_or_somebody_says_which import _Listed, _means, _text

    def board():
        return _Listed([
            parse_ticket_body(id="#80", title=SHOW, repo="o/app",
                              body=_text(depends_on=[]) + section(STORE)),
            parse_ticket_body(id="#74", title=SHORT, repo="o/app", body=_text(depends_on=[]))])

    silent = board()
    assert start(silent, _Sizer(_means(None)))[0].verdict == "undecided" and silent.bodies == []

    said = board()
    verdict, _ = start(said, _Sizer(_means(["#74"])))
    assert verdict.verdict == "waits" and said.cards["80"].depends_on == ["#74"]
    assert "Waiting on" not in said.cards["80"].raw and said.cards["80"].waits_unread == []


# ── 5. the cards already on a board ──────────────────────────────────────────────────────────────

@pytest.fixture
def repair(stuck, monkeypatch):
    """`beeverforge waits repair acme …` over the board `stuck` keeps."""
    from typer.testing import CliRunner

    from beeverforge import cli
    from beeverforge.product import board as product_board
    from beeverforge.techlead import conversation

    project = SimpleNamespace(name="acme", language="en",
                              forge=SimpleNamespace(repo="a/b", kind="github"))
    monkeypatch.setattr(cli, "_get_project", lambda name: project)
    monkeypatch.setattr(product_board, "read_board", lambda p, **_k: stuck.read())
    monkeypatch.setattr(conversation, "tracker_for", lambda p: stuck)
    monkeypatch.setattr("beeverforge.adapters.forge.registry.repo_of", lambda p: "a/b")
    return lambda *args: CliRunner().invoke(cli.app, ["waits", "repair", "acme", *args])


def _add(live, number, title, *, state="open", reason=""):
    body = _card(live, SHOW).raw.split("\n\n## Waiting on")[0]
    live.cards[number] = BoardCard(number=number, title=title, body=body, column="Backlog",
                                   state=state, state_reason=reason)


def test_the_repair_lists_what_it_would_write_and_writes_nothing(stuck, repair):
    _add(stuck, "234", STORE)
    found = repair()

    assert found.exit_code == 0 and stuck.writes == [] and stuck.comments_on == {}
    assert f"#{stuck.titled(SHOW)} would wait for #234" in found.output
    assert "nothing was written" in found.output


def test_the_repair_writes_the_title_one_card_carries_and_a_second_run_finds_nothing(stuck, repair):
    _add(stuck, "234", STORE.upper())
    assert repair("--apply").exit_code == 0
    assert _card(stuck, SHOW).depends_on == ["#234"] and len(stuck.writes) == 2

    assert "No open card waits on a title" in repair("--apply").output
    assert len(stuck.writes) == 2


def test_a_part_under_another_title_is_shown_and_never_guessed(stuck, repair):
    _add(stuck, "234", SHORT)
    found = repair("--apply")

    assert stuck.writes == [] and f"#234 {SHORT}" in found.output and "--is" in found.output


def test_a_part_under_another_title_is_the_card_the_operator_names_delivered_or_not(stuck, repair):
    _add(stuck, "129", SHORT, state="closed", reason="completed")
    found = repair("--is", f"#{stuck.titled(SHOW)}=#129", "--apply")

    assert found.exit_code == 0, found.output
    assert _card(stuck, SHOW).depends_on == ["#129"]
    assert "#129" in _card(stuck, EXPORT).depends_on, "the other card waiting on it was left"
    assert "already delivered" in stuck.comments_on[stuck.titled(SHOW)][0]


def test_two_cards_with_the_title_are_nobodys_to_choose(stuck, repair):
    _add(stuck, "234", STORE)
    _add(stuck, "235", STORE)
    found = repair("--apply")

    assert stuck.writes == [] and "more than one card carries this title" in found.output


@pytest.mark.parametrize("said, why", [("#999=#234", "waits on no part"), ("{show}=#999", "not on"),
                                       ("{show}=#236", "closed without"), ("{show}", "two cards")])
def test_what_the_operator_names_is_checked_before_anything_is_written(stuck, repair, said, why):
    _add(stuck, "234", STORE)
    _add(stuck, "236", SHORT, state="closed", reason="not_planned")
    found = repair("--is", said.format(show=f"#{stuck.titled(SHOW)}"), "--apply")

    assert found.exit_code != 0 and why in found.output and stuck.writes == []


def test_a_board_that_cannot_be_read_is_not_a_board_where_nobody_waits(stuck, repair, monkeypatch):
    from beeverforge.product import board as product_board

    monkeypatch.setattr(product_board, "read_board", lambda p, **_k: ([], "the forge is down"))
    found = repair()
    assert found.exit_code == 1 and "could not be read" in found.output


def test_a_card_whose_write_fails_is_said_and_the_others_are_written(stuck, repair):
    _add(stuck, "234", STORE)
    bad, real = stuck.titled(SHOW), stuck.update_body

    def update_body(ref, body):
        if str(ref).lstrip("#") == bad:
            raise RuntimeError("503")
        real(ref, body)

    stuck.update_body = update_body
    found = repair("--apply")

    assert found.exit_code == 1 and f"#{bad} was not written" in found.output
    assert f"#{stuck.titled(EXPORT)} now waits for #234" in found.output
    assert bad not in stuck.comments_on, "a write that did not happen was said on the card"
