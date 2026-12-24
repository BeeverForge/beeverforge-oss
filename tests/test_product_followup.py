"""The product role following through (ADR-0021) — the half she did not have.

Her memory was good where it was designed to be: requirements and domain facts live in git,
versioned and attributed. What she had no record of was what she ASKED. A question put to a person
was fire-and-forget; if nobody answered it was gone, and the requirement it blocked waited for ever
with nobody aware.
"""

from __future__ import annotations

import pytest

from beeverforge.memory.ledger import DELIVERY, QUESTION, open_loop
from beeverforge.product.followup import (
    answered,
    delivered,
    delivered_text,
)
from tests.the_tree_read_once import parsed

# ── asking the right person ─────────────────────────────────────────────────────────────────────


# ── closing by observation ──────────────────────────────────────────────────────────────────────

def test_a_question_closes_when_the_THING_got_fixed_not_when_somebody_replied():
    """The design decision worth defending. Closing on a Slack reply needs conversation history, a
    token scope, and a rule for what counts as an answer — and answers the wrong question. A ticket
    that gained its criteria is resolved whether or not anybody typed back, and a polite reply that
    changed nothing is not an answer at all."""
    waiting = [open_loop(QUESTION, "412", owner="product", about="no-criteria", ts="T1")]
    assert answered(waiting, live_keys=set()) == {(QUESTION, "412", "no-criteria"): "resolved"}


def test_a_question_whose_problem_is_STILL_there_stays_open():
    waiting = [open_loop(QUESTION, "412", owner="product", about="no-criteria", ts="T1")]
    assert answered(waiting, live_keys={"412:no-criteria"}) == {}


# ── the sentence she could never say ────────────────────────────────────────────────────────────

def test_a_delivery_closes_only_when_ALL_of_the_work_is_done():
    """Telling somebody their requirement is done while half of it is open is the fastest way to
    make every future "it's done" worthless."""
    waiting = [open_loop(DELIVERY, "7", owner="product", ts="T1",
                         context={"issues": "500,501"})]
    assert delivered(waiting, closed_issues={"500"}) == {}
    assert delivered(waiting, closed_issues={"500", "501"}) == {(DELIVERY, "7", ""): "delivered"}


def test_a_requirement_that_produced_no_work_opens_no_delivery_loop(monkeypatch):
    """A loop nothing can ever close is a row that sits open for ever and teaches everyone to
    ignore the list. A requirement's promise goes through its cards' doors since #414 — and a
    breakdown that landed no card hands no door anything. A Jira key IS a card since #485
    (`test_a_requirements_delivery_keys_on_the_trackers_refs.py`), so what lands here is nothing,
    and a ref that names no card."""
    from types import SimpleNamespace

    from beeverforge import lifecycle
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.module import ProductModule

    handed: list = []
    monkeypatch.setattr(lifecycle, "transition", lambda *a, **k: handed.append((a, k)))
    fake = SimpleNamespace(project=SimpleNamespace(name="books"))
    ProductModule._open_delivery(fake, SimpleNamespace(number=7),
                                 [WriteResult(ok=False, detail="refused"),
                                  WriteResult(ok=True, ref="#")])
    assert handed == []


@pytest.mark.parametrize("carries", [set(), {"#501"}])
def test_a_promise_no_card_recorded_is_said_lost_once_and_only_then(carries, monkeypatch, caplog):
    """The review of #524: with the record store down mid-filing, every card's door raised and
    each warning said "the requirement's other cards still open its promise", while none did. The
    warning per card says only what it knows; once every door was asked, a promise no card carries
    is said lost, once, as it was before #414."""
    import logging
    from types import SimpleNamespace

    from beeverforge import lifecycle
    from beeverforge.lifecycle import ports
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.module import ProductModule

    def transition(project, ref, event, **_k):
        if ref not in carries:
            raise RuntimeError("the record store is down")
        return SimpleNamespace(refused="", failed=[])

    monkeypatch.setattr(lifecycle, "transition", transition)
    monkeypatch.setattr(ports, "Ports", lambda *a, **k: object())
    fake = SimpleNamespace(project=SimpleNamespace(name="books"),
                           _track_requirement=lambda *a, **k: {"subject": "7"})
    with caplog.at_level(logging.WARNING, logger="beeverforge.product"):
        ProductModule._open_delivery(fake, SimpleNamespace(number=7),
                                     [WriteResult(ok=True, ref="#500"),
                                      WriteResult(ok=True, ref="#501")])

    said = [r.getMessage() for r in caplog.records]
    assert not [s for s in said if "other cards" in s], said
    lost = [s for s in said if "nobody will announce" in s]
    if carries:
        assert lost == [], "a promise a card carries was said lost"
    else:
        assert len(lost) == 1 and "#500, #501" in lost[0], said


def test_a_delivery_is_not_opened_twice_for_one_requirement(monkeypatch):
    """ONE PER SUBJECT, opened by the card's door (`loops.owe`, #414): a requirement's next card,
    or the same breakdown run again, finds its promise owed already."""
    from types import SimpleNamespace

    from beeverforge.lifecycle import loops
    from beeverforge.memory import store as loop_store

    rows = [open_loop(DELIVERY, "7", owner="product", ts="T1", context={"issues": "500"})]
    monkeypatch.setattr(loop_store, "read", lambda project, **_k: list(rows))
    monkeypatch.setattr(loop_store, "write",
                        lambda project, loops_, **_k: rows.extend(loops_) or len(loops_))
    owed = {"subject": "7", "context": {"issues": "500,501"}}
    assert loops.owe(SimpleNamespace(name="books"), "501", owed) == "7 was owed already"
    assert len(rows) == 1


# ── how it reads ────────────────────────────────────────────────────────────────────────────────


def test_every_client_facing_sentence_avoids_delivery_jargon():
    from beeverforge.product.voice import jargon_in

    done = open_loop(DELIVERY, "7", owner="product", ts="T1")
    for text in (delivered_text(done),):
        assert not jargon_in(text), f"jargon leaked: {jargon_in(text)} in {text!r}"


# ── the boundary that shipped broken ────────────────────────────────────────────────────────────

def _real_triage_kinds() -> set[str]:
    """Every `kind="..."` triage.py actually emits — derived from its source, never hand-kept.
    A hand-kept copy of another module's vocabulary is the exact mistake this guards against."""
    import ast
    from pathlib import Path

    kinds = set()
    tree = parsed(Path("beeverforge/product/triage.py"))
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "kind" \
                and isinstance(getattr(node.value, "value", None), str):
            kinds.add(node.value.value)
    return kinds
