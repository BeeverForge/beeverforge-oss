"""The guard of a project's slice of a shared board (#109): its refusal speaks the project's
language, the slice is asked only about a card the board's read did not return, a mismatched email
and token are named instead of the slice, and an unread board is said in the project's language."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

import urllib.request

from beeverforge.actions import catalog
from beeverforge.adapters.board.jira import JiraProjectBoard
from beeverforge.adapters.tracker.jira import JiraTracker
from beeverforge.product.module import ProductModule
from beeverforge.product.voice import board_move_said
from tests.a_jira_site_for_one_token import Answer, _refuse
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401


def _cards(session):
    module = ProductModule(session.project.model_copy(update={"language": "pt-BR"}))
    ref = module._tracker().create_ticket(title="A monthly report", body="")
    return module, str(ref).lstrip("#"), module._board()


def test_a_card_the_read_returned_is_not_asked_about(session, monkeypatch):
    module, ref, board = _cards(session)
    asked = []
    monkeypatch.setattr(type(board), "holds", lambda _s, r: asked.append(r) or True,
                        raising=False)
    assert module.promote([ref], actor=ADMIN)[0].ok
    assert asked == []


def test_the_refusal_of_a_card_outside_the_slice_speaks_the_projects_language(session,
                                                                             monkeypatch):
    module, ref, board = _cards(session)
    monkeypatch.setattr(type(board), "columns", lambda _s: {})
    monkeypatch.setattr(type(board), "holds", lambda _s, _r: False, raising=False)
    got = module.promote([ref], actor=ADMIN)[0]
    assert got.detail == board_move_said("outside_the_slice", ref=ref, project="acme",
                                         language="pt-BR")


def test_a_mismatched_pair_is_named_and_the_card_is_not_said_to_be_outside(session,
                                                                           monkeypatch):
    def site(req, timeout=0):
        if "/myself" in req.full_url:
            raise _refuse(req.full_url, 401)
        if "/search/jql" in req.full_url:
            return Answer({"issues": [], "isLast": True})
        raise _refuse(req.full_url, 404)

    monkeypatch.setattr(urllib.request, "urlopen", site)
    tracker = JiraTracker(site="https://acme.atlassian.net", project_key="DAR",
                          email="a@b.example", token="t", scope_jql='labels = "of-api"')
    module = ProductModule(session.project.model_copy(update={"language": "pt-BR"}))
    got = module.promote(["DAR-2"], actor=ADMIN, board=JiraProjectBoard(tracker))[0]
    assert not got.ok
    # one sentence of the reply's own language, with nothing appended to it
    assert got.detail == board_move_said("wrong_pair", email="a@b.example", language="pt-BR")


def test_an_unread_board_is_said_in_the_projects_language(session):
    project = session.project.model_copy(update={"language": "pt-BR"})

    class Unread:
        def columns(self):
            return None

    said = catalog._stage(project, Unread(), "#1").cannot_tell
    assert said.startswith("Não consegui ler o quadro de acme")
