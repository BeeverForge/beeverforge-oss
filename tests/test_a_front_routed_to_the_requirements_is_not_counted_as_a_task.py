"""A front routed to the requirements crosses the worker as itself, and is never counted as a task.

WHAT WAS WRONG (found on a real-model run, 2026-12-09): `product_accept` answered "Requirement 1
became 4 tasks: #26, #27, #28." — four against three refs. The Tech Lead had routed one front to
the product role (a deliverable for the requirements, not a card for the builder): `_file_one`
returns `WriteResult(ok=True, routed={...})` with no ref. The worker hands each result back as a
hand-picked dict (`_breakdown_row`), and that dict did not carry `routed`, so the panel rebuilt an
ok row with no ref and no routed mark — and `_breakdown_reply` counted it among the cards.

PROVEN HERE with the run's exact numbers: four fronts, three cards (#26, #27, #28) and one routed
document, said in both languages.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product.authoring import WriteResult
from beeverforge.product.confirm import breakdown_outcome
from beeverforge.runtime.temporal.activities import _breakdown_row

ROUTED = {"kind": "document", "title": "Glossary of terms", "objective": "name the terms",
          "criteria": ["every term is defined"]}


def _results() -> list[WriteResult]:
    return [WriteResult(ok=True, ref="#26"), WriteResult(ok=True, ref="#27"),
            WriteResult(ok=True, routed=ROUTED), WriteResult(ok=True, ref="#28")]


def test_the_row_the_worker_hands_back_carries_the_routed_front():
    """Before: the row had no `routed` key at all."""
    row = _breakdown_row(WriteResult(ok=True, routed=ROUTED))
    assert row["routed"] == ROUTED
    assert _breakdown_row(WriteResult(ok=True, ref="#26"))["routed"] is None


@pytest.mark.parametrize("language,became,routed_word", [
    ("en", "became 3 tasks: #26, #27, #28", "Glossary of terms"),
    ("pt-BR", "virou 3 tarefas: #26, #27, #28", "Glossary of terms"),
    ("pt-PT", "virou 3 tarefas: #26, #27, #28", "Glossary of terms"),
])
def test_four_fronts_three_cards_and_one_routed_say_three_tasks(language, became, routed_word):
    """The exact numbers of the run, through the worker's rows and the panel's rendering."""
    rows = [_breakdown_row(r) for r in _results()]
    said = breakdown_outcome(rows, number=1, project=SimpleNamespace(language=language))
    assert became in said, said
    assert "4" not in said.split(":")[0], said
    assert routed_word in said, said
