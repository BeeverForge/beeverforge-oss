"""The product owner opens a card as the person described it — #33's first verb at the frontier.

THE FRONTIER IS THREE VERBS: create a ticket, reorder the backlog, move to `To Do` — and stop.
`promote` existed; `file_defect` created a card for ONE shape (a broken promise citing the
requirement it violates); `breakdown` filed work from a matched gesture. There was no *"describe it
to me and I will open it"*. This is that verb, end to end: the model marks the message
(`[[TICKET: <title>]]`), the channel stages a `ticket` draft and asks, a yes opens it through
`ProductModule.file_ticket`, and the reply carries the URL — which is what #33 asks of every one
of the three.

THE FIXTURES ARE THE EXISTING ONES. The channel is driven through `pc.handle` with the same
boundary fake `test_confirmation_by_click.py` uses; the module is built the way
`test_card_maintenance.py` builds it, with a tracker and a board recording what was asked of them.
Nothing between the seams is faked.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.actions import catalog
from beeverforge.actions.base import PRODUCT, Actor
from beeverforge.product import confirm as confirm_module
from beeverforge.product.authoring import ticket_body
from beeverforge.product.config import ProductLink
from beeverforge.product.loader import ProductContext
from beeverforge.product.module import ProductModule
from beeverforge.product.voice import ticket_filed
from tests.test_card_maintenance import COMMIT, DOCS, REQUIREMENTS_DIR, _corpus, _Harness
from tests.test_card_maintenance import _project as _module_project
from tests.test_confirmation_by_click import ADMIN, _project

ROOT = Path(__file__).resolve().parents[1]


class _World:
    """The boundary fake `test_confirmation_by_click.py` uses, plus the one verb under test."""

    def __init__(self, *, title: str = "Exportar CSV", says: str = "Certo, abro um card."):
        self.title, self.says = title, says
        self.filed: list[dict] = []

    def settle_acceptance(self, text):
        return None

    def close_decisions_answered(self, *, channel=""):
        return 0

    def confirmed(self, reply, *, proposal):
        return "neither"

    def context(self):
        return SimpleNamespace(available=True, reason="")

    def answer(self, question, *, context="", conversation="", **_):
        return SimpleNamespace(ok=True, is_ticket=True, ticket_title=self.title,
                               is_defect=False, is_request=False, decisions=[], gesture="",
                               text=self.says, violates=None)

    def file_ticket(self, **kw):
        self.filed.append(kw)
        return SimpleNamespace(ok=True, ref="#77", url="https://forge/x/77", detail="",
                               existed=False)


def test_the_ticket_kind_is_registered_beside_the_others():
    assert confirm_module._EXECUTORS["ticket"] is confirm_module._confirm_ticket
    assert "defect" in confirm_module._EXECUTORS  # the sibling it mirrors


def test_a_module_that_could_not_open_it_answers_with_its_own_sentence():
    class _Broken:
        def file_ticket(self, **kw):
            return SimpleNamespace(ok=False, ref="", url="", detail="não consegui abrir o cartão "
                                   "agora.", existed=False)

    reply = confirm_module._confirm_ticket(
        _project(), {"title": "X", "described": "y"}, module=_Broken(), user=ADMIN, lang="pt-BR")

    assert "não consegui" in reply


# ── the module: the pen ─────────────────────────────────────────────────────────────────────────

class _Tracker:
    def __init__(self, *, existing: str | None = None, breaks: bool = False):
        self.existing, self.breaks = existing, breaks
        self.created: list[tuple[str, str]] = []

    def find_ticket(self, *, title: str):
        return self.existing

    def create_ticket(self, *, title: str, body: str) -> str:
        if self.breaks:
            raise RuntimeError("forge down")
        self.created.append((title, body))
        return "#700"

    def ticket_url(self, ref: str) -> str:
        return f"https://forge/a/b/issues/{ref.lstrip('#')}"

    def get_ticket(self, ref: str):
        """The card just written, as its door reads it before it files it (ADR-0055, #414)."""
        from types import SimpleNamespace

        return SimpleNamespace(title="Exportar CSV", state="open", raw="")


class _Board:
    def __init__(self, *, refuses: bool = False):
        self.refuses = refuses
        self.placed: list[tuple[str, str]] = []

    def add_item(self, *, issue_url):
        return True

    def set_column(self, *, issue, issue_url, name):
        if self.refuses:
            return False
        self.placed.append((issue, name))
        return True


def _module(tmp_path, tracker: _Tracker) -> ProductModule:
    ctx = ProductContext(link=ProductLink(active=True, docs_repo=DOCS, kind="ok", reason="fine"),
                         corpus=_corpus(), docs_path=str(tmp_path), docs_commit=COMMIT,
                         requirements_dir=REQUIREMENTS_DIR)
    # a Portuguese project, like the fixtures: the card and the replies follow its language (#429)
    project = _module_project().model_copy(update={"language": "pt-BR"})
    return ProductModule(project, context=ctx, agent=_Harness("{}"), tracker=tracker)


def test_the_module_opens_the_card_as_described_places_it_and_answers_with_the_url(tmp_path):
    tracker, board = _Tracker(), _Board()

    result = _module(tmp_path, tracker).file_ticket(
        title="Exportar CSV.", described="o relatório mensal em CSV, com totais",
        reported_by="<@U1>", source="#produto", tracker=tracker, board=board)

    assert result.ok and result.ref == "#700"
    assert result.url == "https://forge/a/b/issues/700"
    [(title, body)] = tracker.created
    assert title == "Exportar CSV"                      # the trailing dot is not a title
    assert "sem requisito por trás" in body and "o relatório mensal em CSV" in body
    assert "<@U1>" in body and "#produto" in body
    assert "REQ-" not in body, "a card nobody argued into a requirement must not pretend to cite one"
    assert board.placed == [("700", "Backlog")]   # a board that names nothing: the platform's word


def test_the_same_title_twice_is_one_card_and_the_reply_says_so(tmp_path):
    tracker = _Tracker(existing="#42")

    result = _module(tmp_path, tracker).file_ticket(
        title="Exportar CSV", described="x", reported_by="<@U1>", tracker=tracker, board=_Board())

    assert result.ok and result.existed and result.ref == "#42"
    assert result.url.endswith("/42")
    assert tracker.created == []


def test_an_empty_title_opens_nothing(tmp_path):
    tracker = _Tracker()

    result = _module(tmp_path, tracker).file_ticket(
        title="   ", described="x", reported_by="<@U1>", tracker=tracker, board=_Board())

    assert not result.ok and "título" in result.detail
    assert tracker.created == []


def test_a_forge_that_is_down_costs_the_card_and_never_the_listener(tmp_path):
    tracker = _Tracker(breaks=True)

    result = _module(tmp_path, tracker).file_ticket(
        title="X", described="y", reported_by="<@U1>", tracker=tracker, board=_Board())

    assert not result.ok and "não consegui abrir" in result.detail


def test_a_board_that_refuses_the_placement_is_said_out_loud(tmp_path, caplog):
    """A card with no column is invisible to the queue for ever while the reply said "opened".
    `False` from the board is the placement not happening (ADR-0030)."""
    tracker, board = _Tracker(), _Board(refuses=True)

    with caplog.at_level("WARNING"):
        result = _module(tmp_path, tracker).file_ticket(
            title="X", described="y", reported_by="<@U1>", tracker=tracker, board=board)

    assert result.ok and "posicion" in result.detail
    assert "BEEVERFORGE_PRODUCT_TICKET_NOT_PLACED" in caplog.text


# ── the action row: the same verb from the panel and the API ──────────────────────────────────

def _actor() -> Actor:
    return Actor(id="ana", display="Ana", via="panel", admin=True, scopes=frozenset({PRODUCT}))


@pytest.mark.asyncio
async def test_the_row_refuses_without_yes_and_opens_with_it(monkeypatch):
    world = _World()
    monkeypatch.setattr(catalog, "_product_module",
                        lambda project, by: (world, SimpleNamespace(name=project), None))

    refused = await catalog._product_file_ticket(project="books", title="Exportar CSV",
                                                 body="o relatório", by=_actor())
    assert not refused.ok and "yes" in refused.message and world.filed == []

    opened = await catalog._product_file_ticket(project="books", title="Exportar CSV",
                                                body="o relatório", by=_actor(), yes=True)
    assert opened.ok and opened.data["url"] == "https://forge/x/77"
    [call] = world.filed
    assert (call["title"], call["described"], call["reported_by"]) == ("Exportar CSV",
                                                                       "o relatório", "ana")


@pytest.mark.asyncio
async def test_the_row_refuses_an_empty_title(monkeypatch):
    world = _World()
    monkeypatch.setattr(catalog, "_product_module",
                        lambda project, by: (world, SimpleNamespace(name=project), None))

    outcome = await catalog._product_file_ticket(project="books", title=" ", by=_actor(), yes=True)

    assert not outcome.ok and world.filed == []


def test_the_row_is_declared_in_the_product_area_with_the_title_required():
    src = (ROOT / "beeverforge" / "actions" / "catalog.py").read_text(encoding="utf-8")
    block = src[src.index('name="product_file_ticket"'):][:400]

    assert "scope=PRODUCT" in block
    assert re.search(r'required=\("project", "title"\)', block)
    assert "run=_product_file_ticket" in block


# ── the voice and the body ──────────────────────────────────────────────────────────────────────


def test_the_filed_sentence_carries_the_url_and_is_honest_about_the_backlog():
    text = ticket_filed(ref="#77", url="https://forge/x/77", language="pt-BR")

    assert "https://forge/x/77" in text and "Backlog" in text
    assert "Já existia" in ticket_filed(ref="#77", url="", language="pt-BR", existed=True)
    assert "#77" in ticket_filed(ref="#77", url="", language="en")


def test_the_body_says_it_has_no_requirement_behind_it():
    body = ticket_body(language="pt-BR", described="o relatório em CSV", reported_by="<@U1>", source="#produto",
                      docs_repo="a/docs")

    assert "sem requisito por trás" in body
    assert "o relatório em CSV" in body and "<@U1>" in body and "#produto" in body
    assert "a/docs" in body
    assert "REQ-" not in body
