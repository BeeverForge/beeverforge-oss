"""A wait written on a card names a card, or somebody says which card it means — before the card starts.

THE DEFECT. A breakdown of one requirement filed cards whose fence said, as the Tech Lead's decision,
`depends_on: ["#72", "card 3 — the totals of the month"]`. The second entry names no card:
every reader dropped it, one log line said so, the board showed the card waiting for #72 alone, and
the card could start before the one it needs. The sentence came from the card's SECOND draft, which is
written with the card and the requirement and nothing else: its writer was asked for the cards it waits
for and was shown none of them, nor their numbers, nor a way to name one that was not filed yet.

WHAT THESE TESTS PIN:

  1. an entry that BEGINS with a card and then explains it is that card, for every reader; a position,
     a range, a requirement or a sentence is never read as one;
  2. a card is written again beside the cards of its breakdown (position, title, number once filed) and
     says by position which it needs first; a later one is filed before it, and a circle holds nothing;
  3. an entry that still names no card goes back to the writer once, quoted; what is left is filed
     UNDECIDED, with the waits that are cards and the words kept on the card — never as a decision,
     and never handed to the person who asked for the work;
  4. at its start such a card, old or new, is settled in the judgement that already runs: the judge is
     shown the words and the cards they can mean, what it says is written once, and what it cannot
     say starts nothing; a person's own words are asked of that person, never judged;
  5. the board, the pickup, the Tech Lead and the product owner say that a wait could not be read.
"""
# ruff: noqa: F811 — imported fixtures are used as arguments

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import beeverforge.runtime.temporal.activities as acts
from beeverforge.adapters.tracker.base import TicketSummary
from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.product import cards
from beeverforge.product.role import IssueDraft
from beeverforge.product.triage import Ticket as BoardCard
from beeverforge.runtime import waits
from tests.test_a_cards_dependencies_hold_it_and_its_split_can_be_corrected import (
    _floor,
    _scan,
    _world,
)
from tests.test_a_refused_front_files_its_dependents_as_waiting import _module, _Tracker
from tests.test_a_wait_is_a_decision_never_a_mention import (  # noqa: F401 — `start` is a fixture
    _Board,
    _Sizer,
    _writes,
    start,
)

TOTALS = "card 3 — the totals of the month"
SIGNED = "card 13 — the signed report (the total its header points to)"
ADR = ("REQ-0009 export ADR card (sets the path of the file). Its card number was not available to "
       "me, so fill it in before filing")
RANGE = "REQ-0008 list of clients: cards #49–#67"

#: The three shapes read from a live board, with what can be read of each.
SHAPES = {
    "positions": (["#72", TOTALS, SIGNED], ["#72"], [TOTALS, SIGNED]),
    "a-note-and-a-range": (["#72", ADR, RANGE], ["#72"], [ADR, RANGE]),
    "explained": (["#72", "#73", "#52 — REQ-0008 card that provides the list of "
                                   "clients", "#66 — REQ-0008 card that provides the list"],
                  ["#72", "#73", "#52", "#66"], []),
}


def _text(*, depends_on=None, by="tech-lead", req=9, unread=None, criterion="it is listed",
          extra="") -> str:
    """A card's text as a breakdown files it: its fence, its criteria and the requirement it executes."""
    keys = []
    if depends_on is not None:
        keys.append(f"depends_on: {json.dumps(depends_on, ensure_ascii=False)}")
    if by:
        keys += [f'depends_on_decided_by: "{by}"',
                 'depends_on_decided_at: "2026-12-12T10:00:00+00:00"']
    if unread is not None:
        keys.append(f"depends_on_unread: {json.dumps(unread, ensure_ascii=False)}")
    fence = "---\n" + "\n".join(keys) + "\n---\n\n" if keys else ""
    source = (f"\n## Source\n\nExecutes **REQ-{req:04d}** in `acme/docs` — "
              f"`requirements/{req:04d}-x.md`.\n" if req else "")
    return (f"{fence}## Objective\n\nDo the thing.\n\n## Acceptance criteria\n\n- {criterion}\n"
            f"{extra}{source}")


def _card(id="#80", title="A card", *, state="open", state_reason="", **kw):
    return parse_ticket_body(id=id, title=title, body=_text(**kw), repo="o/app").model_copy(
        update={"state": state, "state_reason": state_reason})


# ── 1. what an entry names ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("entry, named", [
    ("#52 — REQ-0008 card that provides the list", "#52"),
    ("#52: the list", "#52"), ("#52 (the list, 3 columns)", "#52"), ("#52 - the list", "#52"),
    ("#52 – the list", "#52"), ("# 52 — the list", "#52"), ("  #52 —\n the list ", "#52"),
    ("acme/web#4 (the other repository's list)", "acme/web#4"), ("acme/web#4: the list", "acme/web#4"),
])
def test_an_entry_that_begins_with_a_card_and_explains_it_is_that_card(entry, named):
    card = _card(depends_on=["#72", entry])

    assert waits.waits_of(card) == ["#72", named]
    assert waits.unread_of(card) == []


@pytest.mark.parametrize("entry", ["PROJ-31 - the import", "PROJ-31: the import", "proj-31 — it"])
def test_a_key_of_the_cards_own_project_is_a_card_and_any_other_word_with_a_number_is_not(entry):
    assert waits.waits_of(_card(id="PROJ-40", depends_on=[entry]))[0].upper() == "PROJ-31"
    # on a board of numbered cards the same shape is a standard, a release or a record
    for other in (entry, "UTF-8 — the encoding decided", "release-2 (the second cut)"):
        numbered = _card(id="#40", depends_on=[other])
        assert waits.waits_of(numbered) == [] and waits.unread_of(numbered) == [other]


@pytest.mark.parametrize("entry", [
    TOTALS, SIGNED, ADR, RANGE, "3 cards of the breakdown", "3 — the third card", "card #52 — it",
    "#49–#67", "#49-#67", "#49 – 67", "#49 — #67", "#49, #50", "#49 and #50",
    "#49 (and #50)", "#49: with #50", "the card that stores the list", "REQ-0008",
    "REQ-0008 — the clients", "REQ-12", "ADR-0007: the path", "https://x/y#5 — the list",
])
def test_an_entry_that_names_no_one_card_is_never_read_as_one(entry):
    """A position, a range, two cards, a requirement or a sentence: nothing guesses which card."""
    card = _card(depends_on=["#72", entry])

    assert waits.waits_of(card) == ["#72"]
    assert waits.unread_of(card) == [entry]


@pytest.mark.parametrize("shape", SHAPES)
def test_each_shape_read_from_the_board_says_what_it_names_and_what_it_does_not(shape):
    written, named, unread = SHAPES[shape]
    card = _card(depends_on=written)

    assert waits.waits_of(card) == named and waits.unread_of(card) == unread


def test_every_reader_of_the_list_reads_the_card_an_explained_entry_names():
    """The order of the column and the contract read the list itself: the explanation is not theirs to
    strip, so the card hands them the card."""
    from beeverforge.product import contract
    from beeverforge.runtime.pickup_order import start_order, waits_in_column

    card = _card(id="#80", depends_on=["#52 — the list"])
    other = _card(id="#52", depends_on=[])

    assert waits_in_column(["80", "52"], {"80": card, "52": other})["80"] == ["52"]
    assert start_order([("80", []), ("52", [])], [], {"80": card, "52": other}) == ["52", "80"]
    assert contract.resolve("card:#52", card, contract.Reach()).ok is True


def test_a_persons_wait_is_refused_for_a_circle_through_an_explained_entry():
    from beeverforge.product.module import _a_wait_that_cannot_be

    board = [BoardCard(number="52", body=_text(depends_on=["#80 — the first one"])),
             BoardCard(number="80", body=_text(depends_on=[]))]

    assert "already waits for it" in _a_wait_that_cannot_be("80", ["#52"], board)


# ── the card keeps what nobody could read ─────────────────────────────────────────────────────────

def _draft(*depends_on, **kw) -> IssueDraft:
    return IssueDraft(title="The list", objective="Show it", acceptance_criteria=["it is listed"],
                      proves_with=["test"], cites=9, depends_on=list(depends_on), **kw)


def _filed(draft, *builds_on):
    from beeverforge.product.authoring import issue_body

    return issue_body(draft, requirement_path="requirements/0009-x.md", docs_repo="acme/docs",
                      depends_on=builds_on, waits_by="tech-lead",
                      waits_at="2026-12-12T10:00:00+00:00")


def test_a_card_is_never_filed_decided_on_words_that_name_no_card():
    """Whatever wrote the draft: the waits that are cards hold, the words are kept apart, and nobody is
    written as having decided."""
    body = _filed(_draft("#52 — the list", TOTALS), "#72")
    card = parse_ticket_body(id="#80", title="t", body=body, repo="o/app")

    assert card.depends_on == ["#72", "#52"] and card.waits_unread == [TOTALS]
    assert card.waits_decided is None and "decided_by" not in body
    assert waits.waits_of(card) == ["#72", "#52"] and waits.unread_of(card) == [TOTALS]


def test_words_alone_are_kept_and_are_no_decision_to_wait_for_nothing():
    card = parse_ticket_body(id="#80", title="t", body=_filed(_draft(TOTALS)), repo="o/app")

    assert card.waits_decided is None and card.depends_on == []
    assert waits.unread_of(card) == [TOTALS]


@pytest.mark.parametrize("stored", ["local", "github", "azure-markdown", "azure-html", "jira"])
def test_every_tracker_reads_the_words_back(tmp_path, monkeypatch, stored):
    import subprocess as sp

    body, ref = _filed(_draft("#52", TOTALS, SIGNED), "#72"), "#134"
    if stored == "local":
        from beeverforge.adapters.board_db import connect
        from beeverforge.adapters.tracker.local import LocalTracker

        with connect(tmp_path / "board.db", write=True):
            pass
        tracker = LocalTracker("acme", db_path=tmp_path / "board.db")
        card = tracker.get_ticket(tracker.create_ticket(title="The list", body=body))
    elif stored == "github":
        from beeverforge.adapters.tracker.github import GitHubIssuesTracker

        tracker = GitHubIssuesTracker("acme/api", token="t")
        out = json.dumps({"number": 134, "title": "t", "body": body, "labels": [],
                          "author": {"login": "ana"}, "state": "OPEN", "stateReason": None})
        monkeypatch.setattr(tracker, "_gh", lambda argv, **kw: sp.CompletedProcess(argv, 0, out, ""))
        card = tracker.get_ticket(ref)
    elif stored == "jira":
        from beeverforge.adapters.tracker.jira import JiraTracker

        card = parse_ticket_body(id="DAR-7", title="t", repo="DAR",
                                 body=JiraTracker._text(JiraTracker._adf(body)))
    else:
        from beeverforge.adapters.tracker.azure_devops import description_text, for_storage

        kept = for_storage(body)
        if stored == "azure-html":
            kept = "".join(f"<div>{line}</div>" if line else "<div><br></div>"
                           for line in kept.splitlines())
        card = parse_ticket_body(id="134", title="t", repo="Acme", body=description_text(
            kept, "html" if stored == "azure-html" else "markdown"))

    assert card.depends_on == ["#72", "#52"] and card.waits_decided is None
    assert waits.unread_of(card) == [TOTALS, SIGNED]


def test_every_other_write_of_the_fence_keeps_the_words_and_a_decision_ends_them():
    from beeverforge.product.authoring import with_delivers, with_depends_on, with_proves_with

    body = _filed(_draft("#52", TOTALS))
    kept = with_delivers(with_proves_with(body, ["test"]), "code")
    assert waits.unread_of(parse_ticket_body(id="#1", title="t", body=kept, repo="")) == [TOTALS]

    said = with_depends_on(kept, ["#52", "#84"], by="ana", at="2026-12-13T10:00:00+00:00")
    decided = parse_ticket_body(id="#1", title="t", body=said, repo="")
    assert waits.unread_of(decided) == [] and decided.depends_on == ["#52", "#84"]
    assert decided.waits_decided.by == "ana" and "unread" not in said


@pytest.mark.parametrize("front", [
    {"depends_on": ["#3", TOTALS], "depends_on_decided_by": "tech-lead"},
    {"depends_on": ["#3"], "depends_on_unread": [TOTALS]}], ids=["as-a-decision", "kept-apart"])
def test_a_child_of_a_split_keeps_the_words_of_its_parent_and_is_not_decided(front):
    child = parse_ticket_body(id="#11", title="b", repo="o/app", body=acts._child_body(
        {"title": "b", "objective": "o", "criteria": ["c"]}, "#9", 2, 2, front=front, after=["#10"]))

    assert child.depends_on == ["#3", "#10"] and waits.unread_of(child) == [TOTALS]
    assert child.waits_decided is None, "the Tech Lead was written as having decided on those words"


# ── 2. a card is written again beside the cards of its breakdown ─────────────────────────────────

STORE, VALIDATE, SHOW = "Store the report", "Sum the totals", "Show the list"


def _front(title, *builds_on, proven=True, depends_on=()):
    return IssueDraft(title=title, objective="Every report waits for its sign-off.",
                      acceptance_criteria=["The report is listed for its sign-off"],
                      proves_with=["test"] if proven else [], cites=66, builds_on=list(builds_on),
                      depends_on=list(depends_on))


def _break_down(tmp_path, monkeypatch, fronts, *answers, board=()):
    """The real `file_issues` with the real vet over the real floor: the decomposition answers `fronts`
    and the writer's next drafts are `answers`. Returns `(results, tracker, the prompts it was sent)`."""
    tracker, prompts, queue = _Tracker(), [], list(answers)
    mod, requirement = _module(tmp_path, monkeypatch, tracker, fronts,
                               read_board=lambda **k: (list(board), ""))
    mod.project = mod.project.model_copy(update={"language": "en", "channel": "panel"})

    def in_a_room(project, harness, phase):
        def ask(prompt):
            prompts.append(prompt)
            answer = queue.pop(0) if queue else None
            return "" if answer is None else json.dumps(answer, ensure_ascii=False)
        return ask

    monkeypatch.setattr(cards, "in_a_room", in_a_room)
    results = mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None)
    return results, tracker, prompts


def _as_filed(tracker, title):
    return parse_ticket_body(id="#1", title=title, body=tracker.body_of(title), repo="a/b")


def _line(prompt: str, title: str) -> str:
    return next(line for line in prompt.splitlines() if f"“{title}”" in line)


def test_the_writer_of_a_second_draft_is_shown_every_card_of_the_breakdown(tmp_path, monkeypatch):
    _results, _tracker, [prompt] = _break_down(
        tmp_path, monkeypatch, [_front(STORE), _front(VALIDATE, proven=False), _front(SHOW)],
        {"proves_with": ["test"]})

    assert _line(prompt, STORE).startswith("1. ") and "#1000001" in _line(prompt, STORE)
    assert _line(prompt, VALIDATE).startswith("2. ") and "this card" in _line(prompt, VALIDATE)
    assert _line(prompt, SHOW).startswith("3. ") and "not filed yet" in _line(prompt, SHOW)
    assert '"builds_on": [int]' in prompt and "`builds_on`" in prompt


def test_a_second_draft_that_needs_a_later_card_is_filed_after_it_and_waits_for_its_number(
        tmp_path, monkeypatch):
    """"card 3" had no number when the first was written again: it says the position, the third is
    filed before it, and the number is the platform's to write."""
    real, reviewed = cards.vet_issue, []
    monkeypatch.setattr(cards, "vet_issue", lambda fields, **kw: (
        reviewed.append(fields["title"]) or real(fields, **kw)))
    results, tracker, prompts = _break_down(
        tmp_path, monkeypatch, [_front(STORE, proven=False), _front(VALIDATE), _front(SHOW)],
        {"proves_with": ["test"], "builds_on": [3]})

    assert sorted(reviewed) == sorted([STORE, VALIDATE, SHOW]), "a card put off was reviewed twice"
    assert tracker.created == [VALIDATE, SHOW, STORE], "it was filed before the card it builds on"
    stored = _as_filed(tracker, STORE)
    assert stored.depends_on == ["#1000002"] and stored.waits_decided.by == "tech-lead"
    assert [r.ref for r in results] == ["#1000003", "#1000001", "#1000002"], "the list's own order"
    assert len(prompts) == 1, "a card put off was written again a second time"


def test_a_second_draft_that_needs_an_earlier_card_waits_for_its_number(tmp_path, monkeypatch):
    _results, tracker, _ = _break_down(
        tmp_path, monkeypatch, [_front(STORE), _front(SHOW, proven=False)],
        {"proves_with": ["test"], "builds_on": [1]})

    assert tracker.created == [STORE, SHOW]
    assert _as_filed(tracker, SHOW).depends_on == ["#1000001"]


def test_a_second_draft_that_closes_a_circle_files_neither(tmp_path, monkeypatch):
    """As a first draft's circle: no card of it can come first, and its writer, asked again, gave no
    answer."""
    results, tracker, _ = _break_down(
        tmp_path, monkeypatch, [_front(STORE, proven=False), _front(SHOW, 1)],
        {"proves_with": ["test"], "builds_on": [2]})

    assert [r.ok for r in results] == [False, False] and tracker.created == []
    assert all(f"“{title}”" in r.found for r in results for title in (STORE, SHOW))


def test_a_second_draft_on_a_card_that_was_refused_is_filed_waiting_on_it(tmp_path, monkeypatch):
    results, tracker, _ = _break_down(
        tmp_path, monkeypatch, [_front(STORE, proven=False), _front(SHOW, proven=False)],
        None, {"proves_with": ["test"], "builds_on": [1]})

    assert [r.ok for r in results] == [False, True] and results[1].waiting_on == STORE
    assert f"builds on “{STORE}”" in tracker.body_of(SHOW)


@pytest.mark.parametrize("said", [[9], [0], "x"], ids=["outside", "zero", "no-list"])
def test_a_position_that_names_no_card_of_the_list_is_no_card(tmp_path, monkeypatch, said):
    _results, tracker, _ = _break_down(
        tmp_path, monkeypatch, [_front(STORE, proven=False), _front(SHOW)],
        {"proves_with": ["test"], "builds_on": said})

    assert tracker.created == [STORE, SHOW] and _as_filed(tracker, STORE).depends_on == []


@pytest.mark.parametrize("answer", [{}, {"builds_on": None}, {"builds_on": "the first"}],
                         ids=["absent", "null", "a-sentence"])
def test_an_answer_with_no_positions_keeps_the_ones_the_first_draft_gave(
        tmp_path, monkeypatch, answer):
    _results, tracker, _ = _break_down(
        tmp_path, monkeypatch, [_front(STORE), _front(SHOW, 1, proven=False)],
        {"proves_with": ["test"], **answer})

    assert _as_filed(tracker, SHOW).depends_on == ["#1000001"]


def test_a_later_round_shows_the_cards_the_round_before_filed(tmp_path, monkeypatch):
    """The next round of a breakdown drafts what is missing: the cards already filed are in no list of
    its own, and the writer needs their numbers as much."""
    from tests.test_a_refused_front_files_its_dependents_as_waiting import _requirement

    before = BoardCard(number="72", title=STORE, body=_text(req=66).replace(
        "requirements/0066-x.md", f"requirements/{_requirement().path}"))
    _results, _tracker, [prompt] = _break_down(
        tmp_path, monkeypatch, [_front(SHOW, proven=False)], {"proves_with": ["test"]},
        board=[before])

    assert "#72" in _line(prompt, STORE)


def test_the_first_draft_is_told_where_a_card_of_its_own_list_goes():
    from beeverforge.product.role import _ISSUES_SCHEMA, role_prompt

    for text in (_ISSUES_SCHEMA, role_prompt("techlead_cards")):
        said = " ".join(text.split())
        assert "its number alone" in said and "never in `depends_on`" in said, said[-900:]


# ── 3. an entry that names no card goes back to the writer, and is never a decision ──────────────

def test_an_entry_that_names_no_card_goes_back_quoted_and_comes_back_as_a_position(
        tmp_path, monkeypatch):
    results, tracker, prompts = _break_down(
        tmp_path, monkeypatch, [_front(STORE, depends_on=["#72", TOTALS]), _front(VALIDATE)],
        {"depends_on": ["#72"], "builds_on": [2], "title": "Another title"})

    [prompt] = prompts
    assert TOTALS in prompt and "2. " in _line(prompt, VALIDATE)
    assert tracker.created == [VALIDATE, STORE], "the accepted text was written again for a wait"
    stored = _as_filed(tracker, STORE)
    assert stored.depends_on == ["#1000001", "#72"] and stored.waits_decided.by == "tech-lead"
    assert waits.unread_of(stored) == [] and [r.ok for r in results] == [True, True]


@pytest.mark.parametrize("answer", [
    {"depends_on": ["#72", TOTALS]}, {"depends_on": None}, {}, None],
    ids=["said-again", "no-answer", "nothing", "unreadable"])
def test_an_entry_still_there_is_filed_undecided_with_its_words_and_nobody_is_asked(
        tmp_path, monkeypatch, caplog, answer):
    from beeverforge.product import confirm

    results, tracker, prompts = _break_down(
        tmp_path, monkeypatch, [_front(STORE, depends_on=["#72", TOTALS])], answer)

    assert len(prompts) == 1, "a wait is sent back once"
    stored = _as_filed(tracker, STORE)
    assert stored.waits_decided is None and stored.depends_on == ["#72"]
    assert waits.unread_of(stored) == [TOTALS]
    [result] = results
    assert result.ok and not result.retry and not result.question
    told = confirm.breakdown_told(SimpleNamespace(name="acme", language="en"), 66, results,
                                  asked_for=True, module=SimpleNamespace(), language="en")
    assert TOTALS not in told, "the person was handed what only the card's writer can mend"
    assert any(cards.WAIT_UNREAD in r.getMessage() for r in caplog.records)


def _vet(fields, *, judge=None, answers=(), **kw):
    from beeverforge.product.cards import load_rubric
    from tests.test_a_card_is_drafted_and_judged_before_the_yes import SOURCE, _body

    asked, queue = [], list(answers)

    def redraft(prompt):
        asked.append(prompt)
        return queue.pop(0) if queue else None

    kept, why = cards.vet_issue(fields, body_of=_body, source=SOURCE, rubric=load_rubric(),
                                judge=judge, redraft=redraft, project_name="books",
                                language="pt-BR", **kw)
    return kept, why, asked


def _verdicts(*scores):
    from tests.test_a_card_is_drafted_and_judged_before_the_yes import _judge_says

    said = iter([_judge_says(s, **({"findings": ["say which month"]} if s < 3 else {}))
                 for s in scores])
    judged = []
    return lambda prompt: judged.append(prompt) or next(said), judged


def _issue(**kw):
    from tests.test_a_card_is_drafted_and_judged_before_the_yes import ISSUE

    return {**ISSUE, **kw}


def test_a_second_draft_that_writes_a_sentence_is_sent_back_for_the_wait_alone():
    """What happened: the first draft was sent back for something else, and the second wrote the
    sentence. The review's yes to the text stands, and one more question settles the wait."""
    judge, judged = _verdicts(1, 5)
    kept, why, asked = _vet(_issue(depends_on=[]), judge=judge, answers=[
        {"depends_on": ["#72", TOTALS]}, {"depends_on": ["#72", "#73 — the totals"]}])

    assert why == "" and kept["depends_on"] == ["#72", "#73"]
    assert TOTALS not in asked[0] and TOTALS in asked[1]
    assert len(judged) == 2 and len(asked) == 2


def test_what_the_review_found_and_a_wait_nobody_can_read_go_back_in_one_question():
    judge, judged = _verdicts(1, 5)
    kept, why, asked = _vet(_issue(depends_on=[TOTALS]), judge=judge,
                            answers=[{"depends_on": ["#73"]}, {"depends_on": ["#9"]}])

    assert why == "" and kept["depends_on"] == ["#73"]
    [prompt] = asked
    assert "say which month" in prompt and f"“{TOTALS}”, which names no card" in prompt


def test_a_wait_said_again_in_the_rewrite_is_not_asked_a_third_time():
    judge, _ = _verdicts(1, 5)
    kept, why, asked = _vet(_issue(depends_on=[TOTALS]), judge=judge,
                            answers=[{"depends_on": [TOTALS]}, {"depends_on": ["#9"]}])

    assert why == "" and kept["depends_on"] == [TOTALS] and len(asked) == 1


def test_a_wait_nobody_could_read_never_refuses_a_card_nor_reaches_the_refusals_words():
    judge, _ = _verdicts(1, 1)
    kept, why, _ = _vet(_issue(depends_on=[TOTALS]), judge=judge,
                        answers=[{"depends_on": [TOTALS]}])
    assert kept is None and TOTALS not in why and not cards.the_requesters(why)

    kept, why, _ = _vet(_issue(depends_on=[TOTALS]), judge=_verdicts(5)[0])
    assert why == "" and kept["depends_on"] == [TOTALS]


def test_a_title_too_long_keeps_its_rewrites_beside_a_wait_nobody_can_read():
    long = "Baixar o relatório mensal em CSV " * 4
    kept, why, asked = _vet(_issue(title=long, depends_on=[TOTALS]), judge=None, answers=[
        {"title": long}, {"title": long}, {"title": "Baixar o relatório em CSV"}])

    assert why == "" and kept["title"] == "Baixar o relatório em CSV" and len(asked) == 3


def test_an_answer_about_the_waits_that_breaks_the_card_is_not_taken():
    """A criterion relies on #52, and the answer drops it: the card the review passed stands, with its
    words kept, rather than one that contradicts itself."""
    fields = _issue(depends_on=["#52", TOTALS], needs=[["card:#52"]])
    kept, why, _ = _vet(fields, answers=[{"depends_on": []}])

    assert why == "" and kept["depends_on"] == ["#52", TOTALS]


def test_a_card_whose_waits_are_all_cards_costs_no_question():
    kept, why, asked = _vet(_issue(depends_on=["#9", "#52 — the list"]))

    assert why == "" and kept["depends_on"] == ["#9", "#52"] and asked == []


def test_a_key_is_a_card_for_the_writer_only_on_a_board_that_keys_its_cards():
    kept, _, asked = _vet(_issue(depends_on=["PROJ-31 - the import"]), board={"PROJ-12": "open"})
    assert kept["depends_on"] == ["PROJ-31"] and asked == []
    kept, _, asked = _vet(_issue(depends_on=["UTF-8 - the encoding"]), board={"12": "open"})
    assert kept["depends_on"] == ["UTF-8 - the encoding"] and len(asked) == 1


# ── 4. at its start, somebody says which card it means ────────────────────────────────────────────

class _Listed(_Board):
    """The same board, listed as the sweep lists it."""

    whole_read_is_cheap = True
    unreadable = False

    def list_tickets(self, **_k):
        if self.unreadable:
            return None
        return [TicketSummary(ref=n, title=c.title, body=c.raw, state=c.state or "open",
                              state_reason=c.state_reason) for n, c in self.cards.items()]


@pytest.fixture(autouse=True)
def _a_board_with_no_columns(monkeypatch):
    from beeverforge.product import board

    board.forget_board()
    monkeypatch.setattr(board, "_columns", lambda project, token: {})
    yield
    board.forget_board()


def _live(*entries, by="tech-lead", totals="open", **kw):
    """A board with a card whose fence holds `entries`, and its requirement's other cards."""
    first = _card(id="#80", title="Sign the report", depends_on=["#72", *entries], by=by, **kw)
    return _Listed([
        first, _card(id="#72", title="Store the report", state="closed", state_reason="completed",
                     depends_on=[]),
        _card(id="#74", title="Totals of the month", depends_on=[], state=totals,
              state_reason="completed" if totals == "closed" else ""),
        _card(id="#84", title="The signed report", depends_on=[]),
        _card(id="#300", title="Another requirement's card", depends_on=[], req=7)])


def _means(*answers, waits=()):
    """The judge's verdict: for each wait, in order, the cards it means (None: no answer)."""
    from tests.test_a_wait_is_a_decision_never_a_mention import _judged

    verdict = _judged(*waits)
    verdict["waits"] += [{"wait": n, "cards": refs, "because": "its title says so"}
                         for n, refs in enumerate(answers, 1) if refs is not None]
    return verdict


def test_the_judge_is_shown_the_words_and_the_cards_they_can_mean_in_the_call_it_already_gets(start):
    board = _live(TOTALS, SIGNED)
    sizer = _Sizer(_means(["#74"], ["#84"]))

    verdict, moves = start(board, sizer)

    [prompt] = sizer.prompts
    assert TOTALS in prompt and SIGNED in prompt
    assert "#74" in prompt and "Totals of the month" in prompt and "#84" in prompt
    assert "Another requirement's card" not in prompt, "a card it cannot mean was offered"
    assert verdict.verdict == "waits", "it started before the cards it needs"
    now = board.cards["80"]
    assert now.depends_on == ["#72", "#74", "#84"], "the wait that could be read was lost"
    assert now.waits_decided.by == "tech-lead" and TOTALS in now.waits_decided.because
    assert waits.unread_of(now) == [] and [m[1] for m in _writes(moves)] == ["EDITED"]
    [note] = board.on("80")
    assert "#74, #84" in note and "#72" not in note and "Tech Lead" in note


def test_the_pickup_then_holds_it_for_the_card_and_says_nothing_twice(start, monkeypatch, tmp_path):
    board = _live(TOTALS)
    start(board, _Sizer(_means(["#74"])))
    said_at_the_start = board.on("80")
    said, _ = _world(monkeypatch, tmp_path, cards=[("80", [], []), ("74", [], [])])
    said.extend(("80", b) for b in said_at_the_start)
    real = acts._tracker_for(None)
    monkeypatch.setattr(acts, "_tracker_for", lambda p: SimpleNamespace(
        get_ticket=lambda ref: (board.cards["80"] if str(ref).lstrip("#") == "80"
                                else board.cards["72"] if str(ref).lstrip("#") == "72"
                                else real.get_ticket(ref)),
        comment=real.comment, comments=real.comments))
    _floor(monkeypatch, 3)

    assert _scan() == ["74"]
    assert [b for r, b in said if r == "80"] == said_at_the_start


def test_words_that_mean_a_card_already_delivered_are_settled_and_hold_nothing(start):
    board = _live(TOTALS, totals="closed")

    verdict, _ = start(board, _Sizer(_means(["#74"])))

    assert verdict.verdict == "fit", verdict
    assert board.cards["80"].depends_on == ["#72", "#74"]
    [note] = board.on("80")
    assert "#74" in note and "delivered" in note and "starts by itself" not in note


@pytest.mark.parametrize("answer", [
    [[]], [None], [["#300"]], [["#74", "#999"]], [["totals"]]],
    ids=["none-of-them", "no-answer", "a-card-not-shown", "one-not-shown", "a-word"])
def test_what_the_judge_cannot_say_starts_nothing_and_after_a_few_tries_a_person_is_asked(
        start, answer):
    board = _live(TOTALS)
    sizer = _Sizer(_means(*answer))

    found = [start(board, sizer)[0].verdict for _ in range(acts.JUDGE_TRIES)]

    assert found == ["undecided"] * (acts.JUDGE_TRIES - 1) + ["asked"]
    assert board.bodies == [], "half an answer was written as a decision"
    [(ref, [question], trigger)] = start.asked
    assert ref == "#80" and trigger == "waits" and TOTALS in question
    assert "product owner" in question and "#72" in question, "the wait that is known was left out"
    assert len([b for b in board.on("80") if "next poll" in b]) == 1


def test_one_wait_settled_and_one_not_is_no_decision(start):
    board = _live(TOTALS, SIGNED)

    verdict, _ = start(board, _Sizer(_means(["#74"], [])))

    assert verdict.verdict == "undecided" and board.bodies == []


def test_a_card_filed_undecided_is_asked_about_its_words_and_about_the_cards_its_text_names(start):
    board = _live()
    board.cards["80"] = _card(id="#80", title="Sign the report", depends_on=["#72"], by="",
                               unread=[TOTALS], criterion="it lists what #84 stores, after #72")
    board.cards["72"] = _card(id="#72", title="Store the report", depends_on=[])     # still open

    verdict, _ = start(board, _Sizer(_means(["#74"], waits=[("#84", False, "only the same list")])))

    assert verdict.verdict == "waits"
    now = board.cards["80"]
    assert now.depends_on == ["#72", "#74"] and now.waits_decided.by == "tech-lead"
    assert waits.unread_of(now) == []


def _recorded(board, **kw):
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.runtime import endings, ready

    project = Project(name="books", repo_path="/x", tracker=ProviderRef(kind="github", repo="o/app"))
    card = board.cards["80"]
    return project, ready.Verdict(card=card.id, digest=endings.digest(card), ready=True, **kw)


@pytest.mark.parametrize("kind, starts", [("rehearsed", False), ("forced", True)])
def test_a_verdict_taken_before_anybody_could_read_the_wait_starts_nothing(
        start, monkeypatch, kind, starts):
    """It was recorded while the words were dropped. A person who started the card as it is still
    does."""
    from beeverforge.runtime import ready

    board = _live(TOTALS)
    _project, verdict = _recorded(board, kind=kind)
    monkeypatch.setattr(ready, "latest", lambda project, card: verdict)
    monkeypatch.setattr(ready.Verdict, "valid_for", lambda self, *a, **k: True)
    sizer = _Sizer(_means(["#74"]))

    found, _ = start(board, sizer)

    assert found.verdict == ("fit" if starts else "waits")
    assert len(sizer.prompts) == (0 if starts else 1)


def test_a_card_with_words_nobody_read_is_never_born_ready():
    from beeverforge.product import contract

    def found(depends_on):
        card = _card(depends_on=depends_on)
        card.acceptance_criteria[0].needs = []
        card.acceptance_criteria[0].verified_by = "gate:test"
        return contract.validate(card, contract.Reach(gates=("test: pytest -q",)))

    assert found(["#72"]).complete is True
    assert found(["#72", TOTALS]).complete is False


def test_a_persons_own_words_are_asked_of_that_person_and_never_judged(start, monkeypatch):
    from beeverforge.runtime.temporal import asks

    put = []
    monkeypatch.setattr(asks, "ask_in_the_backlog", lambda project, tracker, ticket, questions, **kw: (
        put.append((ticket.id, questions, kw)) or asks.Asked(outcome=asks.ASKED, asked=1, note="n")))
    board = _live("the card about the totals", by="ana")
    before = board.cards["80"].raw
    sizer = _Sizer(_means(["#74"]))

    verdict, _ = start(board, sizer)

    assert verdict.verdict == "asked" and sizer.prompts == [], "a person's decision was judged"
    assert board.cards["80"].raw == before and board.bodies == []
    [(ref, [question], kw)] = put
    assert ref == "#80" and tuple(kw["asked_of"]) == ("ana",)
    assert "ana" in question and "the card about the totals" in question
    assert start.asked == [], "the question went to somebody else first"


def test_a_question_about_a_card_in_the_backlog_can_be_put_to_somebody_by_name(monkeypatch):
    from beeverforge.product import action_sessions
    from beeverforge.runtime.temporal import asks

    opened, said = [], []
    monkeypatch.setattr(action_sessions, "find", lambda *a, **k: None)
    monkeypatch.setattr(action_sessions, "_product", lambda project: "books")
    monkeypatch.setattr(action_sessions, "open_session", lambda project, **kw: opened.append(kw) or "t1")
    ticket = _card(depends_on=[]).model_copy(update={"requester_forge": "bia"})
    tracker = SimpleNamespace(mention=lambda who: f"@{who}", comment=lambda ref, body: said.append(body))

    def put(**kw):
        return asks.ask_in_the_backlog(SimpleNamespace(name="books"), tracker, ticket, ["which one?"],
                                       trigger="waits", lang="en", now=lambda: "2026-12-13", **kw)

    assert put(asked_of=("ana",)).outcome == asks.ASKED and put().outcome == asks.ASKED
    assert [o["requester"] for o in opened] == ["ana", "bia"]
    assert "@ana" in said[0] and "@bia" not in said[0] and "@bia" in said[1]


def test_a_card_whose_every_wait_is_a_card_is_asked_nothing_and_costs_no_read_of_the_board(start):
    board = _live()
    board.unreadable = True            # a read of the board would hold the card
    sizer = _Sizer(_means())

    verdict, moves = start(board, sizer)

    assert verdict.verdict == "fit" and _writes(moves) == [] and board.said == []
    assert "wait 1: " not in sizer.prompts[0]


def test_what_could_not_be_settled_is_in_the_feed_and_not_still_being_sized(start):
    start(_live(TOTALS), _Sizer(_means([])))

    [(_issue_, kind, said, _v)] = [e for e in start.emitted if e[3] == "undecided"]
    assert kind == "warning" and "not started" in said and TOTALS in said


def test_words_that_could_not_be_looked_at_start_nothing(start, monkeypatch, caplog):
    def broken(card, tickets):
        raise RuntimeError("the list is not what it was")
    monkeypatch.setattr(waits, "can_mean", broken)
    sizer = _Sizer(_means(["#74"]))

    verdict, moves = start(_live(TOTALS), sizer)

    assert verdict.verdict == "undecided" and sizer.prompts == [] and moves == []
    assert "BEEVERFORGE_WAITS_UNREAD" in caplog.text


def test_a_card_of_a_second_repository_is_settled_and_asked_about_under_its_own_name(start):
    """The tracker answers `acme/web#4` as `#4`, which is the default repository's card."""
    class _Two(_Listed):
        def get_ticket(self, ref):
            found = super().get_ticket(ref)
            return found.model_copy(update={"id": "#" + str(found.id).split("#")[-1]})

        def update_body(self, ref, body):
            self.bodies.append((str(ref), body))

    def board():
        made = _Two([_card(id="#74", title="Totals", depends_on=[])])
        made.cards = {"4": _card(id="acme/web#4", title="The report", depends_on=[TOTALS]),
                      **made.cards}
        return made

    settled, unsettled = board(), board()
    verdict, _ = start(settled, _Sizer(_means(["#74"])))
    assert verdict.verdict == "waits" and [ref for ref, _ in settled.bodies] == ["acme/web#4"]
    assert "acme/web#4 does not wait for #74" in settled.said[0][1]

    for _ in range(acts.JUDGE_TRIES):
        start(unsettled, _Sizer(_means([])))
    [(ref, [question], _)] = start.asked
    assert ref == "acme/web#4" and "acme/web#4 waits for" in question


def test_words_no_card_of_the_board_can_mean_go_to_a_person_with_no_model_asked(start):
    board = _Listed([_card(id="#80", depends_on=[TOTALS])])
    sizer = _Sizer(_means(["#74"]))

    verdict, _ = start(board, sizer)

    assert verdict.verdict == "asked" and sizer.prompts == [] and len(start.asked) == 1


def test_a_board_that_cannot_be_read_is_not_a_board_with_no_card(start):
    board = _live(TOTALS)
    board.unreadable = True
    sizer = _Sizer(_means(["#74"]))

    verdict, _ = start(board, sizer)
    assert verdict.verdict == "undecided" and sizer.prompts == [] and start.asked == []

    board.unreadable = False
    assert start(board, sizer)[0].verdict == "waits", "it was not tried again"


def test_a_project_that_never_sizes_asks_a_person_at_once(start):
    verdict, _ = start(_live(TOTALS), _Sizer(_means(["#74"])), enabled=False)

    assert verdict.verdict == "asked" and len(start.asked) == 1


@pytest.mark.parametrize("theirs, then", [(["#84"], "waits"), ([], "fit")])
def test_what_a_person_decided_while_the_judge_read_is_followed(start, theirs, then):
    from beeverforge.product.authoring import with_depends_on

    board = _live(TOTALS)

    class _WhileAPersonDecides(_Sizer):
        def ask(self, **kw):
            board.update_body("80", with_depends_on(board.cards["80"].raw, theirs, by="ana"))
            return super().ask(**kw)

    verdict, _ = start(board, _WhileAPersonDecides(_means(["#74"])))

    assert verdict.verdict == then and board.cards["80"].depends_on == theirs
    assert board.cards["80"].waits_decided.by == "ana" and len(board.bodies) == 1


def test_words_somebody_changed_while_the_judge_read_are_not_settled_with_the_old_answer(start):
    board = _live(TOTALS)

    class _WhileTheWordsChange(_Sizer):
        def ask(self, **kw):
            board.update_body("80", _text(depends_on=["#72", SIGNED]))
            return super().ask(**kw)

    verdict, _ = start(board, _WhileTheWordsChange(_means(["#74"])))

    assert verdict.verdict == "waits" and len(board.bodies) == 1
    assert waits.unread_of(board.cards["80"]) == [SIGNED], "the new words were written over"


def test_both_briefs_carry_the_words_the_cards_and_the_instruction():
    from beeverforge.adapters.agent.base import AgentContext, ticket_brief
    from beeverforge.adapters.agent.techlead import _ticket_text
    from beeverforge.product.role import role_prompt

    meant = waits.Unread(entries=(TOTALS,), cards=(waits.Meant("#74", "Totals"),
                                                      waits.Meant("#75", "Old one", open=False)),
                         more=3)
    with_it = AgentContext(ticket=_card(depends_on=[]), waits_unread=list(meant.entries),
                           waits_can_mean=meant.shown(), waits_not_shown=meant.more)
    for brief in (_ticket_text(with_it), ticket_brief(with_it)):
        assert f"wait 1: {TOTALS}" in brief and "#74 (open) Totals" in brief
        assert "#75 (delivered) Old one" in brief and "3 more" in brief
    plain = AgentContext(ticket=_card(depends_on=[]))
    assert "wait 1" not in _ticket_text(plain) and "wait 1" not in ticket_brief(plain)
    said = " ".join(role_prompt("sizer").split())
    assert '"wait"' in said and '"cards"' in said and "never guess" in said.lower()


def test_the_answer_about_words_is_read_typed_and_beside_the_one_about_cards():
    raw = [{"wait": n, "cards": ["#74", 75, ""], "because": "b" * 900} for n in range(1, 12)]
    raw += [{"wait": "2", "cards": ["#1"]}, {"wait": True, "cards": ["#1"]}, {"wait": 3, "cards": "#1"},
            {"card": "#146", "waits": False}]
    read = acts._waits_answered(raw)

    assert read[0] == {"card": "#146", "waits": False, "because": ""}
    assert [r["wait"] for r in read[1:]] == list(range(1, 12)), "an answer of another shape was read"
    assert read[1]["cards"] == ["#74", "75"] and len(read[1]["because"]) <= 300


# ── the cards an entry can mean ──────────────────────────────────────────────────────────────────

def _on_the_board(number, req=9, *, state="open", reason="", depends_on=(), title=""):
    return BoardCard(number=str(number), title=title or f"Card {number}", state=state,
                     state_reason=reason, body=_text(depends_on=list(depends_on), req=req))


def _can_mean(*entries, board, depends_on=("#72",), **kw):
    found = waits.can_mean(_card(id="#80", depends_on=[*depends_on, *entries], **kw), board)
    return [c.ref for c in found.cards], found


def test_the_cards_of_the_same_requirement_are_the_ones_it_can_mean():
    board = [_on_the_board(80), _on_the_board(72), _on_the_board(74),
             _on_the_board(75, state="closed", reason="completed"),
             _on_the_board(76, state="closed", reason="not_planned"), _on_the_board(300, req=7)]

    refs, found = _can_mean(TOTALS, board=board)

    # never itself, one closed without delivery, or another requirement's
    assert refs == ["#72", "#74", "#75"]
    assert [c.open for c in found.cards] == [True, True, False]


def test_words_for_a_card_it_waits_for_already_are_settled_as_that_card(start):
    """The same card can reach the list twice: by the position its writer gave, and again in words. Left
    out of what the judge is shown, a person would be asked for a card that is already written there."""
    board = _live("card 1 — store the report")
    sizer = _Sizer(_means(["#72"]))

    verdict, _ = start(board, sizer)

    assert "#72 (delivered) Store the report" in sizer.prompts[0]
    assert verdict.verdict == "fit" and board.cards["80"].depends_on == ["#72"]
    assert waits.unread_of(board.cards["80"]) == [] and start.asked == []


def test_the_cards_and_the_requirement_the_words_name_are_offered_too():
    board = [_on_the_board(n, req=8) for n in range(48, 70)] + [
        _on_the_board(74), _on_the_board(400, req=7)]

    refs, _ = _can_mean(RANGE, board=board)

    assert refs[:19] == [f"#{n}" for n in range(49, 68)] and "#74" in refs
    assert set(refs[19:]) == {"#74", "#48", "#68", "#69"} and "#400" not in refs


def test_a_card_that_waits_for_this_one_is_never_what_this_one_waits_for():
    board = [_on_the_board(74, depends_on=["#75"]), _on_the_board(75, depends_on=["#80 — it"]),
             _on_the_board(84)]

    assert _can_mean(TOTALS, board=board)[0] == ["#84"]


def test_what_can_be_meant_is_bounded_open_cards_first_and_the_rest_is_counted():
    board = [_on_the_board(n, state="closed", reason="completed") for n in range(1, 60)] + [
        _on_the_board(n) for n in range(200, 210)]

    refs, found = _can_mean(TOTALS, board=board)

    assert len(refs) == waits.CARDS_SHOWN and refs[:10] == [f"#{n}" for n in range(200, 210)]
    assert found.more == 69 - waits.CARDS_SHOWN


# ── 5. a wait nobody could read is said ──────────────────────────────────────────────────────────

def test_the_pickups_comment_says_the_wait_it_could_not_read(monkeypatch, tmp_path):
    said, _ = _world(monkeypatch, tmp_path, cards=[("80", [], []), ("72", [], [])])
    held, real = _card(id="80", depends_on=["#72", TOTALS]), acts._tracker_for(None)
    monkeypatch.setattr(acts, "_tracker_for", lambda p: SimpleNamespace(
        get_ticket=lambda ref: held if str(ref).lstrip("#") == "80" else real.get_ticket(ref),
        comment=real.comment, comments=real.comments))
    _floor(monkeypatch, 3)

    assert _scan() == ["72"] and _scan() == ["72"]
    [note] = [b for r, b in said if r == "80"]
    assert "#72" in note and TOTALS in note and "Tech Lead" in note


@pytest.mark.parametrize("language, words", [("en", "names no card"), ("pt-BR", "não nomeia nenhum"),
                                             ("pt-PT", "não nomeia nenhum")])
@pytest.mark.parametrize("by, who", [("tech-lead", "Tech Lead"), ("ana", "ana")])
def test_the_board_says_in_each_language_that_a_wait_could_not_be_read_and_who_says_which(
        language, words, by, who):
    from beeverforge.product.board_view import compose

    queued = [_card(id="#80", depends_on=["#72", TOTALS], by=by),
              _card(id="#81", depends_on=["#72"], by=by)]
    board = compose(SimpleNamespace(name="acme"), tickets=[
        BoardCard(number=n, column="To Do", body="") for n in ("80", "81")],
        stages={"To Do": "todo"}, verdicts={}, todo=queued, language=language)
    unread, read = board["columns"]["todo"]

    cause = unread["waits_cause"]
    assert unread["waits_for"] == ["#72"] and cause["unread"] == [TOTALS]
    assert TOTALS in cause["said"] and words in cause["said"].lower()
    assert who in cause["said"].split(TOTALS)[1], cause["said"]
    assert read["waits_cause"]["unread"] == [] and words not in read["waits_cause"]["said"].lower()


def test_a_card_filed_undecided_says_its_words_on_the_board_and_names_nobody_as_deciding():
    cause = waits.cause_of(_card(depends_on=["#72"], by="", unread=[TOTALS]), language="en")

    assert cause["by"] == "" and cause["unread"] == [TOTALS]
    assert TOTALS in cause["said"] and "decided it" not in cause["said"]
    assert waits.cause_of(_card(by=""), language="en") is None


def test_the_tech_leads_lists_say_the_wait_that_could_not_be_read():
    from beeverforge.techlead import sight

    both, alone = (_card(id="#80", depends_on=["#72", TOTALS]),
                   _card(id="#81", depends_on=[SIGNED]))
    edges = sight.render_edges([both, alone, _card(id="#82", depends_on=[])])
    for ref, words in (("#80", TOTALS), ("#81", SIGNED)):
        [line] = [x for x in edges.splitlines() if x.startswith(f"- {ref} ")]
        assert words in line and "could not be read" in line, line
    assert "#82" not in edges

    queue = sight.render_queue([both, alone], {})
    assert TOTALS in queue and SIGNED in queue and "could not be read" in queue


def test_the_product_owner_reads_the_words_in_the_cards_file():
    from beeverforge.product.model import _waits_line

    for body in (_text(depends_on=["#72", TOTALS]),
                 _text(depends_on=["#72"], by="", unread=[TOTALS])):
        line = _waits_line({"ref": "80", "title": "t", "body": body})
        assert "#72" in line and TOTALS in line and "could not be read" in line, line
        assert "nobody decided what it waits for" not in line


def test_a_correction_by_a_person_says_the_words_it_replaces():
    """The note on the card keeps what it said before: the words are part of that."""
    from beeverforge.product.module import _waits_as_written

    assert _waits_as_written(_card(depends_on=["#72"], by="", unread=[TOTALS])) == [
        "#72", TOTALS]
    assert _waits_as_written(_card(depends_on=["#72"])) == ["#72"]
