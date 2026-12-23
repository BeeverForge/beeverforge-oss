# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
from types import SimpleNamespace

from beeverforge.contracts import AgentRunResult


def _requirement():
    from tests.test_card_maintenance import _corpus

    return _corpus().by_number(6)


REQUIREMENT = _requirement()


class _Harness:
    """A model that answers every question with `answer`, recording what it was asked."""

    def __init__(self, name: str, answer: str = "{}") -> None:
        self.name, self.answer, self.prompts = name, answer, []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=self.answer)


def _issues(*fronts: dict) -> str:
    return json.dumps({"issues": list(fronts)})


def _front(title: str, **kw) -> dict:
    return {"title": title, "objective": "Quem pede o relatório o recebe em CSV.",
            "acceptance_criteria": ["O CSV traz uma linha por lançamento do mês"],
            "proves_with": ["gate:test"], **kw}


class _Tracker:
    def __init__(self) -> None:
        self.filed: list[tuple[str, str, str]] = []
        self.bodies: dict[str, str] = {}

    @property
    def created(self) -> list[str]:
        return [title for _ref, title, _body in self.filed]

    def find_ticket(self, *, title: str):
        return None

    def create_ticket(self, *, title: str, body: str, **_kw) -> str:
        ref = f"#{700 + len(self.filed) + 1}"
        self.filed.append((ref, title, body))
        self.bodies[ref] = body
        return ref

    def update_body(self, ref: str, body: str) -> None:
        self.bodies[ref] = body

    def get_ticket(self, ref: str):
        return SimpleNamespace(title="", state="open", raw=self.bodies.get(ref, ""),
                               number=ref.lstrip("#"))

    def ticket_url(self, ref: str) -> str:
        return f"https://forge/a/b/issues/{ref.lstrip('#')}"


def _module(tmp_path, monkeypatch, *, product: _Harness, techlead: _Harness | None = None,
            project=None, tracker=None):
    """A real `ProductModule` over two fake models: what is handed, what is asked of each."""
    from beeverforge.product import module as module_
    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext
    from beeverforge.product.module import ProductModule
    from tests.test_card_maintenance import COMMIT, DOCS, REQUIREMENTS_DIR, _corpus
    from tests.test_card_maintenance import _project as _row

    tracker = tracker or _Tracker()
    ctx = ProductContext(link=ProductLink(active=True, docs_repo=DOCS, kind="ok", reason="fine"),
                         corpus=_corpus(), docs_path=str(tmp_path), docs_commit=COMMIT,
                         requirements_dir=REQUIREMENTS_DIR)
    row = (project or _row()).model_copy(update={"language": "pt-BR"})
    mod = ProductModule(row, context=ctx, agent=product, techlead_agent=techlead,
                        tracker=tracker)
    monkeypatch.setattr(mod, "_workspace", lambda: (None, None))
    monkeypatch.setattr(mod, "_read_board", lambda **k: ([], ""))
    monkeypatch.setattr(mod, "_open_delivery", lambda *a, **k: None)
    monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)
    return mod, tracker
