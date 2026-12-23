# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import pytest

import beeverforge.memory.store as loop_store
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product.role import ProductAnswer, RequirementDraft, read_answer
from tests.test_the_conversation_is_pinned import ASKS, _Module, _Table
from tests.the_sink_door import SINK_DOOR

ROOM = "C0PROD"


ANA, BIA, CAIO, EDU = "U0ANA", "U0BIA", "U0CAIO", "U0EDU"


LANG, AGENT, PROJECT = "pt-BR", "Nina", "books"


PDF = "preciso exportar o extrato em PDF"


CSV = "preciso importar o extrato em CSV"


@pytest.fixture()
def table(monkeypatch) -> _Table:
    """The characterisation suite's telemetry table: the transcript and the durable staging mirror,
    in memory, behind the production code's own write and read."""
    t = _Table()
    monkeypatch.setattr(SINK_DOOR, lambda *a, **k: t)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind", t.of_kind)
    return t


@pytest.fixture()
def ledger(monkeypatch) -> list:
    """The loop ledger as a list, append-only like the real one."""
    rows: list = []
    monkeypatch.setattr(loop_store, "read", lambda project, **_k: list(rows))
    monkeypatch.setattr(loop_store, "write", lambda project, loops: rows.extend(loops))
    return rows


def _project(*, accept_on_behalf: bool = False, engineers: tuple = ()) -> Project:
    """A room with two admins, a client and an engineer — the product's own default, on purpose:
    the first yes is the requester's unless `accept_on_behalf` says otherwise."""
    return Project(name=PROJECT, repo_path="/t", language=LANG, channel_id="C0OPS",
                   product=ProductConfig(docs_repo="a/b", channel_id=ROOM, admins=[ANA, BIA],
                                         engineers=list(engineers), agent_name=AGENT,
                                         accept_on_behalf=accept_on_behalf))


def _drafted(title: str) -> ProductAnswer:
    return ProductAnswer(ok=True, draft=RequirementDraft(
        title=title, must_be_true=[f"{title.lower()} funciona"]))


class _Room(_Module):
    """Two different requests, two different drafts — the harness's module, drafting by what was
    asked rather than one fixed draft, and remembering who each answer was given to."""

    DRAFTS = {"PDF": _drafted("Exportar em PDF"), "CSV": _drafted("Importar em CSV")}

    def __init__(self, project, **kw) -> None:
        asked = ProductAnswer(ok=True, text="Hoje não fazemos isso.", is_request=True)
        # a dictated fact is the role's to propose (#565): its reading carries the words
        noted = read_answer("Vou anotar.\n[[FATO: o fechamento roda sempre no quinto dia útil]]")
        super().__init__(project, replies={"PDF": asked, "CSV": asked, "backlog": ASKS,
                                           "anota que": noted}, **kw)
        self.speakers: list = []

    def draft(self, request, *, asked_by=""):
        self._record("draft", request=request, asked_by=asked_by)
        return next(d for word, d in self.DRAFTS.items() if word in request)

    def answer(self, question, *, speaker=None, private=False, now="", elsewhere="", **kw):
        # `private` (#267 slice 2), `now` (#335) and `elsewhere` (lot 6: what was said in another
        # conversation, handed apart from this one) are the engine's to hand over and this
        # double's to ignore: the base double predates them, and forwarding them would be
        # keywords it does not declare
        self.speakers.append(speaker)
        return super().answer(question, **kw)
