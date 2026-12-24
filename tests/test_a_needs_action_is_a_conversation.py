# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.actions import catalog
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.memory import transcript
from beeverforge.product import action_sessions as sessions
from beeverforge.product import shared
from beeverforge.product.key import product_key
from tests.test_the_tech_lead_asks_the_po_first import _Role, _World

ANA, CARLA, BOSS = "person:ana", "person:carla", "boss"


def _project(**over):
    base = dict(name="acme", repo_path="/t", language="en", people={"mara": ANA},
                tracker=ProviderRef(kind="github", repo="a/b"),
                forge=ProviderRef(kind="github", repo="a/b"),
                product=ProductConfig(docs_repo="acme/docs", agent_name="Clara", admins=[BOSS]))
    base.update(over)
    return Project(**base)


@pytest.fixture
def world(tmp_path, monkeypatch, a_remote_that_never_answers):
    """The Tech Lead's asks on a real SQLite store, a real registry of conversations, the project's
    people (`mara` on the tracker is `person:ana` in the product area) and a fake product role
    that finds nothing in the record. The project's documentation repository is never stood up:
    after a write, the requirements publication reads it (`a_remote_that_never_answers`)."""
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)
    monkeypatch.setattr(sessions, "ask_the_model", _echo_model)
    w = _World(monkeypatch, role=_Role("The record does not say."))
    w.project = _project()
    w.project.__dict__["tracker"] = w.project.tracker
    monkeypatch.setattr(catalog, "_product_module",
                        lambda name, **_k: (object(), w.project, None))
    return w


def _echo_model(project, module, prompt):
    """The model that composes the answer, standing in: the person has settled the point and the
    answer is their own latest words, in both languages."""
    import json
    import re

    said = re.search(r"^Latest message: (.*)$", prompt, re.MULTILINE).group(1)
    return json.dumps({"settled": True, "record": said, "person": said})


def _items(w):
    return [i for i in shared.listed(product_key(w.project)) if i.kind == "action"]


def _lines(w, thread):
    rows, _ = transcript.rows(w.project, limit=100)
    return sorted((r for r in rows if r.get("ticket") == thread), key=lambda r: r["ts"])


class _Module:
    """The product module as the confirmation and the sweep reach it: the decision it records, the
    tracker it hands, and the one write the confirmation performs."""

    calls: list = []

    def __init__(self, project, *, via="api", tracker=None, filed=None):
        self.project, self.tracker, self.filed = project, tracker, filed or []

    def record_answer(self, **kw):
        type(self).calls.append(kw)
        return SimpleNamespace(ok=True, existed=False, detail="")

    def _tracker(self):
        return self.tracker

    def context(self, refresh=False):
        """The corpus as it reads after the answer: the requirement's document leaves nothing
        open, so the answer settles its gate conversation."""
        left_nothing_open = SimpleNamespace(body="")
        return SimpleNamespace(corpus=SimpleNamespace(by_number=lambda n: left_nothing_open))

    def answer_the_tech_lead(self, entry, *, by):
        return sessions.give_answer(self.project, self, entry, by=by)


@pytest.fixture
def module(world, monkeypatch):
    import beeverforge.product.module as product

    _Module.calls = []
    monkeypatch.setattr(product, "ProductModule", _Module)
    return _Module(world.project, tracker=world.tracker)


def _exchange(world, text, *, thread, attachments=()):
    from beeverforge.product.staging import key_for

    return SimpleNamespace(
        project=world.project, thread=thread, text=text, user=ANA, lang="en", seen=1, source="",
        channel="", key=key_for(thread, ANA), message=SimpleNamespace(attachments=attachments))


def _stage(world, text, thread, **kw):
    from beeverforge.product import engine

    ex = _exchange(world, text, thread=thread, **kw)
    return ex, engine._offer_the_answer(ex, SimpleNamespace(text="Thanks, that is clear."))
