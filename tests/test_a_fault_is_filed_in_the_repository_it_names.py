"""A fault or a small change that names a repository of the product is filed as a card of it, and
its job runs there, as a requirement's card does (#1604).

WHAT WAS MEASURED: the role could not say where a fault belonged, so the card named the repository
only in its words, was built in the default one, and ended with nothing changed.

Through the role's own `write_cards`, on a product of two declared repositories: what the board
records, and what the job would check out.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge import namespace
from beeverforge.adapters.board_setup.local import LocalBoardSetup
from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.adapters.tracker.registry import build_tracker
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.registry import ProjectRegistry
from beeverforge.runtime.card_repo import _runner_view
from tests import the_git_bed
from tests.a_product_session import MANIFEST, Session, git_bed, session  # noqa: F401
from tests.several_repositories import git

LIB = "acme-lib"


@pytest.fixture
def two(session: Session, tmp_path, git_bed):
    """`acme` declares a second repository, `acme-lib`; `(the session, where its code is)`."""
    lib = the_git_bed.a_repository_with_files(
        git_bed, tmp_path / "shared-code", {namespace.MANIFEST: MANIFEST, "reader.py": "x = 1\n"})
    ref = ProviderRef(kind="local", repo=LIB, options={})
    ProjectRegistry().add(Project(name=LIB, repo_path=str(lib), tracker=ref, forge=ref,
                                  product=ProductConfig(docs_repo="acme/docs")))
    LocalBoardSetup().create(project=ProjectRegistry().get(LIB), owner="", title=LIB, token=None)
    context = namespace.operator_path("context/acme/docs.git")
    clone = tmp_path / "declare"
    git(tmp_path, "clone", "-q", str(context), str(clone))
    (clone / ".beeverforge" / "product.yaml").write_text(
        f"product: acme\nsources:\n  - acme\n  - {LIB}\n")
    git(clone, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "two repositories")
    git(clone, "push", "-q")
    return session, lib


def _card(title: str, **more) -> dict:
    return {"title": title, "objective": "the reader takes the date form",
            "criteria": [{"must": "the date form is read", "proof": "test"}], **more}


def _write(session: Session, card: dict, turn: str = "m1", **given) -> tuple[str, bool]:
    session.wrote("the reader does not take this date form")
    return session.call(session.desk(turn=turn), "write_cards", cards=[card], **given)


@pytest.mark.parametrize("fault", [True, False], ids=["a fault", "a small change"])
def test_a_card_that_names_a_repository_is_filed_and_run_there(two, fault):
    session, lib = two

    said, refused = _write(session, _card("read the date form", repository=LIB), fault=fault)

    assert not refused, said
    [card] = session.board()
    ref = str(card.number)
    tracker = build_tracker(session.project)
    assert tracker.repository_of(ref) == LIB
    raw = tracker.get_ticket(ref).raw
    assert parse_ticket_body(id="#1", title="t", body=raw, repo="acme").belongs_to == LIB
    assert f"Its change belongs to `{LIB}`." in raw
    view, _key = _runner_view(session.project, ref)
    assert view.repo_path == str(lib)


@pytest.mark.parametrize("fault", [True, False], ids=["a fault", "a small change"])
def test_a_card_that_names_none_is_the_projects_own(two, fault):
    session, _lib = two

    said, refused = _write(session, _card("read the date form"), fault=fault)

    assert not refused, said
    [card] = session.board()
    assert build_tracker(session.project).repository_of(str(card.number)) == ""
    assert _runner_view(session.project, str(card.number))[0].repo_path == session.project.repo_path


@pytest.mark.parametrize("given", [{"fault": True}, {}, {"requirement_number": 1}],
                         ids=["a fault", "a small change", "a requirement's card"])
def test_a_repository_the_product_does_not_declare_is_refused(two, given):
    session, _lib = two

    said, refused = _write(session, _card("read the date form", repository="somebody-else"),
                           **given)

    assert refused and "not one of this product's repositories" in said, said
    assert f"`acme`, `{LIB}`" in said
    assert session.board() == []


def test_one_title_in_two_repositories_is_two_cards(two):
    session, _lib = two
    _write(session, _card("read the date form"))

    said, refused = _write(session, _card("read the date form", repository=LIB), turn="m2")

    assert not refused, said
    tracker = build_tracker(session.project)
    assert [tracker.repository_of(str(c.number)) for c in session.board()] == ["", LIB]
