"""The session answers every message, the ones that only ask to be shown something too (ADR-0061).

One marked as a read before there was one way to converse can still be in a conversation's history:
the activity it was marked for answers it with a turn of the session, which takes its slot.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import contextlib

from temporalio.testing import ActivityEnvironment

from beeverforge.memory import sealed
from beeverforge.product import cap, engine_words
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import TurnInput
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401
from tests.a_scripted_session import Scripted


async def test_one_marked_as_a_read_is_answered_by_the_session_and_takes_its_slot(
        session, monkeypatch):
    held, harness = [], Scripted("All is well.")

    class _Ceiling:
        @contextlib.contextmanager
        def hold(self, product, **_k):
            held.append(product)
            yield

    monkeypatch.setattr(cap, "ceiling", lambda: _Ceiling())
    monkeypatch.setattr("beeverforge.adapters.agent.build_product", lambda project: harness)
    work = TurnInput(product="acme/docs", project="acme", conversation=f"person:{ADMIN}",
                     speaker=ADMIN, text="status", id="m1", ids=["m1"], via="panel")

    out = await ActivityEnvironment().run(activities.conversation_fast, work)

    said = engine_words.open_replies(sealed.Opener(work.product, work.conversation), out["replies"])
    assert said[-1]["text"] == "All is well." and held == ["acme/docs"]
    assert "ana writes" in harness.runs[0].message
