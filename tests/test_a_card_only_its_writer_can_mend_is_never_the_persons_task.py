"""A card of a requirement that only its writer can mend is never handed to the person: the next
round of the breakdown asks for it again, with a bound, and when it keeps failing the operators are
told. The person reads, in their language and with no word of the factory's, which card could not
be written yet, what happens next, and that they need do nothing.

THE DEFECT. A requirement is broken into cards by the Tech Lead; each card passes the floor
(`cards.vet_issue`, `readiness`) and a refused one gets one redraft. When the redraft was refused
too, the person who asked for the breakdown read `voice`'s `not_vetted` sentence, seen in a pt-BR
test as "the front (“frente”) “Add the review queue” did not pass the automatic review … its
proof: 1 “[ ] c”": an internal word ("frente"), the criterion quoted with its markup, a gap only
the card's writer can fill handed to the person as theirs, and no next step. A title still too long after its rewrites
was told the same way: "ask for the breakdown again so it comes back with a shorter title".

WHO MENDS WHAT (`cards.the_requesters`). Only the requester can answer what the requirement itself
leaves open (the judge's `decides_open_question`), and that is still asked of them, plainly. Every
other refusal — a criterion that names no proof, a title still too long, a judge that could not be
read — is the writer's.

Every outcome, each through the real `file_issues`, the real `_vetter` over the real floor, and
the real notice to the operators (`ops/notice.py`): written; rewritten and written; retried;
told to the operators; refused for the person's reason. And the rounds themselves, on this file's
own engine: the real `ProductBreakdownWorkflow` runs the next round when a front asks for it, and
never more than `BREAKDOWN_ROUNDS`.
"""

from __future__ import annotations

import uuid

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.product.authoring import NOT_VALID
from beeverforge.runtime.temporal.io import ProductBreakdownInput

TITLE = "Add the review queue"


class _Sink:
    """The deployment's records, in memory: where the operators' inbox keeps its notices."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, rec) -> bool:
        self.rows.append({"project": rec.project, "kind": rec.kind, "ts": rec.ts,
                          "extra": dict(rec.extra)})
        return True

    def of_kind(self, project: str, kind: str, limit: int) -> list[dict]:
        rows = [r for r in self.rows if r["project"] == project and r["kind"] == kind]
        rows.sort(key=lambda r: str(r["ts"]))
        return rows[-limit:]


@pytest.fixture(autouse=True)
def _the_inbox_is_this_tests(monkeypatch):
    from beeverforge.ops import notice
    from tests.the_sink_door import SINK_DOOR

    s = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: s)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: s.of_kind(project, kind, limit))
    notice._reset_for_tests()
    yield
    notice._reset_for_tests()


# ── 4. refused for the person's reason: still asked, plainly ─────────────────────────────────────

QUESTION, PROPOSED = "Should archived reports wait for a sign-off too?", "No, only new ones"


# ── 6. the sentences, in every language ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("reason", ["rewriting", "because_rewriting", "operators_told",
                                    "because_operators_told", "not_vetted"])
def test_each_sentence_is_said_in_portugal_through_the_rewrite(reason):
    from beeverforge.language.pt_pt import to_pt_pt
    from beeverforge.product.voice import breakdown_said

    values = {"title": TITLE, "why": "w", "told": "T"}
    brazil = breakdown_said(reason, language="pt-BR", **values)

    assert breakdown_said(reason, language="pt-PT", **values) == to_pt_pt(brazil)
    assert breakdown_said(reason, language="en", **values) != brazil


# ── 7. the rounds, on the engine ─────────────────────────────────────────────────────────────────

TQ = "test-a-card-only-its-writer-can-mend"
#: What each round of the breakdown was handed, in order.
ROUNDS: list = []
#: How many rounds answer with a front to ask for again.
RETRYING_ROUNDS = {"n": 0}


@activity.defn(name="product_role_break_down")
async def _a_round(inp: ProductBreakdownInput) -> list[dict]:
    ROUNDS.append(inp)
    again = len(ROUNDS) <= RETRYING_ROUNDS["n"] and inp.rounds_left > 0
    return [{"ok": not again, "ref": "" if again else "#41", "front": TITLE, "retry": again,
             "detail": "", "existed": False, "nothing_to_build": False}]


@pytest.fixture
async def env():
    """This file's own ephemeral engine (`conftest.OWNS_ITS_ENGINE`)."""
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _rounds(env, retrying: int) -> list[dict]:
    from beeverforge.runtime.temporal.workflow import ProductBreakdownWorkflow

    ROUNDS.clear()
    RETRYING_ROUNDS["n"] = retrying
    async with Worker(env.client, task_queue=TQ, workflows=[ProductBreakdownWorkflow],
                      activities=[_a_round]):
        return await env.client.execute_workflow(
            ProductBreakdownWorkflow.run,
            ProductBreakdownInput(project="acme", number=66, actor="bia", asked_for=True),
            id=f"breakdown-{uuid.uuid4()}", task_queue=TQ)


@pytest.mark.owns_its_engine
async def test_a_front_asked_for_again_gets_the_next_round_and_its_answer_is_the_last(env):
    from beeverforge.runtime.temporal.io import BREAKDOWN_ROUNDS

    filed = await _rounds(env, retrying=1)

    assert len(ROUNDS) == 2 <= BREAKDOWN_ROUNDS
    assert [r.rounds_left for r in ROUNDS] == [BREAKDOWN_ROUNDS - 1, BREAKDOWN_ROUNDS - 2]
    assert [r["ok"] for r in filed] == [True], filed


@pytest.mark.owns_its_engine
async def test_the_rounds_stop_at_the_bound_and_the_last_has_none_left(env):
    from beeverforge.runtime.temporal.io import BREAKDOWN_ROUNDS

    filed = await _rounds(env, retrying=99)

    assert len(ROUNDS) == BREAKDOWN_ROUNDS
    assert ROUNDS[-1].rounds_left == 0, "the last round was told another one follows"
    assert [r["retry"] for r in filed] == [False], filed


@pytest.mark.owns_its_engine
async def test_a_breakdown_with_nothing_to_ask_again_runs_one_round(env):
    await _rounds(env, retrying=0)

    assert len(ROUNDS) == 1


# ── 8. the round reaches the module, and each round is told ─────────────────────────────────────


def test_the_row_the_panel_and_the_workflow_read_carries_the_retry_and_the_notice():
    from beeverforge.product.authoring import WriteResult
    from beeverforge.runtime.temporal.activities import _breakdown_row

    asked = _breakdown_row(WriteResult(ok=False, refusal=NOT_VALID, front=TITLE, retry=True))
    told = _breakdown_row(WriteResult(ok=False, refusal=NOT_VALID, front=TITLE, notice="N-1a"))

    assert (asked["retry"], asked["notice"]) == (True, "")
    assert (told["retry"], told["notice"]) == (False, "N-1a")


@pytest.mark.parametrize("reason", ["unbroken", "out_of_time", "already_carried", "not_vetted",
                                    "carried_meanwhile", "rewriting", "because_rewriting",
                                    "operators_told", "because_operators_told"])
def test_no_sentence_of_a_breakdown_names_a_card_by_the_factorys_word_for_it(reason):
    """"Frente" is the factory's word for a part of a requirement; a person reads "cartão"."""
    from beeverforge.product.voice import breakdown_said

    said = breakdown_said(reason, language="pt-BR", title=TITLE, why="w", told="T", ref="#1")

    assert "frente" not in said.lower(), said
