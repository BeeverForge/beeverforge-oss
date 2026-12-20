"""A conflict only in files a command writes is settled by the command, with no model call (#1303).

THE SHAPE. Two cards each add a part, and the index a command makes from the parts is in both
changes: the file conflicts, and nothing in it is anybody's to judge. The manifest names it and the
command, so the merge step runs the command on the base and the card together. Real git, the real
worktree box and the real commands; the builder and the reviewer are fakes whose calls are counted.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import pytest
from pydantic import ValidationError

from beeverforge.contracts import AgentRunResult, JobState, Manifest
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    BOTH,
    THE_BASES,
    Builder,
    _a_git_that_knows_nobody,
    _branch_tip,
    _git,
    _held,
    git_bed,
    the_job,
    world,
)
from tests.test_what_a_pass_writes_at_the_merge_is_read_before_it_merges import Reader, _verdict

INDEX = "parts.index"
MAKES_IT = f"ls parts > {INDEX}"
#: what the other card merged first: a part of its own, and the index made without this card's
THE_OTHER = {"parts/other": "1\n", INDEX: "other\n"}
BOTH_PARTS = "card\nother"


class AddsAPart(Builder):
    """The card adds a part and makes the index; `also` is what else it changes."""

    def __init__(self, repairs=(), also=lambda ws: None) -> None:
        super().__init__(repairs)
        self.also = also

    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "parts").mkdir()
        (workspace.path / "parts/card").write_text("1\n")
        (workspace.path / INDEX).write_text("card\n")
        self.also(workspace)
        return AgentRunResult(ok=True, summary="added a part", cost_usd=0.01, num_turns=5)


@pytest.fixture
def job(tmp_path, world):
    """`job(derived, base_files=, builder=, **manifest)`: run it, and
    `(result, box, forge, builder, reviewer, origin)`."""
    def run(derived, *, base_files=THE_OTHER, builder=None, **manifest):
        builder = builder or AddsAPart()
        runner, box, forge, _, origin = the_job(
            tmp_path, world, base_files=base_files, builder=builder, derived_files=derived,
            **manifest)
        runner.reviewer = reviewer = Reader(_verdict())
        return runner.run("#41"), box, forge, builder, reviewer, origin
    return run


def resolves_the_index(ws, box):
    (ws.path / INDEX).write_text("card\nother\n")
    _git("add", INDEX, cwd=ws.path)


def test_a_conflict_only_in_a_derived_file_is_settled_with_no_model_call(job):
    result, box, forge, builder, reviewer, origin = job({INDEX: MAKES_IT})

    assert result.state is JobState.DONE and forge.merged, result.note
    assert builder.briefs == [], "a builder was sent to a file a command writes"
    assert len(reviewer.diffs) == 1, "the rebuild was reviewed again"
    tip = _branch_tip(origin)
    assert _git("show", f"{tip}:{INDEX}", cwd=origin) == BOTH_PARTS
    assert _git("rev-parse", f"{tip}^1", cwd=origin) == box.tip_before_the_merge
    assert _git("rev-parse", f"{tip}^2", cwd=origin) == _git("rev-parse", "main", cwd=origin)
    assert box.calls.count("true") == 1, "the gates did not run on the rebuilt merge"


def test_one_command_runs_once_and_makes_again_a_file_the_base_deleted(job):
    """Three rows name one command. The base deleted `shared.py` and the card changed it: a conflict
    with no side of the base's to take."""
    both = f"echo ran >> ran.log; ls parts > {INDEX}; ls parts > shared.py"
    result, _, forge, builder, _, origin = job(
        {INDEX: both, "shared.*": both, "ran.log": both},
        base_files={**THE_OTHER, "shared.py": None},
        builder=AddsAPart(also=lambda ws: (ws.path / "shared.py").write_text("card\n")))

    assert forge.merged and builder.briefs == [], result.note
    tip = _branch_tip(origin)
    assert _git("show", f"{tip}:shared.py", cwd=origin) == BOTH_PARTS
    assert _git("show", f"{tip}:ran.log", cwd=origin) == "ran"


def test_a_conflict_in_another_file_too_is_the_builders_whole(job):
    def resolves_both(ws, box):
        resolves_the_index(ws, box)
        (ws.path / "shared.py").write_text(BOTH)
        _git("add", "shared.py", cwd=ws.path)

    result, _, forge, builder, reviewer, _ = job(
        {INDEX: MAKES_IT}, base_files={**THE_OTHER, "shared.py": THE_BASES},
        builder=AddsAPart([resolves_both],
                          also=lambda ws: (ws.path / "shared.py").write_text("ALPHA = 10\n")))

    assert forge.merged, result.note
    assert len(builder.briefs) == 1 and INDEX in builder.briefs[0]
    assert len(reviewer.diffs) == 2


@pytest.mark.parametrize(("command", "why"), [
    ("echo no generator here; exit 3", "exited 3: no generator here"),
    (f"{MAKES_IT}; echo 1 > stray.txt", "no `derived_files` row names: `stray.txt`"),
    (f"{MAKES_IT}; echo 2 > README.md", "no `derived_files` row names: `README.md`"),
    (f"echo '<<<<<<< HEAD' > {INDEX}", f"conflict markers still in: `{INDEX}`"),
    (f"echo bad > {INDEX}", "the gates then failed: `test`"),
    ("true", "the commands wrote nothing"),
], ids=["fails", "writes a new file", "changes another file", "leaves a marker", "gates red",
         "writes nothing"])
def test_what_a_command_does_not_settle_is_put_back_and_goes_to_the_builder(job, command, why):
    result, _, forge, builder, reviewer, origin = job(
        {INDEX: command}, builder=AddsAPart([resolves_the_index]),
        validate={"test": f"! grep -q bad {INDEX}"})

    assert forge.merged and len(builder.briefs) == 1, result.note
    assert len(reviewer.diffs) == 2, "what the builder wrote was not read"
    tip = _branch_tip(origin)
    assert _git("show", f"{tip}:{INDEX}", cwd=origin) == BOTH_PARTS
    assert _git("show", f"{tip}:README.md", cwd=origin) == "# app"
    assert "stray.txt" not in _git("ls-tree", "-r", "--name-only", tip, cwd=origin)


def test_a_hold_says_the_commands_were_tried_and_why_they_did_not_do(job):
    result, box, forge, builder, _, _ = job({INDEX: "echo no generator here; exit 3"})

    assert _held(result) and not forge.merged and len(builder.briefs) == 1
    assert "the derived files rebuilt by `echo no generator here; exit 3`" in result.note
    assert "exited 3: no generator here" in result.note and f"`{INDEX}`" in result.note
    assert len(box.pushed_tips) == 1 and not box.at_the_end["merging"]


def test_a_hold_after_red_gates_names_the_gate_and_the_failing_tests(job):
    """#1250's rule, where the commands' own merge is what the gates refused."""
    failing = "FAILED tests/test_index.py::test_it_lists_every_part"
    result, *_ = job({INDEX: f"echo bad > {INDEX}"},
                     validate={"test": f"! grep -q bad {INDEX} || {{ echo '{failing}'; exit 1; }}"})

    assert _held(result), result.note
    assert ("the gates then failed: `test` on `tests/test_index.py::test_it_lists_every_part`"
            in result.note), result.note


def test_what_the_guards_refuse_in_a_pass_is_refused_in_a_rebuild(job):
    """No model reads it, and everything else that reads a change after its verdict does."""
    result, _, forge, builder, reviewer, _ = job(
        {"gen.py": "echo 'import os  # noqa: F401' > gen.py"}, base_files={"gen.py": "OTHER = 1\n"},
        builder=AddsAPart(also=lambda ws: (ws.path / "gen.py").write_text("CARD = 1\n")))

    assert _held(result) and not forge.merged
    assert "the rebuild of its derived files wrote code this job may not merge" in result.note
    assert "gate-suppression(s) [noqa]" in result.note
    assert builder.briefs == [] and len(reviewer.diffs) == 1


@pytest.mark.parametrize(("derived", "says"), [
    ({"**": "make all"}, "every file"), ({"**/*": "make all"}, "every file"),
    ({"": "make all"}, "every file"), ({"openapi.json": "  "}, "needs the command"),
])
def test_a_row_that_names_every_file_or_no_command_is_refused(derived, says):
    with pytest.raises(ValidationError, match=says):
        Manifest(derived_files=derived)
