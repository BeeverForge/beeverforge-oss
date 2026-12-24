"""What the role reads beside the board says that the board is now, and that what any conversation
said of a card's place or state was so when it was said.

WHAT HAPPENED (a test product, one evening). The product owner said where a queued card was from a
conversation earlier that day, and gave the queue's order from another one two minutes stale. The
board it was handed for the message said otherwise every time.
"""

from __future__ import annotations

from beeverforge.product import board_claims
from beeverforge.product import model as read_model
from beeverforge.product.role import ProductRole


def test_the_role_reads_beside_the_board_that_the_conversation_is_the_past():
    class _Agent:
        name = "fake"

    role = ProductRole(_Agent(), board={7: "Todo"}, titles={7: "Export"})
    role.mounted = {"facts": "/facts"}

    assert board_claims.PAST_RULE in role._board_section()
    pointer = " ".join(role._board_pointer())
    assert "what is so NOW — what any conversation said of a card was so when it was said" \
        in pointer, pointer
    assert "WHEN it was said" in board_claims.PAST_RULE


def test_the_board_file_says_it_whole():
    model = read_model.ProductModel(key="acme", members=[])

    assert board_claims.PAST_RULE in read_model._render_board(model, read_model.Names(()))
