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
    """`file_issues` over the test's fronts and board; what the decomposition was handed, and
    whether the vet ran under the semaphore, are recorded."""
    from beeverforge.product import module as module_
    from tests.test_the_product_owner_opens_a_card_as_described import _module

    seen = SimpleNamespace(carrying=None, vet_under_lock=[])

    def run(fronts, *, before=(), meanwhile_after=None, meanwhile=(), unreadable_at=(),
            handed=True):
        tracker = _Tracker()
        mod = _module(tmp_path, tracker)
        board = _Board(tracker, before, unreadable_at=unreadable_at)
        requirement = SimpleNamespace(number=66, title="Versões entregues", body="b",
                                      asked_by="", path="0066.md", is_live=True, is_promise=True,
                                      came_from_the_code=False)
        drafts = SimpleNamespace(ok=True, issues=list(fronts))

        def issues_for(*, sandbox, workspace, requirement, sources, carrying=None):
            seen.carrying = carrying
            if meanwhile_after == 0:
                board.meanwhile.extend(meanwhile)   # filed by hand while the breakdown drafts
            return drafts

        def older_issues_for(*, sandbox, workspace, requirement, sources):
            return drafts

        if meanwhile_after:
            tracker.on_create = (lambda n: board.meanwhile.extend(meanwhile)
                                 if n == meanwhile_after else None)
        monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(
            issues_for=issues_for if handed else older_issues_for))
        monkeypatch.setattr(mod, "_workspace", lambda: (None, None))
        monkeypatch.setattr(mod, "_read_board", board.read)
        monkeypatch.setattr(mod, "context", lambda **k: SimpleNamespace(
            available=True, docs_path=str(tmp_path), link=SimpleNamespace(docs_repo="a/docs"),
            corpus=SimpleNamespace(by_number=lambda n: requirement), docs_commit="",
            requirements_dir="requirements"))
        monkeypatch.setattr(mod, "_open_delivery", lambda *a, **k: None)
        monkeypatch.setattr(mod, "_vetter", lambda req, tr: (
            lambda draft: (seen.vet_under_lock.append(semaphore.held_here()), (draft, ""))[1]))
        monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)

        results = mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None)
        return SimpleNamespace(results=results, tracker=tracker, board=board)

    run.seen = seen
    return run
