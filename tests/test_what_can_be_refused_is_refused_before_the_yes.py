"""What the platform would refuse is said BEFORE the person is asked to confirm, for every act.

WHAT HAPPENED. A person asked for the design record of a decision an accepted requirement had
already settled. The role drafted the card, the person read it whole and said yes, and only then
heard that it was not opened: "it belongs to requirement 1, and its work is in the cards #27, #28,
#26". Two things were wrong: none of those cards writes the record, and the question had been asked
of an answer the platform already had.

THE RULES.
  1. A card that delivers the record of a decision is not the requirement's implementation work, and
     its breakdown does not hold it. One that also changes code, or only mentions a record, still is.
  2. Whatever a write would refuse is refused before the question, by the same check the write runs:
     the card that is an accepted requirement's work, the one closed already or not on the board, a
     circle of waits, criteria that are there already, a card the factory took up.
  3. The check still runs at the write, where the board may have moved, and a board that cannot be
     read refuses nothing before the yes.
  4. An act with no such check is named here with why.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import cards, confirm, staging
from beeverforge.product.board import forget_board
from beeverforge.product.module import ProductModule
from beeverforge.product.role import read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    _board,
    _tracker,
    deployment,
)
from tests.the_chat_turn import chat_turn

ROOM = "the-room"
KEY = staging.key_for(ROOM, ADMIN)
RECORD = {"title": "Design record: a connection is one line",
          "objective": "Write the design record `design-records/0006-a-connection.md` of the "
                       "decision REQ-0001 settled.",
          "description": "The decision of REQ-0001 about what a connection is, the alternative not "
                         "chosen and why it was not.",
          "done_when": ["The record states the decision and why."], "out_of_scope": [],
          "related": [], "source_quote": "", "questions": []}
WORK = {**RECORD, "title": "Show a connection as one line",
        "objective": "Build the page REQ-0001 promises.",
        "description": "The page of REQ-0001 lists each connection on one line.",
        "done_when": ["The page lists them."]}


@pytest.fixture(autouse=True)
def _nothing_staged():
    staging.forget(KEY)
    yield
    staging.forget(KEY)


class _Corpus:
    """A corpus of one accepted requirement, as the module asks it."""

    requirements: list = []

    def by_number(self, number):
        return SimpleNamespace(number=1, is_promise=True, is_live=True, title="Connections",
                               slug="connections", path="requirements/0001-x.md",
                               body="") if int(number) == 1 else None


class _Role(ProductModule):
    """The real module over the deployment's board; the role's words and the card it drafts are the
    test's. The drafting runs the real loop (`cards.compose`), with no judge."""

    def __init__(self, project, says: str, draft: dict | None = None):
        super().__init__(project, token="t")
        self.says, self.drafted = says, draft

    def context(self):
        return SimpleNamespace(available=True, reason="", corpus=_Corpus(), docs_path="",
                               link=SimpleNamespace(docs_repo="acme/docs"), docs_commit="")

    def answer(self, question, *, context="", conversation="", **_):
        return read_answer(self.says)

    def compose_card(self, *, request, kind="ticket", language=None, **_):
        return cards.compose(draft=lambda _prompt: self.drafted, judge=None,
                             rubric=cards.load_rubric(),
                             template=cards.load_template(kind=kind, language="en"),
                             conversation=request, request=request, kind=kind, language="en")


def _asked(project, text: str, says: str, *, draft=None) -> str:
    return str(chat_turn(project, text=text, user=ADMIN, thread=ROOM,
                         module=_Role(project, says, draft)))


def _staged(project):
    return staging.pending_for(KEY, project=project)


def _card(project, title: str, *, body: str = "x", column: str = "") -> str:
    ref = _tracker(project).create_ticket(title=title, body=body).lstrip("#")
    if column:
        assert _board(project).set_column(issue=ref, issue_url="", name=column)
    forget_board()
    return ref


# ── 1. the record of a decision is not the requirement's work ──────────────────────────────────

def test_the_record_of_a_requirements_decision_is_proposed_and_opened(deployment):
    said = _asked(deployment, "write down the decision of REQ-0001 as a design record",
                  f"Ok.\n[[TICKET: {RECORD['title']}]]", draft=RECORD)
    entry = _staged(deployment)
    assert entry is not None and entry["kind"] == "ticket", said

    reply = confirm.confirm(deployment, key=KEY, entry=entry, user=ADMIN, lang="en",
                            module=_Role(deployment, ""))

    [card] = _tracker(deployment).list_tickets()
    assert card.title == RECORD["title"] and reply.startswith("Opened:"), reply


def test_the_requirements_own_work_is_refused_before_the_question(deployment, caplog):
    _card(deployment, "The front that is filed",
          body="## Source\n\nExecutes **REQ-0001** in `acme/docs` — `requirements/0001-x.md`.\n")

    with caplog.at_level("INFO"):
        said = _asked(deployment, "open a card to build REQ-0001's page",
                      f"Vou abrir.\n[[TICKET: {WORK['title']}]]", draft=WORK)

    assert _staged(deployment) is None, "the person was asked to confirm what is refused"
    assert "requirement 1" in said.lower() or "REQ-0001" in said, said
    assert "BEEVERFORGE_PRODUCT_REFUSED_BEFORE" in caplog.text
    assert len(_tracker(deployment).list_tickets()) == 1


@pytest.mark.parametrize("title, objective, criteria, records", [
    ("ADR: prices are kept a week", "", ["The record says why."], True),
    ("Design record ADR-0006: a connection is one line", "", ["It says why."], True),
    ("Registo de design: uma ligação é uma linha", "", ["Diz porquê."], True),
    ("Keep the decision", "Write the design record of it.", ["It says why."], True),
    ("Implement the cache", "Implement what ADR-0012 describes.", ["It answers in a second."],
     False),
    ("Show the design records in the page", "", ["They are listed."], False),
    ("ADR: prices are kept a week", "Write the ADR and change `src/prices.py`.", ["x"], False),
])
def test_what_records_a_decision_and_what_only_mentions_one(title, objective, criteria, records):
    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
    from beeverforge.product.delivery import records_a_decision

    card = Ticket(id="1", title=title, objective=objective, repo="",
                  acceptance_criteria=[AcceptanceCriterion(text=c) for c in criteria])

    assert records_a_decision(card) is records


# ── 2. every act whose write may be refused ────────────────────────────────────────────────────

def _closed(project) -> str:
    ref = _card(project, "Done with")
    _tracker(project).close_ticket(ref, "done")
    forget_board()
    return ref


WITH_CRITERIA = "## Acceptance criteria\n\n- [ ] It is listed\n"

REFUSED = {
    "a close of a card closed already": (
        lambda p: f"[[FECHAR: #{_closed(p)}]]", "already"),
    "a close of a card that is not there": (lambda p: "[[FECHAR: #77]]", "#77"),
    "a close in favour of one that is closed": (
        lambda p: f"[[FECHAR: #{_card(p, 'Twin')}; em favor de #{_closed(p)}]]", "closed"),
    "a wait of a card that is not there": (lambda p: "[[ESPERA: #77; nenhum]]", "#77"),
    "a wait for itself": (
        lambda p: (lambda r: f"[[ESPERA: #{r}; #{r}]]")(_card(p, "Alone")), "itself"),
    "a wait of a card being built": (
        lambda p: f"[[ESPERA: #{_card(p, 'Built', column='In progress')}; nenhum]]", "In progress"),
    "criteria of a card that has them": (
        lambda p: f"[[REFINAR: #{_card(p, 'Clear', body=WITH_CRITERIA)}]]", "already"),
    "criteria of a card that is not there": (lambda p: "[[REFINAR: #77]]", "#77"),
    "an alignment of a card that is not there": (
        lambda p: "[[ALINHAR: #77; REQ-0001]]", "#77"),
    "an instruction to a card that is closed": (
        lambda p: f"[[INSTRUIR: #{_closed(p)}; use the shared file]]", "cannot be edited"),
    "the queue for a card being built": (
        lambda p: f"[[FILA: {_card(p, 'Built', column='In progress')}; primeiro]]", "In progress"),
    "a place beside a card that is not queued": (
        lambda p: f"[[FILA: {_card(p, 'New')}; antes de {_card(p, 'Other')}]]",
        "not in the queue"),
    "an order of a card being built": (
        lambda p: f"[[ORDEM: {_card(p, 'Built', column='In progress')}]]", "In progress"),
}


@pytest.mark.parametrize("marker, says", REFUSED.values(), ids=REFUSED)
def test_what_the_write_would_refuse_is_said_and_nothing_is_staged(deployment, marker, says):
    before = len(_tracker(deployment).list_tickets())
    words = marker(deployment)
    filed = len(_tracker(deployment).list_tickets())

    said = _asked(deployment, "do it", f"Right away.\n{words}")

    assert _staged(deployment) is None, f"staged: {_staged(deployment)}"
    assert says in said, said
    assert len(_tracker(deployment).list_tickets()) == filed >= before


ALLOWED = {
    "a close": lambda p: f"[[FECHAR: #{_card(p, 'Old')}]]",
    "a wait": lambda p: f"[[ESPERA: #{_card(p, 'First')}; nenhum]]",
    "criteria": lambda p: f"[[REFINAR: #{_card(p, 'Vague')}]]",
    "an alignment": lambda p: f"[[ALINHAR: #{_card(p, 'Late')}; REQ-0001]]",
    "an instruction": lambda p: f"[[INSTRUIR: #{_card(p, 'Told')}; use the shared file]]",
    "the queue": lambda p: f"[[FILA: {_card(p, 'New')}; primeiro]]",
}


@pytest.mark.parametrize("marker", ALLOWED.values(), ids=ALLOWED)
def test_what_the_write_would_take_is_asked_as_before(deployment, marker):
    _asked(deployment, "do it", f"Right away.\n{marker(deployment)}")

    assert _staged(deployment) is not None


def test_a_batch_leaves_out_the_card_its_write_would_refuse(deployment):
    good, closed = _card(deployment, "Old one"), _closed(deployment)
    other = _card(deployment, "Old two")

    said = _asked(deployment, "close them", "Right away.\n" + "\n".join(
        f"[[FECHAR: #{ref}]]" for ref in (good, closed, other)))

    entry = _staged(deployment)
    assert entry["kind"] == "batch" and [i["number"] for i in entry["items"]] == [good, other]
    assert f"#{closed}" in said and "already" in said, said


# ── 3. the write asks again, and an unread board refuses nothing early ─────────────────────────

def test_a_card_closed_between_the_question_and_the_yes_is_still_refused_at_the_write(deployment):
    ref = _card(deployment, "Old")
    _asked(deployment, "close it", f"Right away.\n[[FECHAR: #{ref}]]")
    entry = _staged(deployment)
    _tracker(deployment).close_ticket(ref, "somebody else did")
    forget_board()

    said = confirm.confirm(deployment, key=KEY, entry=entry, user=ADMIN, lang="en",
                           module=_Role(deployment, ""))

    assert isinstance(said, confirm.Refused) and said.refusal == "already_closed", said


def test_a_board_that_cannot_be_read_refuses_nothing_before_the_yes(deployment, monkeypatch):
    ref = _card(deployment, "Old")
    monkeypatch.setattr(_Role, "_read_board", lambda self, **_k: ([], "429"))

    _asked(deployment, "close it", f"Right away.\n[[FECHAR: #{ref}]]")

    assert _staged(deployment) is not None


# ── 4. every act is accounted for ──────────────────────────────────────────────────────────────

#: THE ACTS `refused_before` DOES NOT ASK, and what does — or why nothing can refuse them.
ASKED_ELSEWHERE = {
    "accept": "the requirement is read in its branch: agreed already, dropped, not there",
    "drop": "the requirement is read in its branch: off the table already, not there",
    "supersede": "the two requirements are read in its branch (`prepare_supersede`)",
    "decision": "the requirement is read in its branch: dropped, not there",
    "breakdown": "the requirement is read in its branch: not a promise, not there",
    "correct": "`correction_blocked`, in its branch",
    "reorder": "`queueing.plan`, at the order's staging",
    "queue": "`queueing.out_of_the_queue`, at its staging; the start check is the Tech Lead's",
    "batch": "each of its cards, as its single act (`_out_of_a_batch`)",
    "together": "each part as it is on its own: the waits card by card (`_out_of_a_batch`), the "
                "queue at its staging",
    "adjust": "the gate of the card is read before the pass is offered (`_offer_adjust`)",
    "accept_change": "the gate and the head are read before the yes is offered (`_offer_accept`)",
    "file": "the files are read before it is offered; a file that is not there is said",
    "fact": "a note is never refused",
    "manual_verify": "the platform asks it, of the person whose answer it is",
    "tl_answer": "the Tech Lead asked it, of the person whose answer it is",
    "tests": "the runs are read, and who may run one asked, before it is offered "
             "(`_the_test_evidence`)",
    "session": "each act's own refusal, asked by `confirm._may_say_yes` before it is shown and "
               "again before its first write (`roles/door_acts.refused`)",
}


def test_every_act_a_yes_performs_is_asked_before_or_said_why_not():
    asked = set(ProductModule._ASKED_BEFORE)                       # noqa: SLF001
    acts = set(confirm._EXECUTORS)                                 # noqa: SLF001

    assert asked.isdisjoint(ASKED_ELSEWHERE)
    assert acts == asked | set(ASKED_ELSEWHERE), (
        "an act's write may be refused and nothing asks it before the yes: "
        f"{acts - asked - set(ASKED_ELSEWHERE)}")
    assert all(callable(getattr(ProductModule, check)) for check in
               ProductModule._ASKED_BEFORE.values())               # noqa: SLF001
