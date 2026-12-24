"""Who asked for a card is kept where the tracker cannot change it, and the API reads it back.

The record is written when the core opens a card: the card's reference, the requester's identity
as the core knows it, the conversation the request came from and when. It lives in its own store
beside the project's memory, never in the card's text. Editing the card in the tracker cannot
change it. The read surface and its typed /api/v1 route return the record, and a card the core
never opened answers that it has none.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from beeverforge import actions
from beeverforge.actions import Actor
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.registry import ProjectRegistry

ROOM = "acme"
ANA = "ana-requester-77"
ANAS = f"person:{ANA}"
BODY = "## Objective\n\nExport the monthly report.\n\n## Acceptance criteria\n\n- [ ] it exports\n"


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A registered local project, its board created, and its own memory/journal directory."""
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.product.board import forget_board

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    registry = ProjectRegistry()
    registry.add(Project(name=ROOM, repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo=ROOM, options={}),
                         product=ProductConfig(docs_repo="acme/acme-docs", admins=[ANA])))
    found = registry.get(ROOM)
    LocalBoardSetup().create(project=found, owner="", title=ROOM, token=None)
    forget_board()
    yield found
    forget_board()


def _act(name: str, by: Actor | None = None, **params):
    return asyncio.run(actions.perform(name, by=by or _ana(), **params))


def _ana(**changes) -> Actor:
    base = {"id": ANA, "display": "Ana", "via": "panel", "admin": True, "conversation": ANAS}
    return Actor(**{**base, **changes})


def _pen(project, tmp_path):
    """The product role's real pen, over the project's own tracker and board."""
    from beeverforge.product.config import ProductLink
    from beeverforge.product.corpus import Corpus
    from beeverforge.product.loader import ProductContext
    from beeverforge.product.module import ProductModule

    ctx = ProductContext(link=ProductLink(active=True, docs_repo="acme/acme-docs", kind="ok",
                                          reason="fine"),
                         corpus=Corpus(), docs_path=str(tmp_path), docs_commit="abc123",
                         requirements_dir="requirements")
    return ProductModule(project, context=ctx, agent=object())


def _record(project, ref: str):
    out = _act("card_requester", project=project.name, issue=ref)
    assert out.ok, out
    return out


# ── written when the core opens a card, and readable back ───────────────────────────────────────

def test_the_record_store_keeps_the_card_identity_conversation_and_time(project):
    from beeverforge import requester_record

    before = datetime.now(UTC) - timedelta(seconds=2)
    written = requester_record.record_opened(project, "#7", requester="<@U04ANA>",
                                             conversation="person:U04ANA")
    after = datetime.now(UTC) + timedelta(seconds=2)

    assert written is True
    found = requester_record.read(project, "7")
    assert found is not None
    assert (found.card, found.requester, found.conversation) == ("7", "U04ANA", "person:U04ANA")
    at = datetime.fromisoformat(found.at)
    assert before <= at <= after


def test_opening_a_card_as_a_person_records_who_asked_where_and_when(project):
    opened = _act("card_create", project=project.name, title="Export the report", body=BODY)
    assert opened.ok, opened

    out = _record(project, opened.data["issue"])

    assert out.data["recorded"] is True
    assert out.data["requester"] == ANA
    assert out.data["conversation"] == ANAS
    at = datetime.fromisoformat(out.data["at"])
    assert at.tzinfo is not None and at <= datetime.now(UTC) + timedelta(seconds=2)


def test_a_card_the_product_role_opens_for_a_person_records_its_request(project, tmp_path):
    result = _pen(project, tmp_path).file_ticket(
        title="Export the monthly report", described="the monthly report", reported_by=ANA,
        conversation=ANAS, requester=ANA)

    assert result.ok, result
    out = _record(project, result.ref)
    assert out.data["recorded"] is True and out.data["requester"] == ANA
    assert out.data["conversation"] == ANAS


def test_a_defect_the_product_role_files_for_a_person_records_its_request(project, tmp_path):
    result = _pen(project, tmp_path).file_defect(
        restated="the export writes an empty file", reported_by=ANA, violates=None,
        conversation=ANAS, requester=ANA)

    assert result.ok, result
    out = _record(project, result.ref)
    assert out.data["recorded"] is True and out.data["requester"] == ANA
    assert out.data["conversation"] == ANAS


def test_a_card_of_a_requirements_breakdown_records_who_asked(project, tmp_path):
    from beeverforge.product.corpus import Requirement
    from beeverforge.product.module import _Filing
    from beeverforge.product.role import IssueDraft

    mod = _pen(project, tmp_path)
    requirement = Requirement(number=4, slug="filtro", path="0004-filtro.md", title="Filtro",
                              status="accepted", asked_by=ANA)
    draft = IssueDraft(title="the filter", objective="filter the list", cites=4)

    result = mod._file_one(draft, requirement, mod._tracker(), mod._board(),
                           filing=_Filing(by=ANA, requester=ANA, conversation=ANAS))

    assert result is not None and result.ok, result
    from beeverforge import requester_record

    found = requester_record.read(mod.project, result.ref)
    assert found is not None
    assert (found.requester, found.conversation) == (ANA, ANAS)


@pytest.mark.parametrize(("asked_by", "staged", "actor", "expected"), [
    (ANA, "bruno-staged", "carla-actor", ANA),
    ("unrecorded", "bruno-staged", "carla-actor", "bruno-staged"),
    ("", "", "carla-actor", "carla-actor"),
])
def test_a_breakdown_card_prefers_the_requirements_requester_then_the_staged_one_then_the_actor(
        project, tmp_path, asked_by, staged, actor, expected):
    from beeverforge.product.corpus import Requirement
    from beeverforge.product.module import _Filing
    from beeverforge.product.role import IssueDraft

    mod = _pen(project, tmp_path)
    requirement = Requirement(number=4, slug="filtro", path="0004-filtro.md", title="Filtro",
                              status="accepted", asked_by=asked_by)
    draft = IssueDraft(title="the filter", objective="filter the list", cites=4)

    result = mod._file_one(draft, requirement, mod._tracker(), mod._board(),
                           filing=_Filing(by=actor, requester=staged, conversation=ANAS))

    assert result is not None and result.ok, result
    from beeverforge import requester_record

    found = requester_record.read(mod.project, result.ref)
    assert found is not None and found.requester == expected


# ── the card's text cannot change it ────────────────────────────────────────────────────────────

def test_editing_the_cards_front_matter_and_body_leaves_the_record_as_it_was(project, tmp_path):
    from beeverforge.adapters.tracker.registry import build_tracker
    opened = _pen(project, tmp_path).file_ticket(
        title="Export the monthly report", described="the monthly report", reported_by=ANA,
        conversation=ANAS, requester=ANA)
    assert opened.ok, opened
    tracker = build_tracker(project)
    forged = ('---\nrequester: "bruno-forged"\n---\n'
              '## Objective\n\nExport the monthly report.\n\n'
              '**Pedido por:** bruno-forged\n')
    tracker.update_body(opened.ref, forged)
    assert tracker.get_ticket(opened.ref).requester == "bruno-forged"

    out = _record(project, opened.ref)

    assert out.data["requester"] == ANA and out.data["conversation"] == ANAS


# ── no record is an answer, not a guess ─────────────────────────────────────────────────────────

def test_a_card_opened_by_hand_answers_that_it_has_no_record(project):
    from beeverforge.adapters.tracker.registry import build_tracker

    hand = build_tracker(project).create_ticket(title="Written on the board", body=BODY)

    out = _record(project, hand)

    assert out.ok
    assert out.data["recorded"] is False
    assert out.data["requester"] is None and out.data["conversation"] is None
    assert out.data["at"] is None
    assert "no record" in out.message.lower()


@pytest.mark.parametrize("damage", ["malformed", "directory", "dangling"])
def test_a_damaged_store_is_unreadable_and_answers_503(project, monkeypatch, damage):
    from beeverforge import requester_record

    path = requester_record.store_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    if damage == "malformed":
        path.write_text("{not json", encoding="utf-8")
    elif damage == "directory":
        path.mkdir()
    else:
        path.symlink_to(path.with_name("lost.json"))

    with pytest.raises(requester_record.Unreadable):
        requester_record.read(project, "7")

    out = _act("card_requester", project=project.name, issue="7")
    assert not out.ok and out.code == actions.UNAVAILABLE, out
    assert out.data["reason"] == "unavailable"
    assert "could not be read" in out.message.lower()

    got = _client(monkeypatch).get(f"/api/v1/card/{ROOM}/7/requester")
    assert got.status_code == 503, got.text
    assert "could not be read" in got.json()["detail"]


# ── through the typed /api/v1 read route too ────────────────────────────────────────────────────

def _client(monkeypatch) -> TestClient:
    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS",
                "BEEVERFORGE_BOARD_TOKEN", "BEEVERFORGE_BOARD_TOKENS",
                "BEEVERFORGE_IDENTITY"):
        monkeypatch.delenv(var, raising=False)
    from beeverforge.api.app import app

    return TestClient(app)


def test_the_typed_route_reads_the_record_back(project, monkeypatch):
    opened = _act("card_create", project=project.name, title="Export the report", body=BODY)
    client = _client(monkeypatch)

    got = client.get(f"/api/v1/card/{ROOM}/{str(opened.data['issue']).lstrip('#')}/requester")

    assert got.status_code == 200, got.text
    body = got.json()
    assert body["recorded"] is True and body["requester"] == ANA
    assert body["conversation"] == ANAS and body["at"]


def test_the_typed_route_says_when_a_card_has_no_record(project, monkeypatch):
    from beeverforge.adapters.tracker.registry import build_tracker

    hand = build_tracker(project).create_ticket(title="Written on the board", body=BODY)
    client = _client(monkeypatch)

    got = client.get(f"/api/v1/card/{ROOM}/{str(hand).lstrip('#')}/requester")

    assert got.status_code == 200, got.text
    body = got.json()
    assert body["recorded"] is False and body["requester"] is None
    assert "detail" not in body or not body["detail"]


def test_the_parts_of_a_split_card_keep_who_asked_for_it(project, monkeypatch):
    from beeverforge import requester_record
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import SplitInput

    ref = str(build_tracker(project).create_ticket(title="the list", body=BODY)).lstrip("#")
    assert requester_record.record_opened(project, ref, requester=ANA, conversation=ANAS)
    monkeypatch.setattr(acts, "_pf_emit", lambda *a, **kw: None)
    children = [{"title": f"part {n}", "objective": "o", "acceptance_criteria": ["c"]}
                for n in (1, 2)]

    acts._do_split(SplitInput(project=project.name, issue=ref, children=children,
                              reasons="too large"))

    refs = [str(int(ref) + 1), str(int(ref) + 2)]
    found = [requester_record.read(project, r) for r in refs]
    assert [f and (f.requester, f.conversation) for f in found] == [(ANA, ANAS)] * 2, found


def test_a_card_the_tech_lead_writes_for_a_person_records_the_person(project, tmp_path):
    from beeverforge.product.role import IssueDraft
    from beeverforge.roles import product_tools
    module = _pen(project, tmp_path)
    draft = IssueDraft(title="Export the monthly report", objective="the monthly report",
                       acceptance_criteria=["it exports"])

    filed = product_tools.file_cards(project, module, [(draft, "")],
                                     product_tools._NoRequirement(), by="techlead",
                                     requester=ANA, conversation=ANAS)

    [card] = filed.cards
    assert card.ok, card
    assert _record(project, card.on).data["requester"] == ANA


def test_the_typed_route_declares_the_statuses_it_refuses_with():
    from beeverforge.api.app import app

    route = app.openapi()["paths"]["/api/v1/card/{project}/{issue}/requester"]["get"]

    assert {"404", "503"} <= set(route["responses"])


def test_a_requirements_cards_filed_by_a_session_record_the_conversation(project, tmp_path):
    from beeverforge.product.corpus import Requirement
    from beeverforge.product.role import IssueDraft
    from beeverforge.roles import product_tools

    requirement = Requirement(number=4, slug="filtro", path="0004-filtro.md", title="Filtro",
                              status="accepted")
    draft = IssueDraft(title="the filter", objective="filter the list", cites=4,
                       acceptance_criteria=["it filters"])

    filed = product_tools.file_cards(project, _pen(project, tmp_path), [(draft, "")], requirement,
                                     by="techlead", requester=ANA, conversation=ANAS)

    [card] = filed.cards
    assert card.ok, card
    data = _record(project, card.on).data
    assert (data["requester"], data["conversation"]) == (ANA, ANAS)
