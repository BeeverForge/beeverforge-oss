"""A part of a requirement with no card is told with what is known of it, and never as missing.

Asked eight times what the product lacked, the product owner said eight times that somebody still
had to say where reception sees the note of a booking, an hour after the person had decided that
reception does not see it; and five times that a filter was not made, which is in the code (item
Both came from the platform's list: "Missing", and the reason of the day it was written."""

from types import SimpleNamespace

import pytest

from beeverforge.product import blockers
from tests.a_product_session import ADMIN, git_bed  # noqa: F401
from tests.test_what_changes_is_changed import TERMS, session  # noqa: F401

SEEN = "Reception sees the note of a booking."


def _left(project, number, *titles):
    from beeverforge.product import unfiled

    unfiled.record(project, number, [SimpleNamespace(
        ok=False, detail=f"“{t}” was not filed.", front=t,
        because="nobody said where reception sees it") for t in titles])


def _item(session, language="en"):  # noqa: F811
    from beeverforge.actions.base import PRODUCT, Actor

    found = blockers.now(session.project, language=language, repositories={},
                         by=Actor(id=ADMIN, via="panel", scopes=frozenset({PRODUCT})))
    [item] = [one for one in found.items if one.key == "unfiled:2"]
    return item


def _agreed(session):  # noqa: F811
    session.wrote("pack")
    text, refused = session.call(session.desk(turn="w1"), "write_requirement", **TERMS, build=False)
    assert not refused, text


def _decided(session, *what):  # noqa: F811
    for n, one in enumerate(what):
        session.wrote(one)
        desk = session.desk(turn=f"d{n}")
        session.call(desk, "read_requirement", number=2)
        text, refused = session.call(desk, "record_decision", requirement_number=2, decision=one)
        assert not refused, text


@pytest.mark.parametrize("language, unknown, decided", [
    ("en", "Whether the product already does it is not known from here.",
     "Decided on that requirement: ["),
    ("pt-BR", "Se o produto já faz isto, não se sabe daqui.", "Decidido nesse requisito: [")])
def test_the_decision_stands_beside_the_reason_of_the_day_before_it(session, language, unknown,  # noqa: F811
                                                                    decided):
    _agreed(session)
    _left(session.project, 2, SEEN)
    before = _item(session, language)
    assert f"nobody said where reception sees it. {unknown}" in before.why, before.why
    assert decided not in before.why, before.why

    _decided(session, "Reception does not see the note.")

    after = _item(session, language)
    assert decided in after.why and "“Reception does not see the note.”" in after.why, after.why


def test_several_parts_carry_the_two_newest_decisions_and_no_more(session):  # noqa: F811
    _agreed(session)
    _left(session.project, 2, SEEN, "The note has at most 100 letters.")
    _decided(session, "The first one.", "The second one.", "The third one. " + "x" * 900)

    why = _item(session).why

    assert why.startswith("With no card: Reception sees the note of a booking; The note has at "
                          "most 100 letters. Whether"), why
    assert "The first one." not in why and "“The second one.”" in why and "The third one." in why
    assert "Missing" not in why and len(why) < 800, why
    # the page is read in two languages: a cut decision ends in "…", in no language of ours
    assert "…”." in why and "cut here" not in why and "\n" not in why, why


def test_what_the_product_role_reads_carries_it(session):  # noqa: F811
    _agreed(session)
    _left(session.project, 2, SEEN)
    _decided(session, "Reception does not see the note.")

    text, refused = session.call(session.desk(turn="o1"), "overview")

    [line] = [one for one in text.splitlines() if SEEN in one]
    assert not refused and "Decided on that requirement" in line, line
    assert "Reception does not see the note." in line, line


def test_requirements_that_cannot_be_read_take_nothing_off_the_list(session, monkeypatch):  # noqa: F811
    _agreed(session)
    _left(session.project, 2, SEEN)
    monkeypatch.setattr("beeverforge.techlead.sight._product_context",
                        lambda _p: SimpleNamespace(available=False, reason="no clone", link=None))

    why = _item(session).why
    assert "nobody said where reception sees it" in why and "Decided" not in why, why
