"""The guard of a project's slice of a shared board (#109): its refusal speaks the project's
language, the slice is asked only about a card the board's read did not return, a mismatched email
and token are named instead of the slice, and an unread board is said in the project's language."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

import asyncio
import urllib.request

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.adapters.board.jira import JiraProjectBoard
from beeverforge.adapters.tracker.jira import JiraTracker
from beeverforge.product.authoring import NOT_WAITING, WriteResult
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


# ── the writes that ask the slice before they write ─────────────────────────────────────────────

def _two_cards(session, monkeypatch):
    """A module, a card of this project's slice and one that left it, both still on the board."""
    module = ProductModule(session.project)
    tracker = module._tracker()
    inside, outside = (str(tracker.create_ticket(title=title, body="what is asked")).lstrip("#")
                       for title in ("A monthly report", "Another team's export"))
    monkeypatch.setattr(type(module._board()), "holds", lambda _s, r: str(r).lstrip("#") != outside,
                        raising=False)
    return module, tracker, inside, outside


def _outside(got, ref: str) -> None:
    assert not got.ok and got.refusal == NOT_WAITING, got
    assert got.detail == board_move_said("outside_the_slice", ref=ref, project="acme",
                                         language="en")


def _untouched(tracker, ref: str, before: str) -> None:
    assert tracker.get_ticket(ref).raw == before
    assert tracker.comments(ref) == []


def test_a_manual_verification_is_not_accepted_on_a_card_outside_the_slice(session, monkeypatch):
    module, tracker, inside, outside = _two_cards(session, monkeypatch)
    before = tracker.get_ticket(outside).raw

    _outside(module.accept_manual_verify(outside, by=ADMIN), outside)
    _untouched(tracker, outside, before)

    assert module.accept_manual_verify(inside, by=ADMIN).ok
    assert "manual_verify_accepted_by" in tracker.get_ticket(inside).raw


def test_a_card_outside_the_slice_is_not_sent_back_to_work(session, monkeypatch):
    module, tracker, inside, outside = _two_cards(session, monkeypatch)
    sent: list[str] = []
    monkeypatch.setattr(ProductModule, "_the_park", lambda _s, _n: None)
    monkeypatch.setattr(ProductModule, "_the_park_refused", lambda _s, _n: None)
    monkeypatch.setattr(ProductModule, "_resumed_through_the_door",
                        lambda _s, n, _b, **_kw: sent.append(n) or WriteResult(ok=True, ref=n))
    before = tracker.get_ticket(outside).raw

    _outside(module.resume_parked(outside, actor=ADMIN, instruction="try again"), outside)
    assert sent == []
    _untouched(tracker, outside, before)

    assert module.resume_parked(inside, actor=ADMIN, instruction="try again").ok
    assert sent == [inside]


def test_no_instruction_is_written_on_a_card_outside_the_slice(session, monkeypatch):
    module, tracker, inside, outside = _two_cards(session, monkeypatch)
    before = tracker.get_ticket(outside).raw

    # asked before a card is moved for the send-back, and again by the write
    _outside(module.the_instruction_refused(outside, actor=ADMIN, instruction="narrow it"),
             outside)
    _outside(module.write_the_instruction(outside, actor=ADMIN, instruction="narrow it"), outside)
    _untouched(tracker, outside, before)

    assert module.write_the_instruction(inside, actor=ADMIN, instruction="narrow it").ok
    assert "narrow it" in tracker.get_ticket(inside).raw


def test_an_acceptance_is_stamped_only_on_the_cards_of_the_slice(session, monkeypatch):
    module, tracker, inside, outside = _two_cards(session, monkeypatch)
    before = tracker.get_ticket(outside).raw

    refused, stamped = module.stamp_acceptance(1, [outside, inside], actor=ADMIN)

    _outside(refused, outside)
    _untouched(tracker, outside, before)
    assert stamped.ok and len(tracker.comments(inside)) == 1


def test_a_card_is_not_folded_into_one_outside_the_slice(session, monkeypatch):
    module, tracker, inside, outside = _two_cards(session, monkeypatch)
    duplicate = str(tracker.create_ticket(title="A report, again", body="again")).lstrip("#")
    before = tracker.get_ticket(outside).raw

    got = module.close_card(duplicate, actor=ADMIN, in_favour_of=outside)

    _outside(got, outside)
    _untouched(tracker, outside, before)
    assert tracker.get_ticket(duplicate).state == "open" and tracker.comments(duplicate) == []

    assert module.close_card(duplicate, actor=ADMIN, in_favour_of=inside).ok
    assert tracker.get_ticket(duplicate).state == "closed" and len(tracker.comments(inside)) == 1


def test_a_citation_is_repointed_only_on_the_cards_of_the_slice(session, monkeypatch):
    module, tracker, inside, outside = _two_cards(session, monkeypatch)
    cards = {t.number: t for t in session.board()}
    monkeypatch.setattr(ProductModule, "_orphans",
                        lambda _s: [(cards[outside], 7, 1), (cards[inside], 7, 1)])
    before = tracker.get_ticket(outside).raw

    refused, repointed = module.repoint_orphans()

    _outside(refused, outside)
    _untouched(tracker, outside, before)
    assert repointed.ok and "## Source" in tracker.get_ticket(inside).raw


# ── a comment where the scoped board cannot be built ────────────────────────────────────────────

def test_a_comment_is_not_posted_when_the_scoped_board_cannot_be_built(session, monkeypatch):
    module = ProductModule(session.project)
    tracker = module._tracker()
    ref = str(tracker.create_ticket(title="A monthly report", body="")).lstrip("#")

    def unbuilt(*_a, **_kw):
        raise RuntimeError("the board's scope could not be read")

    monkeypatch.setattr("beeverforge.adapters.board.build_board", unbuilt)
    by = Actor(id=ADMIN, via="panel", admin=True, scopes=frozenset({actions.FLOOR}))

    out = asyncio.run(actions.perform("card_comment", by=by, project="acme", issue=ref,
                                      message="is this still wanted?"))

    assert not out.ok and tracker.comments(ref) == [], out.message
