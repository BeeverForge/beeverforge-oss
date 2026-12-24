"""A card the product role files while its forge refuses everything is put on the board by the
hourly round once the forge answers again, and the reply says that and nothing else (#951)."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

from beeverforge.lifecycle.executor import converge
from beeverforge.product.module import ProductModule
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401


def test_a_card_filed_against_a_board_that_refuses_and_then_answers(session, monkeypatch):
    module = ProductModule(session.project)
    tracker, board = module._tracker(), module._board()

    def refuse(*_a, **_k):
        raise RuntimeError("API rate limit already exceeded")

    with monkeypatch.context() as limited:
        limited.setattr(type(tracker), "get_ticket", refuse)
        limited.setattr(type(board), "set_column", refuse)
        filed = module.file_ticket(title="A monthly report", described="One a month.",
                                   reported_by=ADMIN)
    assert filed.ok and "every hour" in filed.detail
    again = converge(session.project)

    assert [line for line in again if "filed place:" in line and "placed in" in line], again
