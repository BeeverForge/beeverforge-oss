"""A board's card says which requirement it carries out (#1179).

THE READER OF A BOARD COULD NOT LINK A CARD TO ITS REQUIREMENT: the card's own `## Source`
section (or, for a defect, its heading) cites `REQ-NNNN`, and `product.module._cited_requirement`
was the one reader of that citation — used only by the product's live read. The board read and
the board's publication now carry the same number on every card, `null` when the card cites none.

WHAT IS HELD HERE, on the local board and a fake sink, with a fake clock:
  · a card citing a requirement in `## Source` says its number; a defect saying it in its
    heading says its number; a card citing none says `null`;
  · the same field travels over HTTP on `/api/v1/board/{project}` and in the board's publication;
  · cards closed as delivered, in Done, carry it too;
  · a card whose text cannot be parsed is `null` and logs a warning; the read never fails;
  · a state written before the field existed republishes the board once, then only changes;
  · the published API description names the field and says it is the card's own text.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

SOURCE_CARD = """## Objective

Build the monthly close

## Source

REQ-0003 — `requirements/0003-monthly-close.md`
"""

DEFECT_CARD = """## The broken promise — REQ-0007

The export stopped carrying the totals.
"""

PLAIN_CARD = """## Objective

Tidy the wording of the footer
"""


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    """A local project with its real file board, tracker columns and registry entry."""
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS"):
        monkeypatch.delenv(var, raising=False)
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    return project, build_tracker(project), build_board(project)


def _cards(deployment) -> dict[str, dict]:
    _project, tracker, _board = deployment
    first = tracker.create_ticket(title="Monthly close", body=SOURCE_CARD, column="todo")
    second = tracker.create_ticket(title="Export stopped", body=DEFECT_CARD, column="todo")
    third = tracker.create_ticket(title="Footer wording", body=PLAIN_CARD, column="todo")
    return {ref.lstrip("#"): ref for ref in (first, second, third)}


def _answer() -> dict[str, dict]:
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    response = TestClient(app).get("/api/v1/board/acme")
    assert response.status_code == 200, response.text
    return {card["ref"]: card for card in response.json()["cards"]}


class Sink:
    def __init__(self) -> None:
        self.given: list = []

    def takes(self, model: str) -> bool:
        return model == "board"

    def publish(self, pub) -> bool:
        self.given.append(pub)
        return True


class Clock:
    def __call__(self) -> datetime:
        return datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def test_the_board_read_says_which_requirement_each_card_carries_out(deployment):
    refs = _cards(deployment)

    got = _answer()

    assert {key: got[key]["requirement"] for key in refs} == {"1": 3, "2": 7, "3": None}
    assert "requirement" in got["3"], "a card citing none says null, never leaves it out"


def test_a_card_closed_as_delivered_carries_its_requirement_too(deployment):
    _project, tracker, _board = deployment
    source = tracker.create_ticket(title="Monthly close", body=SOURCE_CARD, column="todo")
    plain = tracker.create_ticket(title="Footer wording", body=PLAIN_CARD, column="todo")
    tracker.close_ticket(source, "", delivered=True)
    tracker.close_ticket(plain, "", delivered=True)

    got = _answer()

    done = {ref[1:]: got[ref[1:]]["requirement"] for ref in (source, plain)
            if got[ref[1:]]["column"] == "Done"}
    assert done == {source.lstrip("#"): 3, plain.lstrip("#"): None}


def test_the_board_publication_carries_the_requirement(deployment):
    from beeverforge.observability import board_publication

    refs = _cards(deployment)
    sink = Sink()
    done = board_publication.publish_project(deployment[0], after_action=True, sink=sink,
                                             clock=Clock())

    assert done.published == 1, done.said
    body = sink.given[0].rows[0].body
    cards = {card["ref"]: card for card in body["cards"]}
    assert {key: cards[key]["requirement"] for key in refs} == {"1": 3, "2": 7, "3": None}
    assert "requirement" in cards["3"]


def test_a_card_whose_text_cannot_be_parsed_has_no_requirement_and_logs_a_warning(
        deployment, monkeypatch, caplog):
    from beeverforge.api.app import board_view

    _cards(deployment)

    def boom(_body):
        raise RuntimeError("the text is not a card this reader can parse")

    monkeypatch.setattr("beeverforge.product.module._cited_requirement", boom)
    with caplog.at_level("WARNING"):
        answer = board_view("acme")

    assert answer["cards"], "the board read stands even when one card cannot be parsed"
    assert all(card["requirement"] is None for card in answer["cards"])
    assert "requirement could not be read" in caplog.text


def test_a_state_from_before_the_field_republishes_the_board_once(deployment):
    from beeverforge.api.app import board_view
    from beeverforge.api.read_models import BoardRead
    from beeverforge.observability import board_publication
    from beeverforge.observability.publication import PublishedState, content_hash
    from beeverforge.paths import project_memory_dir

    _cards(deployment)
    project = deployment[0]
    # the state the publisher itself leaves, then the same body as it was hashed before the field
    board_publication.publish_project(project, after_action=True, sink=Sink(), clock=Clock())
    old = BoardRead.model_validate(board_view(project.name)).model_dump(mode="json")
    for card in old["cards"]:
        card.pop("requirement")
    state_path = project_memory_dir(project) / "board.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = PublishedState(state_path)
    current = BoardRead.model_validate(board_view(project.name)).model_dump(mode="json")
    assert state.hashes["board"] == content_hash(current), "this hashes what the publisher hashes"
    state.hashes["board"] = content_hash(old)
    state.save()

    sink = Sink()
    first = board_publication.publish_project(project, after_action=True, sink=sink,
                                              clock=Clock())
    second = board_publication.publish_project(project, after_action=True, sink=sink,
                                               clock=Clock())

    assert first.published == 1 and len(sink.given) == 1, first.said
    assert "requirement" in sink.given[0].rows[0].body["cards"][0]
    assert second.published == 0 and len(sink.given) == 1, second.said


def test_the_committed_description_names_the_requirement_field_and_whose_text_it_is():
    schema = json.loads((ROOT / "docs" / "reference" / "openapi.json").read_text())
    card = schema["components"]["schemas"]["BoardCard"]

    assert "requirement" in card["properties"]
    said = " ".join(card.get("description", "").split())
    assert "requirement" in said and "anybody who can write the card" in said, said
