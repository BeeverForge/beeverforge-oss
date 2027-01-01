"""The list of requirements waits on two forges, the documents' and the board's, and neither read
waits for the other."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

import asyncio
import threading

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.product.module import ProductModule
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401


def test_the_documents_and_the_board_are_each_asked_while_the_other_is_still_out(session,
                                                                                monkeypatch):
    documents, board = threading.Event(), threading.Event()
    met: dict[str, bool] = {}
    real_context, real_read = ProductModule.context, catalog._read_for_the_list

    def context(module, *a, **kw):
        if "documents" not in met:
            documents.set()
            met["documents"] = board.wait(timeout=5)     # a bound, reached only in sequence
        return real_context(module, *a, **kw)

    def read(module):
        board.set()
        met["board"] = documents.wait(timeout=5)
        return real_read(module)

    monkeypatch.setattr(ProductModule, "context", context)
    monkeypatch.setattr(catalog, "_read_for_the_list", read)

    out = asyncio.run(actions.perform(
        "product_requirements", project="acme",
        by=Actor(id=ADMIN, via="panel", scopes=frozenset({actions.PRODUCT}), admin=True)))

    assert out.ok, out.message
    assert met == {"documents": True, "board": True}
