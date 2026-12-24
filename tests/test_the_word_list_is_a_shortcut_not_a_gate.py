"""A phrasing the word list does not carry must cost a round trip — never the gesture.

THE EVIDENCE, 2026-08-01. The owner asked *"podemos avançar?"* in the product channel, meaning
"propose the queue". `avançar` and `seguir` were not in the verb list; `começar`, `iniciar`,
`tocar` and `arrancar` were. The gesture fell through to conversation and nobody could tell,
because a missed intent and a deliberate answer look identical from outside.

THE FIX THE TICKET PROPOSED WAS A PATCH: add more verbs. That list had been written the day before
to REPLACE operator vocabulary — and it replaced one closed dictionary with another, keeping the
shape that fails. The next natural phrasing fails the same way.

THE SHAPE IS THE DEFECT: a regex guessing at natural language on a surface where a model already
reads every word of it, and already DECLARES what it read via three markers ([[PEDIDO]],
[[DEFEITO]], [[DECISAO]]). The queue gesture had no such channel — so a model that understood the
message perfectly had no way to say so. The same asymmetry this codebase already named: a promise
the output shape cannot express is one the system cannot keep.

So the pattern stays as a SHORTCUT (one model call instead of two when it matches, zero regression
on the phrasings that already worked) and `[[FILA]]` is the escape. Missing a word now costs a
round trip that was going to happen anyway.
"""

from __future__ import annotations

import pytest

from beeverforge.product.intents import match_intent


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    # THE STATE LIVES IN `beeverforge/product/staging.py` NOW (#98 slice 3), so isolation is
    # applied THERE. Rebinding the re-export on `product_channel` would leave the code
    # reading the original dict: the fixture would look like it isolates and would not,
    # which is how a staged proposal leaked into the next test when this move was first
    # attempted — with the symptom landing far from the cause.
    from beeverforge.product import staging as _staging
    monkeypatch.setattr(_staging, "_PENDING", {})
    monkeypatch.setattr(_staging, "_EXPIRED_TOMBSTONES", {})
    from beeverforge.memory import transcript

    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    monkeypatch.setattr(transcript, "recent_window",
                        lambda *a, **k: transcript.Window(turns=[]))
    yield


# ── 3. the shortcut still works, and still cannot arm the spend gate by accident ───────────────

@pytest.mark.parametrize("phrase", [
    "podemos avançar?", "podemos seguir?", "vamos prosseguir", "pode começar?",
    "can we proceed?", "bora começar", "vamos tocar isso",
])
def test_the_common_phrasings_stay_on_the_cheap_path(phrase):
    """The shortcut is worth keeping: when it matches, the answer costs one model call instead of
    two. Widening it is free — it just stopped being the only door."""
    matched = match_intent(phrase)

    assert matched and matched[0] == "queue", f"{phrase!r} -> {matched}"


@pytest.mark.parametrize("phrase", [
    "vamos avançar na discussão do relatório de julho",
    "quando podemos avançar?",
    "não vamos avançar ainda",
    "vamos começar a discutir o relatório de julho",
])
def test_a_PLAN_still_cannot_arm_the_spend_gate_from_the_pattern(phrase):
    """The end anchor is what separates the gesture from a plan, and widening the verb list must
    not have loosened it. The marker path has its own guard — the prompt says a plan is not the
    gesture — but this one is deterministic and must hold on its own."""
    matched = match_intent(phrase)

    assert not (matched and matched[0] == "queue"), f"{phrase!r} armed the spend gate: {matched}"


def test_the_pattern_is_documented_as_a_SHORTCUT_not_a_gate():
    """Structural, because the next person to touch this list needs to know that missing a word is
    no longer fatal — otherwise they re-derive the closed-dictionary reflex and the escape rots.

    Read off the CLIENT-phrasing pattern (the last `("queue"` in the table; the first is the
    operator vocabulary), because that is the one that failed."""
    from pathlib import Path

    src = Path("beeverforge/product/intents.py").read_text()
    comentario = src[:src.rfind('("queue", re.compile(')][-1400:]

    assert "SHORTCUT, NOT A GATE" in comentario, comentario[-500:]
    assert "QUEUE_MARKER" in comentario, "the escape is not named where the shortcut is defined"
