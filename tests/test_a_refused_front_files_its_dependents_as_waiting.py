# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace


class _Tracker:
    """Numbers each card it creates, and keeps the body it was created with."""

    def __init__(self):
        self.filed: list[tuple[str, str]] = []

    @property
    def created(self) -> list[str]:
        return [title for title, _ in self.filed]

    def body_of(self, title: str) -> str:
        return next(body for t, body in self.filed if t == title)

    def find_ticket(self, *, title: str):
        return None

    def create_ticket(self, *, title: str, body: str, **_kw) -> str:
        self.filed.append((title, body))
        return f"#{1000000 + len(self.filed)}"

    def ticket_url(self, ref: str) -> str:
        return f"https://forge/a/b/issues/{ref.lstrip('#')}"

    def get_ticket(self, ref: str):
        return SimpleNamespace(title="", state="open", raw="")


def _requirement():
    return SimpleNamespace(number=66, title="Delivered versions", body="b", asked_by="",
                           path="0066.md", is_live=True, is_promise=True, came_from_the_code=False)


def _module(tmp_path, monkeypatch, tracker, fronts, *, read_board=None):
    from beeverforge.product import module as module_
    from tests.test_the_product_owner_opens_a_card_as_described import _module as made

    mod = made(tmp_path, tracker)
    mod.project = mod.project.model_copy(update={"language": "en"})
    requirement = _requirement()
    drafts = SimpleNamespace(ok=True, issues=list(fronts))
    monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(issues_for=lambda **kw: drafts))
    monkeypatch.setattr(mod, "_workspace", lambda: (None, None))
    monkeypatch.setattr(mod, "_read_board", read_board or (lambda **k: ([], "")))
    monkeypatch.setattr(mod, "context", lambda **k: SimpleNamespace(
        available=True, docs_path=str(tmp_path), link=SimpleNamespace(docs_repo="a/docs"),
        corpus=SimpleNamespace(by_number=lambda n: requirement), docs_commit="",
        requirements_dir="requirements"))
    monkeypatch.setattr(mod, "_open_delivery", lambda *a, **k: None)
    monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)
    return mod, requirement
