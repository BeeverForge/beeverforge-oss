"""The announcement of a delivery names the document its card delivered, from the board as the
board is really read (`loops.with_its_documents`).

THE TEST OF THE STEP HANDED THE FUNCTION A TICKET SHAPE THE BOARD NEVER RETURNS. `read_board`
answers `product.triage.Ticket` — a `number`, a `title`, the card's raw `body` and no `id`, no
`objective`, no criteria — and the function keyed the cards by `id`, so every lookup missed and no
announcement ever named a document. Here the board is read by the real `read_board`, over the
tracker's own `TicketSummary`; only the tracker's two reads are answered.
"""

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.adapters.tracker.base import TicketSummary
from beeverforge.lifecycle import delivered, loops
from beeverforge.memory.ledger import DELIVERY, Loop
from beeverforge.product import board
from tests.a_product_with_its_context import a_project

BODY = """## Objective
Write the runbook in docs/runbooks/restore.md for the night shift.

## Acceptance criteria
- [ ] The runbook says how to restore the service.
"""


def _a_board_with(monkeypatch, summaries):
    tracker = SimpleNamespace(whole_read_is_cheap=True,
                              list_tickets=lambda **_k: list(summaries))
    monkeypatch.setattr(board, "_tracker", lambda project, credential: tracker)
    monkeypatch.setattr(board, "_columns", lambda project, token: {})


def _a_loop(*refs):
    return Loop(kind=DELIVERY, subject="7", owner="product", context={"issues": ",".join(refs)})


def test_a_card_of_the_board_that_delivered_a_document_is_named_by_its_announcement(
        monkeypatch, tmp_path):
    project = a_project(tmp_path)
    _a_board_with(monkeypatch, [TicketSummary(ref="7", title="Write the restore runbook",
                                              body=BODY, state="closed")])
    monkeypatch.setattr("beeverforge.runtime.endings.history_of",
                        lambda project, ref: SimpleNamespace(rows=[SimpleNamespace(
                            facts={"pr_url": "https://forge.example/acme/shop/pull/52"})]))
    monkeypatch.setattr(loops, "_filed_by", lambda project, ref: [])

    # WHAT CAME IN IS THE CHANGE'S TO SAY since 2026-12-13, and it is read at the file: the paths
    # were the card's, and the link its pull request
    page = "https://forge.example/acme/shop/blob/abc/docs/runbooks/restore.md"
    monkeypatch.setattr(delivered, "what_a_change_delivered", lambda project, ref: delivered.Delivered(
        documents={"docs/runbooks/restore.md": page}, only_documents=True))

    out = loops.with_its_documents(project, _a_loop("7"))

    assert out.context["documents"] == "docs/runbooks/restore.md", (
        "the announcement of a delivery does not name the document its card delivered")
    assert out.context["documents_at"] == page


def test_a_card_that_delivers_code_leaves_the_announcement_as_it_was(monkeypatch, tmp_path):
    project = a_project(tmp_path)
    _a_board_with(monkeypatch, [TicketSummary(ref="8", title="Fix the totals",
                                              body="## Objective\nThe totals add up.\n",
                                              state="closed")])
    monkeypatch.setattr(loops, "_filed_by", lambda project, ref: [])
    loop = _a_loop("8")
    assert loops.with_its_documents(project, loop) is loop
