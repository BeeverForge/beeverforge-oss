"""A refused front files its dependents as waiting, and the breakdown reports one short summary
with whole titles (#487).

THE DEFECT. One front of a breakdown was refused, by the floor or by the judge, and every front
that built on it was held: the breakdown reported a chain of sentences ("A was not opened, so I
held B, which builds on it… B was not opened, so I held C…"), and two of its sentences cut every
title at 80 characters mid-word. On one requirement this filed 1 card out of 6.

What these tests pin:

- a front that builds on a refused one is filed in the Backlog, marked as waiting on the refused
  front (down the chain, every waiting front names the front that was refused);
- the report is one summary: "k of n filed. Not filed: '<A>', because <why>. Waiting on it:
  '<B>' and '<C>'.", and the conversation is announced that summary;
- no title in the report is cut: out of time, held by a card filed meanwhile, not filed, waiting;
- a judge refusal that decides an open question asks it, with a proposed answer, in the same
  message.

These run the real `file_issues` and `_file_one`, with a tracker, a review and a decomposition of
the test's own. New names are imported inside the tests: the file runs against the base too.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from beeverforge.product import cards, confirm
from beeverforge.product.role import IssueDraft

STORAGE, HISTORY, EXPORT = ("Store every delivered version", "Show the history of versions",
                            "Export the list of clients")
WHY = "the requirement does not say which code the criterion cites"
#: A REFUSAL THE SUMMARY SAYS WITH ITS CAUSE: the requester's — what the requirement leaves open
#: (`cards.the_requesters`). A refusal only the card's writer can mend is said as the next round's,
#: or the operators', and is proven in `test_a_card_only_its_writer_can_mend_is_never_the_persons_
#: task.py`.
REFUSED_FOR_THE_PERSON = cards.Problem(WHY, "open_question")
#: 120 characters each, over any cut the report used to make
LONG_A = ("Store every delivered version of the monthly report with its totals per category, "
          "its author, and the day it was sent in")
LONG_B = ("Show the history of versions of the monthly report, newest first, with who delivered "
          "each one and what was changed in it")


class _Tracker:
    """Numbers each card it creates, and keeps the body it was created with."""

    def __init__(self):
        self.filed: list[tuple[str, str]] = []

    @property
    def created(self) -> list[str]:
        return [title for title, _ in self.filed]

    def body_of(self, title: str) -> str:
        return next(body for t, body in self.filed if t == title)

    def find_ticket(self, *, title: str):
        return None

    def create_ticket(self, *, title: str, body: str, **_kw) -> str:
        self.filed.append((title, body))
        return f"#{1000000 + len(self.filed)}"

    def ticket_url(self, ref: str) -> str:
        return f"https://forge/a/b/issues/{ref.lstrip('#')}"

    def get_ticket(self, ref: str):
        return SimpleNamespace(title="", state="open", raw="")


def _front(title: str, *builds_on: int) -> IssueDraft:
    return IssueDraft(title=title, objective="o", acceptance_criteria=["an observable criterion"],
                      proves_with=["test"], cites=66, builds_on=list(builds_on), depends_on=[])


def _requirement():
    return SimpleNamespace(number=66, title="Delivered versions", body="b", asked_by="",
                           path="0066.md", is_live=True, is_promise=True, came_from_the_code=False)


def _module(tmp_path, monkeypatch, tracker, fronts, *, read_board=None):
    from beeverforge.product import module as module_
    from tests.test_the_product_owner_opens_a_card_as_described import _module as made

    mod = made(tmp_path, tracker)
    mod.project = mod.project.model_copy(update={"language": "en"})
    requirement = _requirement()
    drafts = SimpleNamespace(ok=True, issues=list(fronts))
    monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(issues_for=lambda **kw: drafts))
    monkeypatch.setattr(mod, "_workspace", lambda: (None, None))
    monkeypatch.setattr(mod, "_read_board", read_board or (lambda **k: ([], "")))
    monkeypatch.setattr(mod, "context", lambda **k: SimpleNamespace(
        available=True, docs_path=str(tmp_path), link=SimpleNamespace(docs_repo="a/docs"),
        corpus=SimpleNamespace(by_number=lambda n: requirement), docs_commit="",
        requirements_dir="requirements"))
    monkeypatch.setattr(mod, "_open_delivery", lambda *a, **k: None)
    monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)
    return mod, requirement


def _breakdown(tmp_path, monkeypatch, fronts, *, refused=(), read_board=None):
    """`file_issues` over `fronts`, the review refusing the titles in `refused` with `WHY`."""
    tracker = _Tracker()
    mod, requirement = _module(tmp_path, monkeypatch, tracker, fronts, read_board=read_board)
    monkeypatch.setattr(mod, "_vetter", lambda req, tr: (
        lambda draft: (None, REFUSED_FOR_THE_PERSON) if draft.title in refused
        else (draft, "")))
    results = mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None)
    return results, tracker, mod


def _told(results) -> str:
    return confirm.breakdown_told(SimpleNamespace(name="acme", language="en"), 66, results,
                                  asked_for=True, module=SimpleNamespace(), language="en")


# ── 1. the fronts on a refused one are filed, waiting on it ──────────────────────────────────────

def test_the_fronts_on_a_refused_one_are_filed_in_the_backlog_waiting_on_it(tmp_path, monkeypatch):
    results, tracker, _ = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT, 2)],
        refused={STORAGE})

    assert tracker.created == [HISTORY, EXPORT], "a front on a refused one was held, not filed"
    assert [r.ok for r in results] == [False, True, True]
    assert [getattr(r, "waiting_on", None) for r in results[1:]] == [STORAGE, STORAGE]
    for title in (HISTORY, EXPORT):
        body = tracker.body_of(title)
        assert "## Waiting on" in body and STORAGE in body, body


# ── 2. one short summary ─────────────────────────────────────────────────────────────────────────

def test_the_breakdown_is_told_as_one_short_summary(tmp_path, monkeypatch):
    results, _, _ = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT, 2)],
        refused={STORAGE})

    assert _told(results) == (
        f"2 of 3 filed. Not filed: '{STORAGE}', because {WHY}. "
        f"Waiting on it: '{HISTORY}' and '{EXPORT}'.")


async def test_the_conversation_is_announced_the_summary(tmp_path, monkeypatch):
    from beeverforge.product import door
    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import ProductBreakdownInput

    results, _, mod = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT, 2)],
        refused={STORAGE})
    told: list[str] = []

    async def _announce(project, *, id, conversation, text, room="", client=None):
        told.append(text)
        return SimpleNamespace(accepted=True)

    monkeypatch.setattr(door, "announce", _announce)
    monkeypatch.setattr(confirm, "_board_word", lambda module, key: "")
    inp = ProductBreakdownInput(project="acme", number=66, actor="bia", asked_for=True,
                                conversation="C1", language="en")

    await activities._tell_the_breakdown(mod.project, inp, results)

    assert told == [f"2 of 3 filed. Not filed: '{STORAGE}', because {WHY}. "
                    f"Waiting on it: '{HISTORY}' and '{EXPORT}'."], told


# ── 3. whole titles ──────────────────────────────────────────────────────────────────────────────

def test_a_front_out_of_time_is_named_whole(tmp_path, monkeypatch):
    assert len(LONG_A) == 120
    monkeypatch.setattr(cards, "BREAKDOWN_BUDGET_SECONDS", -1)

    results, tracker, _ = _breakdown(tmp_path, monkeypatch, [_front(LONG_A)])

    assert tracker.created == [] and [r.ok for r in results] == [False]
    assert LONG_A in results[0].detail, results[0].detail
    assert f"'{LONG_A}'" in _told(results)


def test_a_front_held_by_a_card_filed_meanwhile_is_named_whole(tmp_path, monkeypatch):
    from tests.test_the_breakdown_asks_what_its_requirement_has import _card

    reads = []

    def read_board(**_kw):
        reads.append(1)
        # the board before the breakdown, and then a card of the requirement filed by hand
        return ([] if len(reads) == 1 else [_card("1000077")]), ""

    results, tracker, _ = _breakdown(tmp_path, monkeypatch, [_front(LONG_A)],
                                     read_board=read_board)

    assert tracker.created == [] and [r.ok for r in results] == [False]
    assert LONG_A in results[0].detail and "#1000077" in results[0].detail, results[0].detail
    said = _told(results)
    assert f"Not filed: '{LONG_A}', because" in said and "#1000077" in said, said


def test_the_summary_names_120_character_fronts_whole(tmp_path, monkeypatch):
    assert len(LONG_B) == 120
    results, _, _ = _breakdown(tmp_path, monkeypatch, [_front(LONG_A), _front(LONG_B, 1)],
                               refused={LONG_A})

    said = _told(results)

    assert f"Not filed: '{LONG_A}'" in said, said
    assert f"Waiting on it: '{LONG_B}'." in said, said


# ── 4. an open question is asked, with a proposed answer ─────────────────────────────────────────

QUESTION, PROPOSED = "Should the export include archived clients?", "No, only active clients"


def test_an_open_question_refusal_asks_it_with_a_proposed_answer(tmp_path, monkeypatch):
    from beeverforge.product.module import ProductModule

    rubric = cards.load_rubric("")
    answer = json.dumps({
        "scores": {c.id: rubric.high for c in rubric.criteria},
        "evidence": {c.id: "the card says it" for c in rubric.criteria},
        "critical": ["decides_open_question"],
        "findings": ["the card decides whether archived clients are exported"],
        "told": ["the card decides whether archived clients are exported"],
        "ask": QUESTION, "proposed": PROPOSED})
    monkeypatch.setattr(ProductModule, "_card_judge", lambda self, harness: (lambda p: answer))
    monkeypatch.setattr(cards, "in_a_room", lambda project, harness, phase: (lambda p: ""))
    front = IssueDraft(title="Export the list of clients as CSV", objective=(
        "The list of clients can be downloaded as a CSV file."), acceptance_criteria=[
            "Downloading the list of clients gives a CSV with one line per client"],
        proves_with=["test"], cites=66)
    tracker = _Tracker()
    mod, requirement = _module(tmp_path, monkeypatch, tracker, [front])

    results = mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None)

    assert tracker.created == [] and [r.ok for r in results] == [False]
    assert getattr(results[0], "question", None) == QUESTION
    assert getattr(results[0], "proposed", None) == PROPOSED
    said = _told(results)
    assert QUESTION in said and PROPOSED in said, said


# ── 5. two fronts of one title are told apart ────────────────────────────────────────────────────

def test_a_front_waits_under_the_front_it_builds_on_not_under_its_namesake(tmp_path, monkeypatch):
    """Two fronts of the same title, both refused: the front waiting on the second is said under
    the second only — matched by position, never by title."""
    results, _, _ = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(STORAGE), _front(HISTORY, 2)],
        refused={STORAGE})

    assert _told(results) == (
        f"1 of 3 filed. Not filed: '{STORAGE}', because {WHY}. "
        f"Not filed: '{STORAGE}', because {WHY}. Waiting on it: '{HISTORY}'.")


# ── 6. a card filed waiting is never offered for the queue ───────────────────────────────────────

OTHER = "Send the monthly report by email"


def test_the_queue_proposal_offers_no_waiting_front_and_names_it(tmp_path, monkeypatch):
    """#576's concern, kept (#487): a card filed waiting on a front not filed is left out of the
    queue proposal — so out of what its confirmation queues — and the proposal says on what it
    waits. The role, asked to order the candidates, names every one of them."""
    from beeverforge.product.engine import _staged_numbers
    from beeverforge.product.triage import Ticket
    from beeverforge.product.voice import queue_proposal

    _, tracker, mod = _breakdown(
        tmp_path, monkeypatch,
        [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT, 2), _front(OTHER)],
        refused={STORAGE})
    assert tracker.created == [HISTORY, EXPORT, OTHER]
    tickets = [Ticket(number=str(1000001 + i), title=title, body=body, column="Backlog")
               for i, (title, body) in enumerate(tracker.filed)]
    asked = []

    def ask_json(**kw):
        asked.append(kw["prompt"])
        return {"items": [{"ticket": t.number, "why": "it is ready"} for t in tickets]}

    monkeypatch.setattr(mod, "_read_board", lambda **k: (tickets, ""))
    monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(ask_json=ask_json))

    state, proposal, error = mod.propose_queue()

    assert error == ""
    assert [i.ticket for i in proposal.items] == ["1000003"], proposal.items
    assert _staged_numbers(proposal) == ["1000003"]
    said = queue_proposal(state, proposal, titles={t.number: t.title for t in tickets},
                          language="en", numbers=_staged_numbers(proposal))
    assert "#1000001" in said and "#1000002" in said, said
    assert f"waiting on '{STORAGE}'" in said, said

    # once the front waited on is on the board, the cards waiting on it are offered again
    tickets.append(Ticket(number="1000009", title=STORAGE, body="filed by hand", column="Done",
                          state="closed"))
    _, proposal, _ = mod.propose_queue()
    assert [i.ticket for i in proposal.items] == ["1000001", "1000002", "1000003"], proposal.items
    assert proposal.left_waiting == ""


def test_the_waiting_mark_reads_back_a_title_that_carries_a_closing_quote():
    """A front's title may itself carry ” (a quoted name in the title). The mark reads back the
    whole title, not the part before that quote, so the queue still knows what the card waits on
    (#487)."""
    from beeverforge.product.authoring import waiting_on_in, waiting_section

    title = "Rename the “Draft” column to “In review” on every board"
    body = "## Objective\n\nSomething." + waiting_section(title)
    assert waiting_on_in(body) == title


# ── 7. a front already on the board is neither filed nor waiting (review of PR #867) ─────────────

ON_THE_BOARD = "#1000099"


class _TrackerWithHistory(_Tracker):
    """A tracker that already carries a card titled `HISTORY`."""

    def find_ticket(self, *, title: str):
        return ON_THE_BOARD if title == HISTORY else None


def _with_history_on_the_board(tmp_path, monkeypatch):
    tracker = _TrackerWithHistory()
    mod, requirement = _module(tmp_path, monkeypatch, tracker,
                               [_front(STORAGE), _front(HISTORY, 1)])
    monkeypatch.setattr(mod, "_vetter", lambda req, tr: (
        lambda draft: (None, REFUSED_FOR_THE_PERSON) if draft.title == STORAGE else (draft, "")))
    return mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None), tracker


def test_a_front_already_on_the_board_is_not_recorded_as_waiting(tmp_path, monkeypatch):
    """Its card was never written with `## Waiting on`, so the queue offers it: the breakdown must
    not say it waits on the refused front either."""
    results, tracker = _with_history_on_the_board(tmp_path, monkeypatch)

    assert tracker.created == []
    assert results[1].ok and results[1].existed, results[1]
    assert (results[1].waiting_on, results[1].waiting_at) == ("", 0), results[1]


def test_a_front_already_on_the_board_is_said_as_already_there_not_as_filed(tmp_path,
                                                                             monkeypatch):
    """The head counts what is on the board now, then how many were opened and how many were
    already there — never "0 of 2 filed" over a board that holds one of the two (#993)."""
    results, _ = _with_history_on_the_board(tmp_path, monkeypatch)

    assert _told(results) == (
        f"1 of 2 on the board now: 0 just opened, 1 already there ({ON_THE_BOARD}). "
        f"Not filed: '{STORAGE}', because {WHY}.")


# ── 8. a card filed waiting is not counted as ready work (review of PR #867) ─────────────────────

def test_a_card_filed_waiting_is_not_ready_work(tmp_path, monkeypatch):
    """The floor is not "idle beside ready work" over cards that wait on a front not filed: the
    reply would say so while proposing nothing."""
    from beeverforge.product.queue import readiness
    from beeverforge.product.triage import Ticket

    _, tracker, _ = _breakdown(
        tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT, 2)],
        refused={STORAGE})
    tickets = [Ticket(number=str(1000001 + i), title=title, body=body, column="Backlog")
               for i, (title, body) in enumerate(tracker.filed)]

    state = readiness(tickets)

    assert state.ready == [], state
    assert not state.wasting_capacity


# ── 9. a front filed again under another title releases its cards (review of PR #867) ───────────

RENAMED = "Keep each delivered version"


def test_the_proposal_says_how_to_release_a_card_whose_front_came_back_renamed(tmp_path,
                                                                               monkeypatch):
    """The refused front is often asked again under another title, so no card on the board ever
    carries the title the mark names. The sentence leaving the card out says its remedy — which
    card the part is, or the breakdown again — and never to delete the wait; a card without one is
    offered again."""
    from beeverforge.product.queue import waiting
    from beeverforge.product.triage import Ticket
    from beeverforge.product.voice import queue_left_waiting

    _, tracker, _ = _breakdown(tmp_path, monkeypatch, [_front(STORAGE), _front(HISTORY, 1)],
                               refused={STORAGE})
    card = Ticket(number="1000001", title=HISTORY, body=tracker.body_of(HISTORY),
                  column="Backlog")
    board = [card, Ticket(number="1000002", title=RENAMED, body="b", column="Backlog")]

    left = waiting([card], board)
    said = queue_left_waiting(left, language="en")
    assert said == (f"I left out #1000001, waiting on '{STORAGE}', which is not filed yet. If it "
                    "is on the board under another title, tell me its number and I write on the "
                    "card which one it waits for. If it has no card yet, ask for the "
                    "requirement's breakdown again: only what is missing is filed."), said
    assert "me diga o número dele" in queue_left_waiting(left, language="pt-BR")

    unmarked = card.model_copy(update={"body": card.body.split("\n\n## Waiting on")[0]})
    assert waiting([unmarked], board) == {}
