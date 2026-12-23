# ruff: noqa: F811,F401
"""person.md, finding D / P5 (delta reading 2, cb14ac577): a wish is compared against the open
cards and only the newest 40 closed ones (`product_memory_tools._cards_compared`), so a delivered
card older than that window was looked up in that same narrow list and said "not on the board
now" — wrongly, since it is ON the board, just not among the ones compared. The lookup must ask
the whole board that was actually read, not the narrower list kept for comparing wishes."""
from __future__ import annotations

from beeverforge.product.board import forget_board
from beeverforge.product.module import ProductModule
from beeverforge.roles.product_memory_tools import already_on_record
from tests.a_product_session import ADMIN, git_bed, session

CARD = "## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] y\n"


def test_an_old_delivered_card_is_not_said_gone_from_the_board(session):
    module = ProductModule(session.project, via="api")
    old = str(module.file_ticket(title="Lockers: reception frees a locker", described="frees it",
                                 reported_by=ADMIN, card=CARD).ref).lstrip("#")
    module._tracker().close_ticket(old, "done", delivered=True)
    # THE CARD IS INDEXED HERE, while it is still among the newest 40 closed
    session.wrote("look")
    session.call(session.desk(turn="s0"), "search", text="lockers reception")
    # 41 MORE DELIVERED CARDS, newer than `old`: the compared window (the newest 40 closed) no
    # longer holds it, though it is still plainly on the board, and still in the index
    for i in range(41):
        ref = str(module.file_ticket(title=f"Other thing {i}", described="x", reported_by=ADMIN,
                                     card=CARD).ref).lstrip("#")
        module._tracker().close_ticket(ref, "done", delivered=True)
    forget_board()
    said = already_on_record(session.desk(turn="w1"), "Lockers: reception frees a locker")
    assert f"#{old}" not in said or "not on the board now" not in said, said
