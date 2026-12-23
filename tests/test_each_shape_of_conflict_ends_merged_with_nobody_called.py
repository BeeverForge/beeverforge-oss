"""Each shape of conflict the issue names ends merged, with nobody called, on real git (#1303).

THE SHAPES: two cards that changed the same lines; a file only a command writes; a clean rebase
whose gates then fail; and a pass that was stopped halfway, by a limit or by its worker going away.
(Two cards that each add a block at the same place, the shape of #12, are proven with the pass itself:
`test_two_blocks_added_at_the_same_place_are_both_merged_with_nobody_called`.) One table, so a shape
that stops being settled is named here and not found on a board. Real git and the real worktree box;
the builder is a fake that does to the files what a resolution does.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import pytest

from beeverforge.contracts import AgentRunResult, JobState
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    BOTH,
    FIRST,
    NO_POISON,
    THE_BASES,
    Builder,
    _a_git_that_knows_nobody,
    _branch_tip,
    _git,
    git_bed,
    mends_the_gate,
    resolves,
    the_job,
    world,
)
from tests.test_a_conflict_in_derived_files_is_settled_by_their_commands import (
    BOTH_PARTS,
    INDEX,
    MAKES_IT,
    THE_OTHER,
    AddsAPart,
)
from tests.test_the_merge_watch_gives_a_conflict_a_pass import PR, opened  # noqa: F401
from tests.test_what_a_pass_writes_at_the_merge_is_read_before_it_merges import Reader, _verdict

POISON = {"base_files": {"poison.txt": "BAD\n"}, "validate": NO_POISON}


@pytest.mark.parametrize(("builder", "with_", "file", "lands", "read_again"), [
    (Builder([resolves]), {"base_files": {"shared.py": THE_BASES}}, "shared.py", BOTH, True),
    (AddsAPart(), {"base_files": THE_OTHER, "derived_files": {INDEX: MAKES_IT}}, INDEX,
     BOTH_PARTS, False),
    (Builder([mends_the_gate]), POISON, "shared.py", FIRST.replace("ALPHA = 1", "ALPHA = 10"),
     True),
], ids=["the same lines", "a derived file", "gates red on the new base"])
def test_it_ends_merged_on_the_current_base_with_nobody_called(
        tmp_path, world, builder, with_, file, lands, read_again):
    runner, _, forge, tracker, origin = the_job(tmp_path, world, builder=builder, **with_)
    runner.reviewer = Reader(_verdict())

    result = runner.run("#41")

    # what a pass wrote is read before it merges (ADR-0003); what the commands wrote was validated
    assert result.state is (JobState.PR_OPEN if read_again else JobState.DONE), result.note
    assert bool(forge.merged) is not read_again and bool(result.pushed_after_review) is read_again
    assert not any("on hold" in c for c in tracker.comments), tracker.comments
    tip = _branch_tip(origin)
    assert _git("show", f"{tip}:{file}", cwd=origin) == lands.strip()
    _git("merge-base", "--is-ancestor", "main", tip, cwd=origin)     # on the base as it is now


class TheWorkerGoes(BaseException):
    """Nothing after it runs: no handler, no clean-up of the merge."""


def goes_away(ws, box):
    (ws.path / "shared.py").write_text("half of a resol")
    raise TheWorkerGoes


class Limited(Builder):
    def repair(self, *, sandbox, workspace, context, failure_log):
        (workspace.path / "shared.py").write_text("half of a resol")
        return AgentRunResult(ok=False, pause_reason="rate_limit")


@pytest.mark.parametrize("how", ["a limit", "its worker"])
def test_a_pass_stopped_halfway_leaves_the_pushed_head_and_the_next_one_settles_it(
        tmp_path, world, opened, how, monkeypatch):
    """The branch on the forge is the last one pushed, with no merge begun, and the next round
    starts from it."""
    tips = []
    started = Limited if how == "a limit" else Builder

    def stopped():
        try:
            result, box, _, _, origin = opened({"shared.py": THE_BASES}, goes_away, builder=started)
            assert result.state is JobState.PAUSED and box.at_the_end["merging"] == ""
        except TheWorkerGoes:
            origin = world[1]
        tips.append(_branch_tip(origin))
        return origin
    origin = stopped()
    assert _git("show", f"{tips[0]}:shared.py", cwd=origin).startswith("ALPHA = 10\n")

    runner, _, forge, tracker, _ = the_job(tmp_path, world, base_files=None,
                                           builder=Builder([resolves]))
    runner.reviewer = Reader(_verdict())
    result = runner.settle_a_conflict("#41", PR, auto=True, decided_from={"state": "pr_open"})

    assert result.code_changed is True and forge.merged, result.note
    tip = _branch_tip(origin)
    assert _git("rev-parse", f"{tip}^1", cwd=origin) == tips[0], "it did not start from that head"
    assert _git("show", f"{tip}:shared.py", cwd=origin) == BOTH.strip()
