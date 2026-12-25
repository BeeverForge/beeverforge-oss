# ruff: noqa: F811,F401
"""The turn that tells a piece of news reads the documents and the code as every turn does, and lets
go of them when it ends (#92, ADR-0013). It did not: what it held kept the product's copy of a
source at the commit it had, so for half an hour after each piece of news the next turns read code
the main line had already left."""
from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.roles import news
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    ORDER,
    ROOM,
    _run_order,
    _the_start_check_is_ready,
    card,
    git_bed,
    handed,
    session,
    world,
    writes,
)

HERE = "room:news-lets-go"


@pytest.fixture
def laid(monkeypatch) -> list:
    """The product each piece of news was told from, as it stood when its ground was laid."""
    kept, lay = [], news.lay_the_ground

    def seen(module, *args, **more):
        out = lay(module, *args, **more)
        kept.append((module, Path(module._turn_view), module._turn_view and Path(
            module._turn_view).is_dir()))
        return out

    monkeypatch.setattr(news, "lay_the_ground", seen)
    return kept


def _tell(handed) -> None:
    order = {**ORDER, "said": "the login page is slow", "asked_in": HERE, "channel": HERE}
    _run_order(handed, writes(card("Login: fast")), order=order, conversation=HERE, room=HERE)


def _nothing_is_held(laid) -> None:
    assert laid, "no piece of news was told"
    for module, view, was_there in laid:
        assert was_there and not view.exists(), "the turn's copy of the documents outlived it"
        assert not getattr(module, "_held_views", None), "the sources it read are still held"


def test_the_news_that_was_told_holds_nothing_afterwards(handed, laid):
    _tell(handed)
    _nothing_is_held(laid)


def test_news_the_session_could_not_tell_holds_nothing_either(handed, laid, monkeypatch):
    def breaks(*_a, **_k):
        raise RuntimeError("the harness went away")

    monkeypatch.setattr(news, "ask", breaks)
    _tell(handed)
    _nothing_is_held(laid)
