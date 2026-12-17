"""A card is never left out of a list the roles read for a field it is missing (the call of
2026-12-12).

THE CALL. After a person had decided, card by card, what each card of a reconciliation waits for,
the product owner said: "#78 now waits on #123, but my list still left it out for a missing card
title". The list was the queue it proposes (`ProductModule.propose_queue`). A card a breakdown
filed while the front it builds on was not filed carries a `## Waiting on` section naming that
front BY TITLE (#487), and `product/queue.py::waiting` held every candidate whose named title no
card on the board carried — whatever the card's own decision said. The person's decision named
#123; #123 is on the board under another title, or under none; the title the section names is
"missing" from the board, so #78 stayed out of the queue the person had just unblocked.

WHAT A CARD WAITS FOR IS A DECISION WRITTEN ON THE CARD (#1025), and a person's decision is the
last word on it. The title mark is the breakdown's own note, written with the Tech Lead's decision
beside it; once a person decides, the mark no longer holds the card.

AND THE SAME SHAPE ELSEWHERE: the Tech Lead's queue read (`techlead/sight.py::queue`) skipped a
queued card it could not read and said only how many — the card itself was in no list, by no
reference. A card is now listed by its reference, and what could not be read is said.

THE GUARD walks every read that builds a list of cards for the roles with a card that has no title
and asserts the card is there, by its reference.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product.triage import Ticket

FRONT = "Ledger export per version"


def _waiting_body(*, decided_by: str | None = None, waits=("#123",)) -> str:
    """A breakdown card filed waiting on a front by title (#487), with a decision when one was
    made — the Tech Lead's at filing, which the section is written after, or a person's later,
    which ends it."""
    from beeverforge.contracts.ticket import TECH_LEAD
    from beeverforge.product.authoring import waiting_section, with_depends_on

    body = "## Objective\n\nShow each version's ledger.\n\n## Acceptance criteria\n\n- [ ] ok"
    if decided_by == TECH_LEAD:
        return with_depends_on(body, list(waits), by=decided_by, at="2026-12-12T10:00:00Z",
                               because="consolidated reconciliation") + waiting_section(FRONT)
    body += waiting_section(FRONT)
    if decided_by is not None:
        body = with_depends_on(body, list(waits), by=decided_by, at="2026-12-12T10:00:00Z",
                               because="consolidated reconciliation")
    return body


def _board(card78: Ticket, *, front_title: str = "") -> list[Ticket]:
    return [card78, Ticket(number="123", title=front_title, body="", column="Backlog")]


# ── the call ────────────────────────────────────────────────────────────────────────────────────

def test_THE_CALL_a_card_a_person_decided_waits_for_a_card_is_not_held_by_a_title_mark():
    from beeverforge.product.queue import waiting

    card = Ticket(number="78", title="Ledger per version", column="Backlog",
                  body=_waiting_body(decided_by="UADM"))

    assert waiting([card], _board(card)) == {}, "the person's decision was overruled by a title"


@pytest.mark.parametrize("front_title", ["", "Export the ledger"])
def test_the_title_the_mark_names_missing_from_the_board_does_not_hold_a_decided_card(
        front_title):
    from beeverforge.product.module import _not_waiting
    from beeverforge.product.queue import readiness

    card = Ticket(number="78", title="", column="Backlog", body=_waiting_body(decided_by="UADM"))
    tickets = _board(card, front_title=front_title)

    kept, said = _not_waiting([card], tickets, "en")
    assert [t.number for t in kept] == ["78"] and said == "", (kept, said)
    state = readiness(tickets)
    assert "78" in state.ready and "78" not in state.waiting, state


def test_a_card_filed_waiting_with_the_tech_leads_decision_alone_still_waits_as_before():
    """#487 stands: the breakdown's own decision is written beside its mark, and a front not filed
    still holds the card until a person decides otherwise."""
    from beeverforge.contracts.ticket import TECH_LEAD
    from beeverforge.product.queue import waiting

    card = Ticket(number="78", title="Ledger per version", column="Backlog",
                  body=_waiting_body(decided_by=TECH_LEAD, waits=()))

    assert waiting([card], _board(card)) == {"78": FRONT}


def test_a_front_filed_under_its_title_in_another_case_is_found():
    from beeverforge.product.queue import waiting

    card = Ticket(number="78", title="x", column="Backlog", body=_waiting_body())

    assert waiting([card], _board(card, front_title=FRONT.upper())) == {}


# ── an unreadable card is listed by its reference ──────────────────────────────────────────────

def _queued(monkeypatch, *, unreadable: str):
    from beeverforge.contracts import AcceptanceCriterion
    from beeverforge.contracts import Ticket as Card
    from beeverforge.product import board as product_board
    from beeverforge.techlead import sight

    def ticket(ref):
        if ref == unreadable:
            raise RuntimeError("the tracker timed out")
        return Card(id=f"#{ref}", title="", repo="acme/app", objective="x", state="open",
                    acceptance_criteria=[AcceptanceCriterion(text="ok")])

    monkeypatch.setattr(product_board, "read_board", lambda *a, **k: ([], ""))
    monkeypatch.setattr(sight, "_pickup_column",
                        lambda *a, **k: ([("77", []), ("78", []), ("79", [])], ""))
    return sight.queue(SimpleNamespace(name="acme", tracker=None),
                       tracker=SimpleNamespace(get_ticket=ticket))


def test_a_queued_card_that_could_not_be_read_is_listed_by_its_reference(monkeypatch):
    from beeverforge.techlead import sight

    found = _queued(monkeypatch, unreadable="78")

    assert [str(c.id) for c in found.cards] == ["#77", "#79"]
    assert found.unread == ("78",), found
    queue_md = sight.render_queue(found.cards, {}, why=found.why, places=found.places,
                                  unread=found.unread)
    edges_md = sight.render_edges(found.cards, unread=found.unread)
    for said in (queue_md, edges_md):
        # LISTED, by its reference — not only counted in the note under the list
        assert "- #78: could not be read" in said, said


def test_the_product_owners_queue_lists_the_card_it_could_not_read(monkeypatch):
    from beeverforge.product import model
    from beeverforge.techlead import sight

    found = SimpleNamespace(cards=[], why="1 queued card(s) could not be read", unread=("78",),
                            place=lambda ref: None)
    monkeypatch.setattr(sight, "queue", lambda *a, **k: found)
    built = SimpleNamespace(gaps=[])

    queue = model._queue_of(SimpleNamespace(name="acme"), built)
    lines = "\n".join(model._queue_lines({"queue": queue}))

    assert [c["ref"] for c in queue] == ["78"] and queue[0]["unread"] is True, queue
    assert "#78" in lines and "could not be read" in lines, lines


# ── the guard: every read that lists cards for the roles keeps an untitled card ─────────────────

def _untitled():
    return Ticket(number="78", title="", body="", column="Backlog", state="open")


def _contract_untitled():
    from beeverforge.contracts import Ticket as Card

    return Card(id="#78", title="", repo="acme/app", objective="", state="open")


def _role_board() -> str:
    from beeverforge.product.role import ProductRole

    return "\n".join(ProductRole(None, cards=[_untitled()])._board_section())


def _model_board() -> str:
    from beeverforge.product import model

    card = {"ref": "78", "title": "", "state": "open", "state_reason": "", "column": "Backlog",
            "labels": [], "assignees": [], "updated_at": "", "body": "", "requester": "",
            "requester_forge": ""}
    names = model.Names()
    return "\n".join([model._board_line(card, names),
                      *model._queue_lines({"queue": [{"ref": "78", "title": "", "position": 1,
                                                      "held_by": []}]}),
                      model._render_card("acme", card, [], [], names)])


def _facts_board() -> str:
    from beeverforge.product import facts

    return facts.render_board([_untitled()])


def _tech_leads_queue() -> str:
    from beeverforge.techlead import sight

    return sight.render_queue([_contract_untitled()], {})


def _tech_leads_dependencies() -> str:
    from beeverforge.techlead import sight

    return sight.render_edges([_contract_untitled().model_copy(update={"depends_on": ["#123"]})])


def _queue_prompt() -> str:
    from beeverforge.product.queue import Readiness, proposal_prompt

    return proposal_prompt(readiness=Readiness(todo=["78"], needs_refinement=["78"]),
                           candidates=[_untitled()], limit=5, titles={"78": ""})


def _queue_waiting() -> str:
    from beeverforge.product.module import _not_waiting

    kept, _said = _not_waiting([_untitled()], [_untitled()], "en")
    return " ".join(f"#{t.number}" for t in kept)


def _product_area_board() -> str:
    from beeverforge.product import board_view

    composed = board_view.compose(SimpleNamespace(name="acme"), tickets=[_untitled()],
                                  stages={"Backlog": "backlog"}, verdicts={}, todo=[])
    return " ".join(f"#{c['ref']}" for cards in composed["columns"].values() for c in cards)


READS = {"the role's board section": _role_board, "the read model's board, queue and card file":
         _model_board, "board.md": _facts_board, "the Tech Lead's queue": _tech_leads_queue,
         "the Tech Lead's dependencies": _tech_leads_dependencies,
         "the queue proposal's prompt": _queue_prompt,
         "the queue proposal's candidates": _queue_waiting,
         "the product area's board": _product_area_board}


@pytest.mark.parametrize("read", sorted(READS))
def test_every_read_that_lists_cards_for_the_roles_keeps_a_card_with_no_title(read):
    said = READS[read]()

    assert "#78" in said, f"{read} left out a card with no title:\n{said}"
