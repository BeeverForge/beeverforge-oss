"""A person who agrees to a requirement already written agrees to THAT requirement, by its number,
through the module's own `accept`, with no new text; and a reply never says a requirement is accepted
when the record says otherwise (#1276).

SEEN IN REHEARSAL. Told "li o REQ-0021 e está bom, aceito", the session drafted a new full version,
recorded it as a new requirement that superseded the one the person had read, wrote cards, and said
"O REQ-0021 já está aceite: ficou registado como REQ-0061". The person's requirement was superseded
and their list showed a number they had never seen.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import known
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


def _status(session: Session, number: int) -> str:
    return session.desk().module(fresh=True).context().corpus.by_number(number).status


def _numbers(session: Session) -> set[int]:
    return {r.number for r in session.desk().module(fresh=True).context().corpus.requirements}






def test_a_new_text_for_a_change_they_asked_for_is_proposed(session):
    number = _written(session)
    message = f"o REQ-{number:04d} está quase: o Day view também tem de mostrar o tick"
    session.wrote(message)
    desk = session.desk()
    text, refused = session.call(desk, "propose_requirement", replaces=number,
                                 title="Book a room: coffee with the booking", why="by phone",
                                 must_be_true=[*MUST, "The Day view shows the tick"])
    assert not refused and "KEPT as" in text, text


def _held(session: Session, text: str, language: str = "pt-BR") -> list:
    module = session.desk().module(fresh=True)
    return known.against_the_record(module, SimpleNamespace(text=text, gesture=""), asked="",
                                    conversation="", language=language)


@pytest.mark.parametrize("language, said", [
    ("pt-BR", "O REQ-{old:04d} já está aceite: ficou registado como REQ-{new:04d}."),
    ("en", "REQ-{old:04d} is now accepted, recorded as REQ-{new:04d}."),
])
def test_a_reply_that_says_a_superseded_requirement_is_accepted_is_held_to_the_record(
        session, language, said):
    old = _written(session)
    assert session.desk().module(fresh=True).accept(old, actor=ADMIN).ok
    new = _written(session, supersedes=(old,))
    assert _status(session, old) == "superseded"
    [found] = _held(session, said.format(old=old, new=new), language)
    assert f"REQ-{new:04d}" in found.line and f"REQ-{old:04d}" in found.line
    assert ("substituído" if language == "pt-BR" else "replaced") in found.line
    assert said.format(old=old, new=new) not in found.out_of(said.format(old=old, new=new))


def test_a_reply_that_says_an_accepted_requirement_is_accepted_or_asks_is_left_as_it_is(session):
    number = _written(session)
    assert _held(session, f"Aceitas o REQ-{number:04d}?") == []
    assert _held(session, f"O REQ-{number:04d} já está aceite?") == []
    assert _held(session, f"O REQ-{number:04d} ainda não está aceite.") == []
    assert _held(session, f"O REQ-{number:04d} já está aceite.") != []
    session.desk().module(fresh=True).accept(number, actor=ADMIN)
    assert _held(session, f"O REQ-{number:04d} já está aceite.") == []
