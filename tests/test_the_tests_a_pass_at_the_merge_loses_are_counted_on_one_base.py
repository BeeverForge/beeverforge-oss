"""The tests a pass at the merge loses are counted on one base, on clean trees, and by name.

WHAT WENT THROUGH. The merge decision read the census the first walk took: how many tests the base
the card STARTED from had, and how many the finished card had. A pass made at the merge, after the
base moved, changed neither number's meaning: the repair of a rebase that validated red deleted a
test, the new base had added one, and one before, one after held nothing. On the conflict road
there is no clean tree on the new base before the pass at all: the tree it starts from carries
conflict markers, an inventory that parses the files does not run on it, and "no census" gated
nothing.

THE RULE PINNED HERE, through the real `JobRunner._auto_merge`, the real worktree box and real git:

  * the repair of a rebase is counted against the rebased tree, taken before the pass;
  * a conflict's pass is counted against what the merge must keep, named from three clean trees
    (`census.a_merge_must_keep`): the base the card started from, the card's tip, and the new base,
    counted on a detached checkout of it BEFORE the merge is started;
  * so a test the pass deleted is named, whichever side had it, and a test the BASE removed is not
    charged to the pass;
  * the card says it, to the person who merges after any pass: the tests that are gone, or that
    they could not be counted; a project that counts no tests is compared with nothing, as before;
  * a workspace that cannot be stood on its branch again after the base was read pushes nothing.

What the result carries is also what the merge policy reads (`RunResult.decision_inputs`).
"""

from __future__ import annotations

import pytest

from beeverforge.contracts import AgentRunResult, JobState
from beeverforge.orchestrator import merge_conflict
from beeverforge.orchestrator.merge_policy import should_auto_merge
from beeverforge.policy import census
from tests import test_a_conflict_gets_a_builder_pass_before_anybody_is_called as at_the_merge
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    _a_git_that_knows_nobody,
    git_bed,
    world,
)

LISTS = "ls test_*.py"
#: an inventory that has to PARSE the files, as a real collector does
PARSES = ("python3 -c \"import ast,glob; [ast.parse(open(f).read()) for f in glob.glob('*.py')]; "
          "print('\\n'.join(sorted(glob.glob('test_*.py'))))\"")
A_TEST = "def test_it():\n    assert True\n"
CONFLICT = {"shared.py": at_the_merge.THE_BASES}


@pytest.fixture
def counted(tmp_path, world):  # noqa: F811
    """A project whose base holds one test before the card starts."""
    repo, origin = world
    seed = tmp_path / "with-a-test"
    at_the_merge._git("clone", "-q", str(origin), str(seed), cwd=tmp_path)
    (seed / "test_old.py").write_text(A_TEST)
    at_the_merge._git("add", "-A", cwd=seed)
    at_the_merge._git("-c", "user.name=A Person", "-c", "user.email=a@example.invalid", "commit",
                      "-qm", "a test", cwd=seed)
    at_the_merge._git("push", "-q", "origin", "main", cwd=seed)
    at_the_merge._git("pull", "-q", cwd=repo)
    return world


def _the_base_also(monkeypatch, *, removes=()):
    """The base's move deletes files as well as writing them."""
    moves = at_the_merge._base_moves

    def with_removals(origin, tmp_path, files, *message):
        other = tmp_path / "removing"
        at_the_merge._git("clone", "-q", str(origin), str(other), cwd=tmp_path)
        for name in removes:
            (other / name).unlink()
        at_the_merge._git("add", "-A", cwd=other)
        at_the_merge._git("-c", "user.name=A Person", "-c", "user.email=a@example.invalid",
                          "commit", "-qm", "the base drops a test", cwd=other)
        at_the_merge._git("push", "-q", "origin", "main", cwd=other)
        moves(origin, tmp_path, files, *message)

    monkeypatch.setattr(at_the_merge, "_base_moves", with_removals)


def _resolves_and(*, deletes=(), adds=()):
    def the_pass(ws, box):
        at_the_merge.resolves(ws, box)
        for name in deletes:
            (ws.path / name).unlink()
        for name in adds:
            (ws.path / name).write_text(A_TEST)
        at_the_merge._git("add", "-A", cwd=ws.path)
    return the_pass


def _walk(tmp_path, world, the_pass, *, base_files=None, inventory=LISTS, builder=None, **more):  # noqa: F811
    runner, box, forge, tracker, origin = at_the_merge.the_job(
        tmp_path, world, base_files=base_files or CONFLICT,
        builder=builder or at_the_merge.Builder([the_pass]),
        **({"test_inventory": inventory} if inventory else {}), **more)
    result = runner.run("#41")
    return runner, result, box, forge


def _a_persons(runner, result) -> bool:
    """What the merge policy answers on what the walk hands the new head's reading."""
    assert result.state is JobState.PR_OPEN and result.pushed_after_review, result.note
    return not should_auto_merge(runner.manifest, result)


def _told(runner) -> str:
    """The one comment that says the factory does not merge the card by itself."""
    [said] = [c for c in runner.tracker.comments if "does not merge this card by itself" in c]
    return said


# ── the conflict's pass ─────────────────────────────────────────────────────────────────────────

def test_a_conflict_pass_that_deletes_a_test_is_named_and_left_to_a_person(tmp_path, counted):
    """With an inventory that has to parse the files: it does not run on a tree with conflict
    markers, which is why nothing is counted there."""
    runner, result, box, forge = _walk(tmp_path, counted, _resolves_and(deletes=["test_old.py"]),
                                       inventory=PARSES)

    assert result.test_census_gone == ["test_old.py"]
    assert (result.test_census_before, result.test_census_after) == (1, 0)
    assert _a_persons(runner, result) and forge.merge_calls == 0
    assert "Tests the pass had to keep are no longer collected (1): `test_old.py`." in _told(runner)


def test_a_conflict_pass_that_deletes_the_last_test_an_inventory_can_list_is_a_persons(
        tmp_path, counted):
    """`ls` exits non-zero with nothing to list: a census that existed and cannot be taken."""
    runner, result, _, forge = _walk(tmp_path, counted, _resolves_and(deletes=["test_old.py"]))

    assert result.test_census_before == 1 and result.test_census_after is None
    assert _a_persons(runner, result) and forge.merge_calls == 0
    assert "The project's tests could not be counted after the pass" in _told(runner)


@pytest.mark.parametrize("inventory", [LISTS, PARSES], ids=["ls", "a collector that parses"])
def test_a_conflict_pass_that_keeps_every_test_is_not_held_for_them(tmp_path, counted, inventory):
    runner, result, _, _ = _walk(tmp_path, counted, _resolves_and(), inventory=inventory)

    assert (result.test_census_before, result.test_census_after) == (1, 1)
    assert result.test_census_gone == [] and not _a_persons(runner, result)
    assert "counted" not in _told(runner) and "collected" not in _told(runner)


def test_a_test_the_base_added_and_the_pass_deleted_is_named(tmp_path, counted):
    runner, result, _, _ = _walk(
        tmp_path, counted, _resolves_and(deletes=["test_new.py"]),
        base_files={**CONFLICT, "test_new.py": A_TEST})

    assert result.test_census_gone == ["test_new.py"]
    assert (result.test_census_before, result.test_census_after) == (2, 1)
    assert _a_persons(runner, result)


class _AddsATest(at_the_merge.Builder):
    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "test_card.py").write_text(A_TEST)
        return super().execute(sandbox=sandbox, workspace=workspace, context=context)


def test_a_test_the_card_added_and_the_pass_deleted_is_named(tmp_path, counted):
    the_pass = _resolves_and(deletes=["test_card.py"])
    runner, result, _, _ = _walk(tmp_path, counted, the_pass, builder=_AddsATest([the_pass]))

    assert result.test_census_gone == ["test_card.py"] and _a_persons(runner, result)


def test_a_test_the_base_itself_removed_is_not_charged_to_the_pass(
        tmp_path, counted, monkeypatch):
    _the_base_also(monkeypatch, removes=["test_old.py"])
    runner, result, _, _ = _walk(tmp_path, counted, _resolves_and(adds=["test_merged.py"]),
                                 base_files={**CONFLICT, "test_new.py": A_TEST})

    # what the merge must keep is the base's new test alone: the old one left with the base
    assert (result.test_census_before, result.test_census_after) == (1, 1)
    assert result.test_census_gone == [] and not _a_persons(runner, result)


def test_a_new_base_whose_tests_cannot_be_counted_leaves_the_merge_to_a_person(tmp_path, counted):
    """The inventory stops running on the new base (its own file breaks it)."""
    runner, result, _, _ = _walk(
        tmp_path, counted, _resolves_and(), base_files={**CONFLICT, "breaks_the_count": "x\n"},
        inventory="test ! -f breaks_the_count && ls test_*.py")

    assert result.test_census_before == 1 and result.test_census_after is None
    assert _a_persons(runner, result)


def test_a_project_that_counts_no_tests_is_compared_with_nothing(tmp_path, counted):
    runner, result, box, _ = _walk(tmp_path, counted, _resolves_and(deletes=["test_old.py"]),
                                   inventory=None)

    assert result.test_census_before is None and result.test_census_after is None
    assert not _a_persons(runner, result)
    assert "counted" not in _told(runner) and "collected" not in _told(runner)
    assert not any("checkout -q --detach" in c for c in box.calls), "the base was read for nothing"


def test_a_workspace_that_cannot_be_stood_on_its_branch_again_pushes_nothing(
        tmp_path, counted, monkeypatch):
    monkeypatch.setattr(merge_conflict, "at_the_base", lambda *a, **k: (None, False))
    runner, box, forge, _, origin = at_the_merge.the_job(
        tmp_path, counted, base_files=CONFLICT, builder=at_the_merge.Builder([_resolves_and()]),
        test_inventory=LISTS)

    result = runner.run("#41")

    assert at_the_merge._held(result) and "could not be stood on again" in result.note
    assert len(box.pushed_tips) == 1 and forge.merge_calls == 0
    assert at_the_merge._branch_tip(origin) == box.tip_before_the_merge


def test_the_base_is_counted_on_a_clean_tree_and_the_branch_stood_on_again(tmp_path, counted):
    """The census of the new base is taken before any conflict marker exists, and the merge that
    follows starts from the branch's own commit."""
    runner, result, box, _ = _walk(tmp_path, counted, _resolves_and(), inventory=PARSES)

    after_the_rebase = box.calls[box.calls.index("rebase_onto_base"):]
    detach = next(i for i, c in enumerate(after_the_rebase) if "checkout -q --detach" in c)
    # the platform lists the unmerged files as soon as it has started the merge
    marked = next(i for i, c in enumerate(after_the_rebase) if c.startswith("git ls-files -u"))
    assert detach < marked, "the new base was counted after the merge had marked the files"
    # the published merge has the branch's own tip as its first parent: it was stood on again
    tip = box.pushed_tips[-1]
    assert at_the_merge._git("rev-parse", f"{tip}^1", cwd=counted[1]) == box.tip_before_the_merge


# ── the repair of a rebase that validated red ───────────────────────────────────────────────────

def _mends_the_gate_and(*, deletes=()):
    def the_pass(ws, box):
        at_the_merge.mends_the_gate(ws, box)
        for name in deletes:
            (ws.path / name).unlink()
    return the_pass


def test_a_rebase_repair_that_deletes_a_test_is_named_though_the_base_added_one(
        tmp_path, counted):
    """One before and one after, by the first walk's count: the base's new test hid the deletion."""
    runner, result, _, forge = _walk(
        tmp_path, counted, _mends_the_gate_and(deletes=["test_old.py"]),
        base_files={**at_the_merge.POISONED, "test_new.py": A_TEST},
        validate=at_the_merge.NO_POISON)

    assert result.test_census_gone == ["test_old.py"]
    assert (result.test_census_before, result.test_census_after) == (2, 1)
    assert _a_persons(runner, result) and forge.merge_calls == 0


def test_a_rebase_repair_that_keeps_every_test_is_not_held_for_them(tmp_path, counted):
    runner, result, _, _ = _walk(
        tmp_path, counted, _mends_the_gate_and(),
        base_files={**at_the_merge.POISONED, "test_new.py": A_TEST},
        validate=at_the_merge.NO_POISON)

    assert (result.test_census_before, result.test_census_after) == (2, 2)
    assert not _a_persons(runner, result)


class _BreaksTheCount(at_the_merge.Builder):
    def repair(self, *, sandbox, workspace, context, failure_log):
        (workspace.path / "poison.txt").unlink()
        (workspace.path / "breaks_the_count").write_text("x\n")
        return AgentRunResult(ok=True, summary="mended", cost_usd=0.02, num_turns=3)


def test_a_pass_after_which_the_tests_cannot_be_counted_leaves_the_merge_to_a_person(
        tmp_path, counted):
    runner, result, _, _ = _walk(
        tmp_path, counted, None, builder=_BreaksTheCount(), base_files=at_the_merge.POISONED,
        validate=at_the_merge.NO_POISON, inventory="test ! -f breaks_the_count && ls test_*.py")

    assert result.test_census_before == 1 and result.test_census_after is None
    assert _a_persons(runner, result)


# ── what a merge must keep ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("old_base,tip,new_base,kept", [
    (("a",), ("a",), ("a",), ("a",)),                       # nobody moved a test
    (("a",), ("a", "card"), ("a", "base"), ("a", "base", "card")),   # each side added one
    (("a", "b"), ("a", "b"), ("a",), ("a",)),               # the base removed `b`
    (("a", "b"), ("a",), ("a", "b"), ("a",)),               # the card removed `b`, and was read
    (("a",), (), (), ()),                                   # both removed it
    ((), ("x",), ("x",), ("x",)),                           # both added the same test
])
def test_what_a_merge_must_keep_is_named_from_three_clean_censuses(old_base, tip, new_base, kept):
    assert census.a_merge_must_keep(old_base=old_base, tip=tip, new_base=new_base) == kept
