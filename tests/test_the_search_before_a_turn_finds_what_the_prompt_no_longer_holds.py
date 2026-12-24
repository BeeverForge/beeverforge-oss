"""The search before a turn covers the OLDER part of the conversation in front of the role.

It left out every line of that conversation ("the caller already has it") while the prompt holds
the recent turns word for word and only a short rolling summary of every earlier one: what was said
before the recent turns could not be found as the line itself. Now only the lines the prompt carries word for word are left out (`held_from` is the `ts`
of the oldest of them); everything older is found, by the conversation's own person and nobody
else. The role's own `[[BUSCA]]` search has never left a conversation out.
"""

# ruff: noqa: F811 — `books` is the whole-conversation test's fixture, imported, used as a parameter
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.test_the_po_keeps_the_whole_conversation import books  # noqa: F401


@pytest.fixture(autouse=True)
def _no_embedder_is_remembered():
    from beeverforge.adapters.embed import registry

    registry._reset_for_tests()
    yield
    registry._reset_for_tests()


def test_a_turns_moment_is_the_same_string_in_the_transcript_and_in_the_recall_index(
        books, tmp_path):
    """The search compares `held_from` (the prompt's turn, from the transcript row's `ts`) with the
    index item's `extra.ts` (the same row, through the recall index and `from_turn`) as strings:
    they are one string for one row, with microseconds and without."""
    from beeverforge.memory import transcript
    from beeverforge.memory.recall import refresh
    from beeverforge.product.index.items import from_turn
    from beeverforge.product.index.retrieval import said_of

    base = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=1)
    moments = [base.isoformat(), (base + timedelta(seconds=1, microseconds=250000)).isoformat(),
               (base + timedelta(seconds=2)).isoformat().replace("+00:00", "Z")]
    for n, at in enumerate(moments):
        assert transcript.record(books, thread="person:ana", role="person" if n % 2 == 0
                                 else "agent", text=f"line {n}", at=at, actor="ana")
    turns = transcript.of_conversation(books, "person:ana")

    from beeverforge.paths import project_memory_dir

    refresh(books.name, project_memory_dir(books), partition=transcript.partition(books))
    items = [from_turn(s, product="p") for s in said_of(books)]

    assert len(turns) == 3 and len(items) == 3
    assert sorted(t.ts for t in turns) == sorted(i.extra["ts"] for i in items), (
        "one row, one string, in the prompt's turn and in the index")
