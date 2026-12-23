"""On a project whose product role is a SESSION no function that reads a person's words runs on a
message of theirs, in any conversation (records 0061 and 0066): the role understands, and a tool
takes the act. Every reader of the audit (`word-lists-audit`) is replaced by one that fails the
test, and messages that those readers used to misread are played through the whole turn."""

# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import importlib

import pytest

from beeverforge.product.shared import PREFIX
from tests.a_product_session import Session, git_bed, session  # noqa: F401
from tests.test_a_sessions_reply_is_held_against_what_happened import Scripted, turn

#: Each function that reads what people write, on the classic road, by word lists or patterns.
READERS = {
    "beeverforge.product.staging": ["is_yes", "is_no"],
    "beeverforge.product.intents": ["match_intent", "orders_something", "asks_what_needs"],
    "beeverforge.product.engine": ["reads_only"],
    "beeverforge.product.followup": ["acceptance_verdict", "reads_as_a_reply", "how_it_went"],
    "beeverforge.product.queueing": ["asked_to_queue"],
    "beeverforge.product.action_sessions": ["kind_of"],
    "beeverforge.product.voice": ["claims_a_write"],
    "beeverforge.language.assent": ["asks_to_see_all",
                                    "asserts_assent", "says_it_is_to_do"],
    "beeverforge.product.restated": ["restates", "names_it"],
    "beeverforge.product.consent": ["reads", "plain_yes", "plain_no", "how_it_went",
                                    "order", "forbids"],
    "beeverforge.actions.floor_intents": ["match_floor_intent", "is_affirmation", "doubt_of",
                                          "names_production", "verbs_named"],
}

MESSAGES = [
    "Não vejo problema nenhum, pode registar.", "Vamos começar.", "sim", "no", "yes, but make it 20",
    "Funcionou, mas ainda não testei o resto", "Não funcionou no telemóvel mas no portátil sim",
    "põe o #1 na fila", "fecha o #1", "Já registei o seu pedido.", "mostra tudo",
    "Podes fazer o merge do 87, por favor?",
]
CONVERSATIONS = ["person:ana", "room:0a1b2c3d", "acme", f"{PREFIX}a0123456789ab"]


@pytest.fixture()
def hits(monkeypatch):
    seen: list[str] = []

    def failing(name):
        def read(*_a, **_k):
            seen.append(name)
            raise AssertionError(f"{name} read what a person wrote on a session project")
        return read

    for module, names in READERS.items():
        mod = importlib.import_module(module)
        for name in names:
            assert hasattr(mod, name), f"{module}.{name} is gone: take it out of the audit list"
            monkeypatch.setattr(mod, name, failing(f"{module}.{name}"))
    return seen


@pytest.mark.parametrize("conversation", CONVERSATIONS)
def test_a_message_goes_from_the_door_to_the_reply_through_no_word_reader(session, hits,
                                                                          conversation):
    harness = Scripted(*({"say": "Understood."} for _ in MESSAGES))
    for text in MESSAGES:
        turn(session, harness, text, conversation=conversation)
    assert hits == [], sorted(set(hits))
