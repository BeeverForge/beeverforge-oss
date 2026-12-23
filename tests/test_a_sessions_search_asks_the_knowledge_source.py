# ruff: noqa: F811
"""A session's search also asks the knowledge source a deployment switched on (ADR-0052 D15): the
classic turn did it for every message, and a session had no way to. Over real HTTP on this machine."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.knowledge_source import registry
from beeverforge.roles import product_tools
from tests.test_the_product_role_reads_beeverforge_knowledge_when_switched_on import (  # noqa: F401
    KIND,
    Reply,
    _no_pause_carried_over,
    _switched_on,
    found,
    hit,
    knowledge,
)
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    git_bed,
    session,
    world,
)
from tests.the_product_role_as_recorded import TOKEN, TOKEN_ENV

ASKED = "how are invoices numbered"


@pytest.fixture
def desk(world, monkeypatch):
    monkeypatch.setattr(registry, "settings_of",
                        lambda project: SimpleNamespace(token_env=TOKEN_ENV, product="billing",
                                                        names_person=False, url="", kind=""))
    return world.session.desk(turn="s1")


def test_what_the_source_holds_comes_with_the_products_own_hits(desk, knowledge, monkeypatch):
    service = knowledge(Reply(events=[("hits", found(hit(1)), 0)]))
    _switched_on(monkeypatch, service)

    said = product_tools.search(desk, ASKED)

    assert "Numbering policy, part 1" in said
    [asked] = service.requests
    assert ASKED in asked["body"].decode() and TOKEN in asked["headers"]["Authorization"]
    assert desk.person not in asked["body"].decode(), "the product did not say to name anybody"


def test_a_source_that_does_not_answer_is_said_and_the_search_goes_on(desk, knowledge, monkeypatch):
    _switched_on(monkeypatch, knowledge(Reply(status=503)))

    said = product_tools.search(desk, ASKED)

    assert "What people said in conversations was not searched" in said
    assert "BeeverForge Knowledge" in said


def test_with_none_switched_on_nothing_is_asked(desk, knowledge, monkeypatch):
    service = knowledge()
    _switched_on(monkeypatch, service, **{KIND: ""})

    product_tools.search(desk, ASKED)

    assert service.requests == []
