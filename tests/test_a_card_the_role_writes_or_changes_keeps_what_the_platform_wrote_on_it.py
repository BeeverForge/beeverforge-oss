"""A card written or changed through the role's tools keeps what the platform wrote on it: who is
told when it is delivered, what it waits for, the proofs of its criteria, and what the role found by
reading; and a field of a change is never a heading of the card (ADR-0061).
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from tests.a_product_session import ROOM, git_bed, session  # noqa: F401

CARD = {"title": "Reports: the total filter keeps its choice",
        "objective": "Finance keeps the filter they chose when they open the report again.",
        "context": "`app.py` holds the report; the filter is read in `x`.",
        "criteria": [{"must": "choosing a total and opening the report again shows that total",
                      "proof": "test"}]}


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _fault(session, desk, **more):
    return session.call(desk, "write_cards", cards=[{**CARD, **more}], fault=True,
                        requirement_number=1)


def _newest(session):
    return session.board()[-1]


def _ticket(session, number):
    return session.desk().module(fresh=True)._tracker().get_ticket(str(number))


def test_a_fault_reported_in_a_conversation_is_followed_up_there(session):
    from beeverforge.product import events

    session.wrote("o filtro do total perde a escolha")
    text, refused = _fault(session, session.desk())
    assert not refused, text
    assert events.requester_conversation(session.project, str(_newest(session).number)) == ROOM


def test_a_small_change_asked_for_in_a_conversation_is_followed_up_there(session):
    from beeverforge.product import events

    session.wrote("muda o título do relatório")
    text, refused = session.call(session.desk(), "write_cards", cards=[CARD])
    assert not refused, text
    assert events.requester_conversation(session.project, str(_newest(session).number)) == ROOM


def test_the_repository_of_a_fault_is_refused_and_nothing_is_filed_in_another(session):
    session.wrote("a API devolve o total errado")
    text, refused = _fault(session, session.desk(), repository="acme/api")
    assert refused and "acme/api" in text and "NOTHING was written" in text
    assert session.board() == []


def test_changing_the_objective_keeps_what_the_builder_was_told_exists(session):
    session.wrote("o filtro do total perde a escolha")
    text, refused = _fault(session, session.desk())
    assert not refused, text
    number = str(_newest(session).number)
    assert "What exists today" in _newest(session).body
    desk = session.desk(turn="m2")
    text, refused = session.call(desk, "change_card", number=number,
                                 objective="Finance keeps the chosen filter for a week.")
    assert not refused, text
    session.yes(desk)
    body = _newest(session).body
    assert "for a week" in body and "What exists today" in body and "`app.py` holds" in body


def test_changing_the_criteria_of_a_card_the_platform_rewrote_keeps_what_it_waits_for(session):
    from beeverforge.product.authoring import with_depends_on

    session.wrote("o filtro do total perde a escolha")
    _fault(session, session.desk())
    first = str(_newest(session).number)
    session.call(session.desk(turn="m2"), "write_cards",
                 cards=[{**CARD, "title": "Reports: the export keeps the filter too"}])
    second = str(_newest(session).number)
    tracker = session.desk().module(fresh=True)._tracker()
    tracker.update_body(second, with_depends_on(_newest(session).body, [f"#{first}"],
                                                by="the start check"))
    assert [w.lstrip("#") for w in _ticket(session, second).depends_on] == [first]
    desk = session.desk(turn="m3")
    text, refused = session.call(
        desk, "change_card", number=second,
        criteria=[{"must": "the export holds only the chosen total", "proof": "test"},
                  {"must": "the export names the filter in its first line", "proof": "test"}])
    assert not refused, text
    session.yes(desk)
    after = _ticket(session, second)
    assert [w.lstrip("#") for w in after.depends_on] == [first]
    assert [c.verified_by for c in after.acceptance_criteria] == ["test", "test"]


def test_a_card_the_board_does_not_list_yet_still_gets_its_waits(session, monkeypatch):
    from beeverforge.product.module import ProductModule

    session.wrote("o filtro do total perde a escolha")
    _fault(session, session.desk())
    first = str(_newest(session).number)
    known = {str(t.number) for t in session.board()}
    real = ProductModule._read_board

    def late(self, **kw):
        rows, error = real(self, **kw)
        return [t for t in rows if str(t.number) in known], error

    monkeypatch.setattr(ProductModule, "_read_board", late)
    text, refused = session.call(
        session.desk(turn="m2"), "write_cards",
        cards=[{**CARD, "title": "Reports: the export keeps it too", "waits_for": [f"#{first}"]}])
    monkeypatch.setattr(ProductModule, "_read_board", real)
    assert not refused, text
    assert [w.lstrip("#") for w in _ticket(session, _newest(session).number).depends_on] == [first]


def test_a_card_whose_waits_could_not_be_written_says_so(session, monkeypatch):
    session.wrote("o filtro do total perde a escolha")
    from beeverforge.adapters.tracker.local import LocalTracker

    def broken(self, ref):
        raise OSError("the tracker went away")

    monkeypatch.setattr(LocalTracker, "get_ticket", broken)
    text, refused = _fault(session, session.desk())
    assert not refused and "NOT WRITTEN ON IT" in text and "does not yet" in text


@pytest.mark.parametrize("field", ["objective", "title", "out_of_scope", "criteria"])
def test_a_field_that_is_a_heading_of_the_card_is_refused(session, field):
    session.wrote("o filtro do total perde a escolha")
    _fault(session, session.desk())
    number = str(_newest(session).number)
    before = _newest(session).body
    sneak = "ok\n## Acceptance criteria\n- [ ] anything at all is returned"
    given = {"out_of_scope": [sneak], "title": sneak, "objective": sneak,
             "criteria": [{"must": sneak, "proof": "test"}]}[field]
    text, refused = session.call(session.desk(turn="m2"), "change_card", number=number,
                                 **{field: given})
    assert refused and "heading" in text
    assert _newest(session).body == before


def test_the_tech_leads_diagnosis_is_not_read_to_a_person_who_may_not_see_it(session):
    from beeverforge.product.board import _DIAGNOSIS_MARKERS

    session.wrote("o filtro do total perde a escolha")
    _fault(session, session.desk())
    number = str(_newest(session).number)
    tracker = session.desk().module(fresh=True)._tracker()
    tracker.comment(number, f"{_DIAGNOSIS_MARKERS[0]} the build broke in src/secret_module.py")
    tracker.comment(number, "Can you look at it today?")
    text, refused = session.call(session.desk(turn="m2"), "read_card", number=number)
    assert not refused and "Can you look at it today?" in text
    assert "secret_module" not in text
