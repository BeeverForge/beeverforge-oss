"""#692: a card in Needs Action offers the project page's Resume (re-run from the top) in its drawer.

Both were only on the project page and the home page's "Needs you", so a person who opened the
parked card on the board had to leave it to act on it. The drawer now offers the same two through
`actJob`, the function the project page calls — no second path. The read says which cards are
parked (`card_view`'s `parked`, from the card's stage); the page does not guess from a column name.

The page's own functions run under node; the read is proven through `card_view`. No Docker, no
engine.
"""

from __future__ import annotations

import json

import pytest

from tests.test_a_refusal_is_not_an_answer import run

WORDS = {"close": "Close card", "remove": "Remove from the board", "note": ""}


def _card(**more) -> dict:
    return {"ref": "7", "readable": True, "title": "t", "body": "b", "state": "open",
            "column": "Needs Action", "opened_by_product": "", "started": True, "removes": True,
            "words": WORDS, **more}


def _drawer(card: dict) -> dict:
    stubs = ("let _bd={project:'acme',card:'7',ask:null,data:{}};let _pv={ask:null};"
             "const acts=[];async function actJob(p,i,a){acts.push([p,i,a])}"
             "async function refreshBoard(){}"
             f"const CARD={json.dumps(card)};")
    return run("const html=_bcontrols(CARD,'board');"
               "const labels=[...html.matchAll(/<button[^>]*>([^<]*)<\\/button>/g)].map(m=>m[1]);"
               "const clicks=[...html.matchAll(/onclick=\"([^\"]*)\"[^>]*>(▶ Resume|Retry from the top)</g)]"
               ".map(m=>m[1]);"
               "for(const c of clicks){await eval(c);}"
               "return {labels,clicks,acts}",
               "_bcontrols", "boardCardResume", stubs=stubs)


def test_a_parked_card_offers_the_project_pages_resume_once_through_its_action():
    got = _drawer(_card(parked=True))
    resumes = [x for x in got["labels"] if "Resume" in x or "from the top" in x]
    assert resumes == ["▶ Resume"], got     # one button: Resume IS re-run from the top
    assert got["acts"] == [["acme", "7", "resume"]], got


@pytest.mark.parametrize("more", [{"parked": False}, {}])
def test_a_card_that_is_not_parked_offers_neither(more):
    got = _drawer(_card(**more))
    assert not [x for x in got["labels"] if "Resume" in x or "from the top" in x], got
    assert got["acts"] == []


def test_the_read_says_a_card_in_needs_action_is_parked_and_no_other_is(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    from beeverforge.actions.catalog import card_view
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path),
                         tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    tracker, board = build_tracker(project), build_board(project)
    ref = tracker.create_ticket(title="t", body="## Objective\nx\n")
    for column, parked in (("Needs Action", True), ("TO-DO", False), ("In progress", False)):
        board.set_column(issue=ref, issue_url="", name=column)
        assert card_view(project, tracker, board, ref, opened_by="")["parked"] is parked, column


def test_the_project_page_gives_resume_the_same_action_the_drawer_calls():
    """The project page's Resume is `actJob` with `resume` — and it has no separate action for
    "re-run it from the top": its own title says Resume IS that. The drawer's two buttons call
    that one action, so there is nothing else for Retry from the top to call."""
    import pathlib
    import re

    page = (pathlib.Path(__file__).resolve().parent.parent
            / "beeverforge" / "api" / "panel.html").read_text(encoding="utf-8")
    assert re.search(r'data-act="actJob"[^>]*data-k="resume" title="[^\n]*re-run it from the top',
                     page), "the project page's Resume is no longer actJob/resume"
