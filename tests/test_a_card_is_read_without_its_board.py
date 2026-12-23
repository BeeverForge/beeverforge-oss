"""One card is read without its board, and its thread is fetched in pages (#66).

WHAT WAS MISSING. The only read of a card was the board's: `GET /api/board/{project}?card=` answered
the whole board, its columns and every open card, and inlined every comment of the card's thread.
A screen that needed one card paid for all of it, and a card with a long thread grew the answer
without bound. A project that runs on tickets alone (`build_board` answers `None`) could not read a
card at all: the board read answered `{"board": false, "card": null}` before it looked at the
tracker.

THE RULES THIS FILE HOLDS, over the app's own routes and a real local tracker:

  · `GET /api/v1/cards/{project}/{ref}` answers the detail the board's drawer reads — `ref`,
    `readable`, `state`, `title`, `body`, `opened_by_product` and the card's controls — and no part
    of the board or another card;
  · the answer carries how many comments the card has and never inlines them; a card with a long
    thread answers within a fixed size, and `.../comments?cursor=&limit=` pages the thread;
  · a project with no board reads its card from the tracker;
  · the reference is cleaned as the action layer cleans it, so `#12`, ` 12 ` and `12` are one card;
  · the authorization is the board read's: a product credential reads the cards of a project with a
    product role, and is refused a project without one exactly as it is for the board;
  · the contract's routes table and prose name the read and the paged thread.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    """A registered local project on the local board and tracker, with the door open."""
    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS",
                "BEEVERFORGE_BOARD_TOKEN", "BEEVERFORGE_BOARD_TOKENS",
                "BEEVERFORGE_IDENTITY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path),
                         tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    from beeverforge.api.app import app

    return TestClient(app)


def _tracker(name: str = "acme"):
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.registry import ProjectRegistry

    return build_tracker(ProjectRegistry().get(name))


# ── the card's own read ─────────────────────────────────────────────────────────────────────────

def test_the_card_read_answers_the_drawers_detail_and_no_board(deployment):
    tracker = _tracker()
    body = "## Objective\nShow the queue\n"
    ref = tracker.create_ticket(title="Render the board", body=body)
    from beeverforge.adapters.board import build_board
    from beeverforge.registry import ProjectRegistry

    build_board(ProjectRegistry().get("acme")).set_column(issue=ref, issue_url="",
                                                         name="In progress")

    got = deployment.get("/api/v1/cards/acme/1")

    assert got.status_code == 200, got.text
    card = got.json()
    assert {"ref", "readable", "state", "title", "body", "opened_by_product",
            "started", "finished", "removes", "open", "words"} <= set(card), card
    assert card["ref"] == "1" and card["readable"] is True and card["state"] == "open"
    assert card["title"] == "Render the board" and card["body"] == body
    assert card["opened_by_product"] == ""
    assert card["started"] is True and card["finished"] is False
    assert card["comments_count"] == 0 and "comments" not in card
    for not_here in ("board", "columns", "cards", "column_keys", "pickup_column", "pr"):
        assert not_here not in card, f"the card read carries the board's {not_here}: {card}"

    # the same drawer detail the board read gives for the one card a person opened
    drawer = deployment.get("/api/board/acme?card=1").json()["card"]
    for key in ("ref", "readable", "state", "title", "body", "opened_by_product",
                "started", "finished", "removes", "open", "words"):
        assert card[key] == drawer[key], key


def test_an_unknown_card_is_an_unreadable_answer_not_a_500(deployment):
    got = deployment.get("/api/v1/cards/acme/404")

    assert got.status_code == 200, got.text
    card = got.json()
    assert card["readable"] is False and card["ref"] == "404"
    assert card["comments_count"] is None


# ── the thread: counted, never inlined, paged ───────────────────────────────────────────────────

def test_a_card_with_a_long_thread_answers_within_a_fixed_size(deployment):
    tracker = _tracker()
    ref = tracker.create_ticket(title="A long thread", body="short body")
    for n in range(400):
        tracker.say(ref, f"comment-{n} " + ("x" * 200), author="ana")

    got = deployment.get("/api/v1/cards/acme/1")

    assert got.status_code == 200, got.text
    card = got.json()
    assert card["readable"] is True and card["title"] == "A long thread"
    assert card["comments_count"] == 400
    assert len(got.content) < 4096, (
        f"one card's answer is {len(got.content)} bytes with 400 comments — the thread is inlined")
    assert "comment-399" not in got.text and "comment-0" not in got.text


def test_the_thread_is_read_in_pages_through_the_same_clean_reference(deployment):
    tracker = _tracker()
    ref = tracker.create_ticket(title="A long thread", body="short body")
    for n in range(120):
        tracker.say(ref, f"comment-{n}", author="ana")

    seen: list[str] = []
    cursor = ""
    pages = 0
    while True:
        at = "/api/v1/cards/acme/1/comments" + (f"?cursor={cursor}" if cursor else "")
        got = deployment.get(at)
        assert got.status_code == 200, got.text
        page = got.json()
        assert page["readable"] is True and page["total"] == 120
        assert page["ref"] == "1"
        assert len(page["comments"]) <= 50, page
        seen += [c["body"] for c in page["comments"]]
        pages += 1
        cursor = page["next_cursor"]
        if not cursor:
            break
        assert pages < 10, "paging never reached the end"
    assert pages == 3, pages
    assert seen == [f"comment-{n}" for n in range(120)]


def test_a_cursor_this_read_did_not_give_is_a_400(deployment):
    tracker = _tracker()
    tracker.create_ticket(title="one", body="")

    for query in ("cursor=not-a-number", "cursor=%C2%B2", "cursor=" + "9" * 5000, "limit=0"):
        got = deployment.get(f"/api/v1/cards/acme/1/comments?{query}")
        assert got.status_code == 400, (query, got.status_code, got.text)
        assert "detail" in got.json()


def test_a_cursor_beyond_the_thread_is_a_400(deployment):
    tracker = _tracker()
    ref = tracker.create_ticket(title="two comments", body="")
    tracker.say(ref, "one", author="ana")
    tracker.say(ref, "two", author="ana")

    assert deployment.get("/api/v1/cards/acme/1/comments?cursor=1").status_code == 200
    for cursor in ("0", "2", "999"):
        got = deployment.get(f"/api/v1/cards/acme/1/comments?cursor={cursor}")
        assert got.status_code == 400, (cursor, got.status_code, got.text)
        assert "detail" in got.json()


def test_a_thread_that_could_not_be_read_keeps_its_three_answers(deployment, monkeypatch):
    tracker = _tracker()
    tracker.create_ticket(title="one", body="")
    monkeypatch.setattr("beeverforge.adapters.tracker.local.LocalTracker.comments",
                        lambda self, ref, limit=0: None)

    card = deployment.get("/api/v1/cards/acme/1").json()
    page = deployment.get("/api/v1/cards/acme/1/comments").json()

    assert card["readable"] is True and card["comments_count"] is None
    assert page["readable"] is True and page["comments"] is None and page["total"] is None


def test_a_thread_read_that_raised_is_unreadable_not_a_500(deployment, monkeypatch):
    tracker = _tracker()
    tracker.create_ticket(title="one", body="")

    def _raised(self, ref, limit=0):
        raise RuntimeError("the tracker did not answer")

    monkeypatch.setattr("beeverforge.adapters.tracker.local.LocalTracker.comments", _raised)

    card = deployment.get("/api/v1/cards/acme/1")
    page = deployment.get("/api/v1/cards/acme/1/comments")

    assert card.status_code == 200, card.text
    assert page.status_code == 200, page.text
    assert card.json()["readable"] is True and card.json()["comments_count"] is None
    assert page.json()["readable"] is True and page.json()["comments"] is None
    assert page.json()["total"] is None


# ── a project on tickets alone ──────────────────────────────────────────────────────────────────

def test_a_boardless_project_reads_its_card(deployment, monkeypatch):
    tracker = _tracker()
    tracker.create_ticket(title="No board here", body="## Objective\nTickets only\n")
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda *a, **kw: None)

    got = deployment.get("/api/v1/cards/acme/1")

    assert got.status_code == 200, got.text
    card = got.json()
    assert card["readable"] is True and card["title"] == "No board here"
    assert card["body"] == "## Objective\nTickets only\n"
    assert card["started"] is False and card["finished"] is False

    # the board read still says there is no board, as it always did
    board = deployment.get("/api/board/acme").json()
    assert board["board"] is False and board["cards"] is None and board["card"] is None


# ── one reference, cleaned as the action layer cleans it ────────────────────────────────────────

@pytest.mark.parametrize("spelt", ["%2312", "%2012%20", "12"])
def test_a_reference_spelt_three_ways_reads_one_card(deployment, spelt):
    tracker = _tracker()
    for n in range(12):
        tracker.create_ticket(title=f"card {n + 1}", body="")

    got = deployment.get(f"/api/v1/cards/acme/{spelt}")

    assert got.status_code == 200, got.text
    card = got.json()
    assert card["ref"] == "12" and card["title"] == "card 12" and card["readable"] is True


def test_a_reference_that_is_not_a_ref_is_a_400(deployment):
    _tracker().create_ticket(title="one", body="")

    got = deployment.get("/api/v1/cards/acme/bad%20ref")

    assert got.status_code == 400, got.text
    assert "not a ticket reference" in got.json()["detail"]


# ── a card of another repository, and a card of another product ─────────────────────────────────

class _Asked:
    """A tracker on which every card exists, as a hosted one answers whatever its token reaches."""

    repo = "acme/api"

    def __init__(self):
        self.refs: list[str] = []

    def get_ticket(self, ref):
        from beeverforge.contracts.ticket import Ticket

        self.refs.append(ref)
        return Ticket(id=ref, title=f"card {ref}", objective="", raw="its text")

    def comments(self, ref, *, limit=0):
        return []


class _Board:
    def __init__(self, placed, holds=None):
        self.placed = placed
        if holds is not None:
            self.holds = holds

    def columns(self):
        return self.placed


@pytest.fixture
def several(deployment, monkeypatch):
    """`acme`, whose product declares `acme/web` beside its own `acme/api`: `(client, tracker,
    board)`, the board one the test replaces."""
    from beeverforge.runtime import card_repo

    tracker, at = _Asked(), {"board": _Board({"7": "To do", "acme/legacy#4": "Done"})}
    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                        lambda *a, **kw: tracker)
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda *a, **kw: at["board"])
    monkeypatch.setattr(card_repo, "declares", lambda project, repo: repo == "acme/web")
    return deployment, tracker, at


@pytest.mark.parametrize("ref", ["acme/web#3", "acme/legacy#4", "7"])
def test_a_card_of_the_product_is_read_whatever_repository_it_is_in(several, ref):
    """`acme/web` is a repository the product declares; `acme/legacy#4` is a card on its board."""
    from urllib.parse import quote

    client, tracker, _at = several
    at = f"/api/v1/cards/acme/{quote(ref, safe='')}"

    assert client.get(at).json()["title"] == f"card {ref}"
    thread = client.get(f"{at}/comments")
    assert thread.status_code == 200 and thread.json()["comments"] == [], thread.text
    assert set(tracker.refs) == {ref}


@pytest.mark.parametrize("ref, inside", [
    ("other/product#1", None), ("8", False), ("9", "unreadable")])
def test_a_card_that_is_not_the_projects_is_never_asked_of_the_tracker(several, ref, inside):
    """One of a repository the product does not declare, one outside the project's slice of a
    shared tracker, and one the board could not say it of."""
    from urllib.parse import quote

    client, tracker, at = several
    if inside is not None:
        at["board"] = _Board({}, holds=lambda _ref: None if inside == "unreadable" else inside)
    path = f"/api/v1/cards/acme/{quote(ref, safe='')}"

    card, thread = client.get(path), client.get(f"{path}/comments")

    assert (card.status_code, thread.status_code) == (200, 200), (card.text, thread.text)
    assert card.json() == {"ref": ref, "readable": False, "title": "", "body": "",
                           "comments_count": None}
    assert thread.json()["readable"] is False and thread.json()["comments"] is None
    assert tracker.refs == [], "another product's card was read"


# ── the same authorization as the board read ───────────────────────────────────────────────────

@pytest.fixture
def gated(tmp_path, monkeypatch):
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", "op-secret:rob:Rob")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKENS", "ba-secret:bia:Bia")
    monkeypatch.setenv("BEEVERFORGE_BOARD_TOKENS", "bd-secret:leo:Leo")
    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PRODUCT_TOKEN",
                "BEEVERFORGE_BOARD_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    registry = ProjectRegistry()
    for name, product in (("acme", ProductConfig(docs_repo="acme/docs")), ("solo", None)):
        registry.add(Project(name=name, repo_path=str(tmp_path / name), product=product,
                             tracker=ProviderRef(kind="local", repo=name, options={})))
        LocalBoardSetup().create(project=registry.get(name), owner="", title=name, token=None)
        _tracker(name).create_ticket(title="one", body="")
    from beeverforge.api.app import app

    return TestClient(app)


ANALYST = {"authorization": "Bearer ba-secret"}
BOARD = {"authorization": "Bearer bd-secret"}
REFUSED_THE_FLOOR = "this credential is scoped to product and that is part of the floor."


def test_a_product_credential_reads_the_cards_of_a_project_with_a_product_role(gated):
    for path in ("/api/v1/cards/acme/1", "/api/v1/cards/acme/1/comments"):
        got = gated.get(path, headers=ANALYST)
        assert got.status_code == 200, (path, got.text)
        assert got.json()["readable"] is True
    # a reference with its repository is let in by the same rule, and then asked whose card it is
    for path in ("/api/v1/cards/acme/other%2Fapp%231", "/api/v1/cards/acme/other%2Fapp%231/comments"):
        got = gated.get(path, headers=ANALYST)
        assert got.status_code == 200 and got.json()["readable"] is False, (path, got.text)


def test_the_product_owner_is_refused_the_cards_of_a_project_without_a_product_role(gated):
    for path in ("/api/v1/cards/solo/1", "/api/v1/cards/solo/1/comments",
                 "/api/v1/cards/solo/acme%2Facme%231", "/api/v1/cards/acme/1/other/route",
                 "/api/v1/cards/nobody/1"):
        got = gated.get(path, headers=ANALYST)
        assert got.status_code == 403 and got.json()["detail"] == REFUSED_THE_FLOOR, (
            path, got.status_code, got.text)


def test_a_floor_credential_and_no_credential_behave_as_on_the_board(gated):
    assert gated.get("/api/v1/cards/solo/1", headers=BOARD).status_code == 200
    assert gated.get("/api/v1/cards/acme/1").status_code == 401
    # the board answers the same for the same credentials
    assert gated.get("/api/board/solo", headers=ANALYST).status_code == 403
    assert gated.get("/api/board/solo", headers=BOARD).status_code == 200
    assert gated.get("/api/board/acme").status_code == 401


# ── the contract ────────────────────────────────────────────────────────────────────────────────

def _contract() -> str:
    return (ROOT / "docs" / "reference" / "the-front-end-api.md").read_text(encoding="utf-8")


def test_the_contract_names_the_card_read_and_its_paged_thread():
    text = _contract()
    routes = text.split("<!-- routes:start -->")[1].split("<!-- routes:end -->")[0]
    assert "`/api/v1/cards/{project}/{ref}`" in routes
    assert "`/api/v1/cards/{project}/{ref}/comments`" in routes
    said = " ".join(text.split())
    assert "comments_count" in said and "cursor" in said, (
        "the reference does not say the card answer counts the comments and the thread is paged")
    assert "tickets alone" in said or "no board" in said, (
        "the reference does not say a project with no board reads its card")
