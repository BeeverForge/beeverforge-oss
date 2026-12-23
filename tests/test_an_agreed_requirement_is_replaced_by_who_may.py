"""An agreed requirement is replaced only by who may agree, and only as it was shown.

Through the session's own way: `propose_requirement` naming what it replaces, then the person's yes
through the desk (`confirm`). What is asserted is what the product's requirements hold afterwards.
A file sent while a proposal waits reaching the session is
`test_the_documents_a_person_sends_reach_the_session_whole.py`'s matter.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import subprocess

from beeverforge.product.authoring import would_replace
from beeverforge.product.board import forget_board
from tests.a_product_session import ADMIN, OUTSIDER, Session, git_bed, session  # noqa: F401

SEED = "the seed holds"
NEW = {"title": "Seed, by client", "why": "The books are read one client at a time.",
       "must_be_true": ["it grows by client"], "replaces": 1}


def _requirements(session: Session) -> dict:
    corpus = session.desk().module(fresh=True).context(refresh=True).corpus
    return {one.number: one for one in corpus.requirements}


def _proposes(session: Session, person: str = ADMIN):
    """The desk of the turn in which `person` asked, and was shown what takes the seed's place."""
    session.wrote("the seed has to grow by client", person=person)
    desk = session.desk(turn="m1", person=person)
    text, refused = session.call(desk, "propose_requirement", **NEW)
    assert not refused, text
    return desk


def _changed_by_hand(session: Session, was: str, now: str) -> None:
    """The seed's document changed in its repository by somebody who uses no conversation."""
    url = session.desk().module(fresh=True)._clone_url(session.project.product.docs_repo)
    work = session.root / "by-hand"
    subprocess.run(["git", "clone", "-q", "--no-local", url, str(work)], check=True)
    [file] = (work / "requirements").glob("0001-*.md")
    text = file.read_text()
    assert was in text, text
    file.write_text(text.replace(was, now))
    for args in (["commit", "-qam", "by hand"], ["push", "-q", "origin", "HEAD"]):
        subprocess.run(["git", *args], cwd=work, check=True, capture_output=True)
    forget_board()


def _asks_without_the_right(session: Session) -> None:
    """One who may not agree asks for the replacement, and says yes to whatever waits for them."""
    session.wrote("the seed has to grow by client", person=OUTSIDER)
    desk = session.desk(turn="m1", person=OUTSIDER)
    session.call(desk, "propose_requirement", **NEW)
    session.yes(desk)


def test_one_who_may_not_agree_leaves_the_agreed_one_in_force(session):
    _asks_without_the_right(session)

    seed = _requirements(session)[1]
    assert seed.is_live and seed.is_promise and seed.superseded_by is None


def test_what_one_who_may_not_agree_asked_is_kept_as_proposed(session):
    _asks_without_the_right(session)

    found = _requirements(session)
    assert list(found) == [1, 2], "theirs waits for who may agree"
    assert not found[2].is_promise and would_replace(found[2].body) == [1]
    assert not session.board(), "nothing is built from it"


def test_it_takes_the_place_of_the_agreed_one_when_one_who_may_agrees(session):
    _asks_without_the_right(session)
    session.wrote("agree to what they asked")

    said, refused = session.call(session.desk(turn="m9"), "record_requirement", requirement_number=2)

    found = _requirements(session)
    assert not refused, said
    assert found[2].is_live and found[2].is_promise
    assert found[1].superseded_by == 2 and not found[1].is_live


def test_the_yes_of_an_admin_replaces_it(session):
    desk = _proposes(session)

    _after, did = session.yes(desk)

    assert did and did["outcome"] == "done", did
    found = _requirements(session)
    assert found[1].superseded_by == 2 and not found[1].is_live
    assert found[2].is_live


def test_a_text_changed_between_the_showing_and_the_yes_is_not_written_over(session):
    desk = _proposes(session)
    _changed_by_hand(session, SEED, "the seed holds, and is weighed")

    _after, did = session.yes(desk)

    found = _requirements(session)
    assert list(found) == [1], (did, found)
    assert found[1].is_live and found[1].superseded_by is None
    assert "and is weighed" in found[1].body
