"""What is in progress in a conversation with a session is listed where the panel lists the classic
role's intakes (`product_cases`), written from what the session holds through the classic path's own
door (#1276): a person's wish proposed is in progress, and once written and agreed it leaves the
list, as a classic proposal does.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from beeverforge import actions
from beeverforge.actions.base import Actor
from beeverforge.product.door import _run
from tests.a_product_session import ADMIN, OUTSIDER, Session, git_bed, session  # noqa: F401

MINE = "person:ana"
WISH = "the booking form should ask whether coffee is wanted, and for how many"


def _in_progress(session: Session, person: str = ADMIN, where: str = MINE) -> list[dict]:
    got = _run(actions.perform("product_cases", by=Actor(id=person, via="product",
                                                          conversation=where),
                               project=session.project.name))
    assert got.ok, got.message
    return list((got.data or {}).get("cases") or [])




def test_nothing_proposed_is_nothing_in_progress(session):
    assert _in_progress(session) == []


