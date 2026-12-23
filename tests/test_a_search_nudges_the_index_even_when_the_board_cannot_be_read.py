# ruff: noqa: F811
"""person.md, finding C (delta reading 2, cb14ac577): `find do: documents` nudges the index
forward first (P1), reading the board along the way so the nudge carries fresh cards. The board
read used to sit OUTSIDE the nudge's own guard (`retrieval.refresh_if_idle`), eagerly evaluated as
a plain argument: a board that cannot be read raised before the guard ever ran, and the whole
search — P1's list of business facts included — failed with it."""
from __future__ import annotations

from beeverforge.product.module import ProductModule
from beeverforge.roles import product_tools
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    ADMIN,
    ROOM,
    git_bed,
    session,
    world,
)


def test_a_search_still_answers_when_the_board_cannot_be_read(world, monkeypatch):
    monkeypatch.setattr(ProductModule, "_read_board",
                        lambda self, **k: ([], "simulated: the board did not answer"))
    desk = world.session.desk(turn="s1")
    text = product_tools.search(desk, "the export")
    assert "could not be read" not in text.lower()
