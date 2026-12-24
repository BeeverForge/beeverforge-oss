"""WHO WRITES THE CARDS ON A PROJECT WHOSE PRODUCT ROLE IS A SESSION (ADR-0061).

THE PRODUCT ROLE SPEAKS BUSINESS LANGUAGE AND WRITES THE REQUIREMENT. The technical part is the Tech
Lead's: it knows the code, so it writes every card. `cards.author` says which (`product/cards.py`),
and `techlead` is the default, as it is for the classic form. `cards.author: product` is the way
back: the product role proposes a requirement together with its cards and writes the cards of a
fault, exactly as it did before.

This is the one place the question is asked, so the page the role reads, the tools it is given and
the door that starts the work cannot disagree.
"""

from __future__ import annotations

from pathlib import Path

PAGES = Path(__file__).resolve().parent / "instructions"
#: The page the product role reads when it writes cards itself (the way back), and the one the Tech
#: Lead reads when it writes them.
PRODUCT_WRITES = PAGES / "product_writes_cards.md"
TECH_LEAD_WRITES = PAGES / "techlead_cards.md"


def the_tech_lead(project) -> bool:
    """Whether the Tech Lead writes the cards of `project`: its product role is a session and its
    `cards.author` is `techlead`, the default. False for a classic role, whose cards are written by
    the module as they always were."""
    from beeverforge.product.cards import AUTHOR_TECHLEAD, author_of
    from beeverforge.roles import session

    return session.chosen(project) and author_of(project) == AUTHOR_TECHLEAD
