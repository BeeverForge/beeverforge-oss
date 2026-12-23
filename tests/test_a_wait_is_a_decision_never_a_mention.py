# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body

BELONGS = "the decision tables are NOT delivered by this card; they belong to #146"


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
