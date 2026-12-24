# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import semaphore
from beeverforge.product.role import IssueDraft

STORAGE, HISTORY, EXPORT = ("Guardar cada versão entregue", "Mostrar o histórico de versões",
                            "Exportar a lista de clientes")


def _card(ref: str, *, executes: int | None = 66, state: str = "open", title: str = "",
          criterion: str = "o histórico mostra cada versão"):
    body = (f"## Objective\n\nalgo do REQ\n\n## Acceptance criteria\n\n- [ ] {criterion}\n\n"
            + (f"## Source\n\nExecutes REQ-{executes:04d}\n" if executes else ""))
    return SimpleNamespace(number=ref, title=title or f"card {ref}", body=body, state=state,
                           column="Backlog")


class _Board:
    """The client's board as the module reads it: what was on it, plus every card the tracker
    filed (with the body it was filed with), plus whatever a test puts there meanwhile."""

    def __init__(self, tracker, before=(), *, unreadable_at=()):
        self.tracker, self.before, self.meanwhile = tracker, list(before), []
        self.reads, self.under_lock, self.unreadable_at = 0, [], set(unreadable_at)

    def read(self, **_kw):
        self.reads += 1
        self.under_lock.append(semaphore.held_here())
        if self.reads in self.unreadable_at:
            return [], "the forge did not answer"
        filed = [SimpleNamespace(number=ref.lstrip("#"), title=title, body=body, state="open",
                                 column="Backlog")
                 for ref, title, body in self.tracker.filed]
        return [*self.before, *filed, *self.meanwhile], ""


class _Tracker:
    def __init__(self):
        self.filed: list[tuple[str, str, str]] = []
        self.commented: list[str] = []
        self.on_create = None

    @property
    def created(self) -> list[str]:
        return [title for _ref, title, _body in self.filed]

    def find_ticket(self, *, title: str):
        return None

    def create_ticket(self, *, title: str, body: str, **_kw) -> str:
        ref = f"#{1000000 + len(self.filed) + 1}"
        self.filed.append((ref, title, body))
        if self.on_create:
            self.on_create(len(self.filed))
        return ref

    def comment(self, ref, body):
        self.commented.append(ref)

    def ticket_url(self, ref: str) -> str:
        return f"https://forge/a/b/issues/{ref.lstrip('#')}"

    def get_ticket(self, ref: str):
        return SimpleNamespace(title="", state="open", raw="")


def _front(title: str, *, carried_by: str | None = None) -> IssueDraft:
    return IssueDraft(title=title, objective="o", acceptance_criteria=["um critério observável"],
                      cites=66, already_on_board=carried_by)


@pytest.fixture
def breakdown(tmp_path, monkeypatch):
    """The cards of REQ-0066 written over the test's board: through the pen the session's tool
    files them with (`run`), or one of them said to be carried by a card (`run.covered`)."""
    from beeverforge.roles import product_tools
    from tests.test_the_product_owner_opens_a_card_as_described import _module

    requirement = SimpleNamespace(number=66, title="Versões entregues", body="b", asked_by="",
                                  path="0066.md", is_live=True, is_promise=True,
                                  came_from_the_code=False)

    def bed(before):
        tracker = _Tracker()
        mod = _module(tmp_path, tracker)
        board = _Board(tracker, before)
        monkeypatch.setattr(mod, "_tracker", lambda: tracker)
        monkeypatch.setattr(mod, "_read_board", board.read)
        monkeypatch.setattr(mod, "_born_in_the_queue", lambda *a, **k: None)
        monkeypatch.setattr(mod, "context", lambda **k: SimpleNamespace(
            available=True, docs_path=str(tmp_path), link=SimpleNamespace(docs_repo="a/docs"),
            corpus=SimpleNamespace(by_number=lambda n: requirement), docs_commit="",
            requirements_dir="requirements"))
        return mod, tracker, board

    def run(fronts, *, before=()):
        mod, tracker, board = bed(before)
        filed = product_tools.file_cards(mod.project, mod, [(f, "") for f in fronts], requirement,
                                         by="<@U1>", requester="<@U1>", conversation="c")
        return SimpleNamespace(results=[card.made for card in filed.cards], tracker=tracker,
                               board=board)

    def covered(ref: str, *, before=()):
        mod, tracker, board = bed(before)
        mod._board_tickets = board.read()[0]
        mod._reused_card(_front(STORAGE, carried_by=ref), requirement, tracker, {ref})
        return tracker

    run.covered = covered
    return run
