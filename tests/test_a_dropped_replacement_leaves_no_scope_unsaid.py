"""A requirement that had replaced another is dropped: what it had replaced is either back in force
or left with no requirement on purpose, never pointing at a dead text without anybody saying so."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

import subprocess

from beeverforge import actions
from beeverforge.actions.base import Actor
from beeverforge.product.module import ProductModule
from tests.a_product_session import ADMIN, a_requirement_agreed, git_bed, session  # noqa: F401


def _replaced(session, tmp_path, *, later: str = "proposed") -> None:
    """REQ-0002 is written, and REQ-0001 marked as replaced by it."""
    module = ProductModule(session.project)
    where = tmp_path / "write"

    def git(*args):
        subprocess.run(["git", *args], check=True, capture_output=True)

    git("clone", "-q", module._clone_url("acme/docs"), str(where))
    text = (a_requirement_agreed().replace("# Seed", "# Later")
            .replace("REQ-0001", "REQ-0002").replace("accepted", later))
    (where / "requirements" / "0002-later.md").write_text(text)
    git("-C", str(where), "add", "-A")
    git("-C", str(where), "commit", "-qm", "later")
    git("-C", str(where), "push", "-q")
    done = ProductModule(session.project).supersede(1, by=2, actor=ADMIN)
    assert done.ok, done.detail


def _corpus(session):
    return ProductModule(session.project).context(refresh=True).corpus


def _codes(session) -> list[str]:
    return [f.code for f in _corpus(session).findings if f.level == "error"]


def test_a_drop_that_would_leave_one_behind_asks_first_and_writes_nothing(session, tmp_path):
    _replaced(session, tmp_path)
    desk = session.desk()
    session.wrote("drop requirement 2")
    text, refused = session.call(desk, "withdraw_requirement", number=2, why="not wanted")
    assert refused and "REQ-0001" in text
    assert _corpus(session).by_number(2).status == "proposed"


def test_restore_puts_the_replaced_one_back_as_it_was(session, tmp_path):
    _replaced(session, tmp_path)
    done = ProductModule(session.project).drop(2, actor=ADMIN, replaced="restore")
    assert done.ok, done.detail
    corpus = _corpus(session)
    assert (corpus.by_number(1).status, corpus.by_number(2).status) == ("accepted", "dropped")
    assert _codes(session) == []


def test_leaving_it_on_purpose_is_recorded_with_who(session, tmp_path):
    _replaced(session, tmp_path)
    done = ProductModule(session.project).drop(2, actor=ADMIN, reason="gone", replaced="none")
    assert done.ok, done.detail
    corpus = _corpus(session)
    assert corpus.by_number(1).superseded_by == 2 and corpus.by_number(2).left_without == [1]
    assert f"REQ-0001 by {ADMIN}" in corpus.by_number(2).body
    assert _codes(session) == []


def test_one_left_by_an_earlier_drop_is_reported_and_can_still_be_restored(session, tmp_path):
    """The case that exists today: B was dropped by the old writer, A still points at it."""
    _replaced(session, tmp_path)
    module = ProductModule(session.project)
    where = tmp_path / "write"
    page = where / "requirements" / "0002-later.md"
    subprocess.run(["git", "-C", str(where), "pull", "-q"], check=True)
    page.write_text(page.read_text().replace("**Status:** proposed", "**Status:** dropped"))
    subprocess.run(["git", "-C", str(where), "commit", "-qam", "dropped"], check=True)
    subprocess.run(["git", "-C", str(where), "push", "-q"], check=True)
    assert "superseded-by-dropped" in _codes(session)

    done = module.drop(2, actor=ADMIN, replaced="restore")

    assert done.ok, done.detail
    assert _corpus(session).by_number(1).status == "accepted" and _codes(session) == []


def _head(session) -> str:
    url = ProductModule(session.project)._clone_url("acme/docs")
    return subprocess.run(["git", "ls-remote", url, "HEAD"], check=True, capture_output=True,
                          text=True).stdout


async def test_one_already_left_on_record_is_not_asked_about_again(session, tmp_path):
    _replaced(session, tmp_path)
    assert ProductModule(session.project).drop(2, actor=ADMIN, replaced="none").ok
    body, head = _corpus(session).by_number(2).body, _head(session)

    again = ProductModule(session.project).drop(2, actor=ADMIN, replaced="none")
    rows = await actions.perform("product_requirements", project="acme",
                                 by=Actor(id=ADMIN, via="panel", scopes=frozenset({"product"}),
                                          admin=True))
    session.wrote("drop requirement 2")
    _text, refused = session.call(session.desk(), "withdraw_requirement", number=2,
                                  why="not wanted", replaced="none")

    assert again.ok and again.existed
    assert (_corpus(session).by_number(2).body, _head(session)) == (body, head)
    assert [r["replaced_numbers"] for r in rows.data["requirements"]] == [[], []]
    assert refused


def test_one_left_without_a_requirement_can_still_be_put_back_in_force(session, tmp_path):
    _replaced(session, tmp_path)
    assert ProductModule(session.project).drop(2, actor=ADMIN, replaced="none").ok

    done = ProductModule(session.project).drop(2, actor=ADMIN, replaced="restore")

    assert done.ok and not done.existed
    assert _corpus(session).by_number(1).is_live
