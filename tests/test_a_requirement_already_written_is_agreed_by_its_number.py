"""A person who agrees to a requirement already written agrees to THAT requirement, by its number,
through the module's own `accept`, with no new text (#1276).

SEEN IN REHEARSAL. Told "li o REQ-0021 e está bom, aceito", the session drafted a new full version,
recorded it as a new requirement that superseded the one the person had read, wrote cards, and said
"O REQ-0021 já está aceite: ficou registado como REQ-0061". The person's requirement was superseded
and their list showed a number they had never seen.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from beeverforge.product.role import ProductAnswer, RequirementDraft
from tests.a_product_session import ADMIN, Session, git_bed, session  # noqa: F401

MUST = ["The booking form has a tick 'Coffee' and the number of people"]


def _written(session: Session, *, supersedes: tuple[int, ...] = ()) -> int:
    made = session.desk().module(fresh=True).propose(
        ProductAnswer(ok=True, draft=RequirementDraft(
            title="Book a room: ask for coffee with the booking",
            why="Reception is asked for coffee by phone, at the last minute.", must_be_true=MUST,
            supersedes=list(supersedes))),
        actor=ADMIN, asked_by=ADMIN, date="2026-12-18", source="test", on_own_behalf=True)
    assert made.ok, made.detail
    return int(made.number)


def test_a_new_text_for_a_change_they_asked_for_is_proposed(session):
    number = _written(session)
    message = f"o REQ-{number:04d} está quase: o Day view também tem de mostrar o tick"
    session.wrote(message)
    desk = session.desk()
    text, refused = session.call(desk, "propose_requirement", replaces=number,
                                 title="Book a room: coffee with the booking", why="by phone",
                                 must_be_true=[*MUST, "The Day view shows the tick"])
    assert not refused and "KEPT as" in text, text
