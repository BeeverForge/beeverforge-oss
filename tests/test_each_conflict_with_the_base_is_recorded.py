"""Each conflict with the base is a record: the files, whose change it met, what ended it, the cost
and the time (#1303).

A conflict the factory settles asks nobody anything, so the record is the only place it shows. Real
git and the real worktree box for the merge step.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.sandbox.base import AgentStillRunning
from beeverforge.contracts import AgentRunResult
from tests import test_walking_skeleton as skeleton
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    THE_BASES,
    Builder,
    _a_git_that_knows_nobody,
    git_bed,
    leaves_markers,
    mends_the_gate,
    resolves,
    the_job,
    world,
)
from tests.test_a_conflict_in_derived_files_is_settled_by_their_commands import (
    INDEX,
    MAKES_IT,
    THE_OTHER,
    AddsAPart,
)

POISON = {"base_files": {"poison.txt": "BAD\n"},
          "validate": {"test": skeleton.of_the_card("! test -f poison.txt")}}


class Limited(Builder):
    """Its pass meets the usage limit."""

    def repair(self, *, sandbox, workspace, context, failure_log):
        return AgentRunResult(ok=False, pause_reason="rate_limit")


class Interrupted(Builder):
    """Its pass raises, as an agent that outlived its own step does."""

    def repair(self, *, sandbox, workspace, context, failure_log):
        raise AgentStillRunning("the agent's pass is over, and something it started could not "
                                "be ended")


@pytest.fixture
def met(tmp_path, world):
    """`met(builder, may_start_over=, **with_)`: the one record the run leaves, and its result."""
    def run(builder, *, may_start_over=False, events=None, **with_):
        runner, box, _, _, _ = the_job(
            tmp_path, world, builder=builder,
            **{"base_files": {"shared.py": THE_BASES}, **with_})
        box.message = "#12: A limit on invoices"
        if events is not None:
            runner.events = SimpleNamespace(emit=events.append)
        result = runner.run("#41", may_start_over=may_start_over)
        [record] = result.conflicts
        return record, result
    return run


@pytest.mark.parametrize(("builder", "with_", "kind", "steps", "gates", "ended"), [
    (Builder([resolves]), {}, "conflict", ["pass"], "green", "pass"),
    (AddsAPart(), {"base_files": THE_OTHER, "derived_files": {INDEX: MAKES_IT}},
     "conflict", ["derived"], "green", "derived"),
    (Builder([mends_the_gate]), POISON, "red", ["repair"], "green", "repair"),
    (Builder([lambda ws, box: None]), POISON, "red", ["repair"], "red", "person"),
    (Builder([leaves_markers]), {}, "conflict", ["pass"], "not run", "person"),
    (Builder([leaves_markers]), {"may_start_over": True}, "conflict", ["pass"], "not run",
     "again"),
    (Limited(), {}, "conflict", ["pass"], "not run", "stopped"),
    (Builder([resolves]), {"validate": {"test": "! grep -q 'ALPHA = 110' shared.py"}},
     "conflict", ["pass"], "red", "person"),
], ids=["a pass", "a command", "a repair", "a repair that did not do", "a person", "built again",
        "a usage limit", "a pass, then gates red"])
def test_the_record_says_what_was_tried_and_what_ended_it(
        met, builder, with_, kind, steps, gates, ended):
    record, _ = met(builder, **with_)

    assert (record.kind, record.steps, record.gates, record.ended) == (kind, steps, gates, ended)
    assert record.seconds > 0


def test_the_record_names_the_files_the_other_card_and_its_own_cost(met):
    said = []
    record, result = met(Builder([resolves]), events=said)

    assert (record.files, record.cards) == (["shared.py"], ["#12"])
    assert record.cost_usd == pytest.approx(0.02), "the build's 0.01 is not the conflict's"
    assert result.total_cost_usd == pytest.approx(0.03)
    [line] = [e for e in said if "conflict" in (e.data or {})]
    assert "shared.py" in line.message and "ended by pass" in line.message


def test_a_record_whose_step_raised_is_closed_with_its_ending_time_and_journal_line(met):
    said = []
    record, result = met(Interrupted(), events=said)

    assert (record.kind, record.steps, record.gates, record.ended) == (
        "conflict", ["pass"], "not run", "failed")
    assert record.seconds > 0 and record.cost_usd == pytest.approx(0.0)
    [line] = [e for e in said if "conflict" in (e.data or {})]
    assert "shared.py" in line.message and "ended by failed" in line.message
