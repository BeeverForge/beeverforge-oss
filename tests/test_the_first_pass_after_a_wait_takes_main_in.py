"""The first pass after a wait for a red main line begins by taking today's main into the branch.

A reopened pull request is measured from where its branch left the base, which is the red line the
card waited for: the pass's gates, the new reading and the forge's build judged different things, and
"red on the base too" was asked of a line that was no more. With `main_in` the pass takes today's
main in first and pushes it with its own work: one new head. Over real git, the real worktree box
and the real runner (the harness of `test_a_waiting_pull_request_that_conflicts_gets_one_pass_first`).
"""
# ruff: noqa: F811 — `world`, `git_bed` and the git that knows nobody are fixtures, imported by name
from __future__ import annotations

from beeverforge.contracts import JobState
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    THE_BASES,
    Builder,
    _a_git_that_knows_nobody,
    _base_moves,
    _branch_tip,
    _git,
    git_bed,
    resolves,
    world,
)
from tests.test_a_waiting_pull_request_that_conflicts_gets_one_pass_first import PR, _waiting


def _the_pass(ws, box):
    (ws.path / "mended.py").write_text("OK = 1\n")


def test_main_comes_in_with_the_pass_in_one_new_head(tmp_path, world):
    builder = Builder([_the_pass])
    runner, _box, _forge, origin = _waiting(tmp_path, world, builder)
    was = _branch_tip(origin)
    _base_moves(origin, tmp_path, {"other.py": "X = 1\n"})

    done = runner.repair_ci("#41", "take the extra file out", pr_url=PR, human=True, main_in=True)

    tip = _branch_tip(origin)
    assert done.state is JobState.PR_OPEN and done.code_changed is True, done.note
    files = _git("ls-tree", "--name-only", tip, cwd=origin).split()
    assert "other.py" in files and "mended.py" in files, "main and the pass's work, together"
    assert _git("rev-parse", f"{tip}^1", cwd=origin) == was, "one new head over the old one"
    assert _git("rev-parse", f"{tip}^2", cwd=origin) == _git("rev-parse", "main", cwd=origin)
    assert "never drop the base's change" not in builder.briefs[-1], "the pass's own words"
    # …and what the pass judged by is today's line, which is what a hold may be raised over
    assert runner._base_may_be_old is True
    assert runner._todays_base == _git("rev-parse", "main", cwd=origin)


def test_every_other_pass_stays_as_it_was(tmp_path, world):
    runner, _box, _forge, origin = _waiting(tmp_path, world, Builder([_the_pass]))
    _base_moves(origin, tmp_path, {"other.py": "X = 1\n"})

    runner.repair_ci("#41", "take the extra file out", pr_url=PR, human=True)

    files = _git("ls-tree", "--name-only", _branch_tip(origin), cwd=origin).split()
    assert "other.py" not in files and "mended.py" in files


def test_a_branch_that_already_holds_main_gets_an_ordinary_pass(tmp_path, world):
    builder = Builder([_the_pass])
    runner, _box, _forge, origin = _waiting(tmp_path, world, builder)

    done = runner.repair_ci("#41", "take the extra file out", pr_url=PR, human=True, main_in=True)

    assert done.state is JobState.PR_OPEN and done.code_changed is True, done.note
    assert "mended.py" in _git("ls-tree", "--name-only", _branch_tip(origin), cwd=origin).split()
    assert len(_git("rev-list", "--parents", "-n", "1", _branch_tip(origin),
                    cwd=origin).split()) == 2, "no merge: nothing to bring in"


def test_where_main_no_longer_merges_clean_it_is_the_conflict_road(tmp_path, world):
    builder = Builder([resolves])
    runner, _box, _forge, origin = _waiting(tmp_path, world, builder)
    _base_moves(origin, tmp_path, {"shared.py": THE_BASES})

    done = runner.repair_ci("#41", "take the extra file out", pr_url=PR, human=True, main_in=True)

    assert done.state is JobState.PR_OPEN and done.code_changed is True, done.note
    assert "never drop the base's change" in builder.briefs[-1]


def test_the_hold_over_the_project_is_raised_for_the_current_main_line_only(
        tmp_path, world, monkeypatch):
    """A pass on a reopened pull request that measures from the line the branch was cut from raises
    no hold over a main line whose head may be green; one that measured today's does."""
    from types import SimpleNamespace

    from beeverforge.contracts import ValidationResult
    from beeverforge.orchestrator import base_red

    runner, _box, _forge, origin = _waiting(tmp_path, world, Builder())
    raised = []
    monkeypatch.setattr(runner, "_raise_the_base_red_hold", lambda *a, **k: raised.append(a))
    monkeypatch.setattr(base_red, "compare", lambda **kw: SimpleNamespace(
        base_red=("tests/test_a.py::test_a",), base_red_gates=(("test", "t"),)))
    red = [ValidationResult(name="test", command="x", exit_code=1, passed=False)]
    ticket = runner.tracker.get_ticket("#41")
    ws = runner.sandbox.prepare(repo_path=runner.repo_path, base_branch="main",
                                branch="beeverforge/41", checkout_existing=True,
                                remote_url=runner.forge.push_remote())

    runner._base_may_be_old, runner._todays_base = True, ""
    runner._compare_with_base(ticket, ws, "main", red, False)
    assert raised == [], "a hold was raised over a line that may be old"

    runner._compare_with_base(ticket, ws, "main", red, False, at="a" * 40)
    assert len(raised) == 1, "today's line, taken in: the hold is its own"

    runner._base_may_be_old = False     # the first walk of a card measures from the fresh base
    runner._compare_with_base(ticket, ws, "main", red, False)
    assert len(raised) == 2


def test_the_pass_says_which_commit_it_began_from(tmp_path, world):
    runner, _box, _forge, origin = _waiting(tmp_path, world, Builder([_the_pass]))
    was = _branch_tip(origin)
    _base_moves(origin, tmp_path, {"other.py": "X = 1\n"})

    taken = runner.repair_ci("#41", "take the extra file out", pr_url=PR, human=True, main_in=True)
    assert taken.pass_began_at == was

    runner2, _b, _f, origin2 = _waiting(tmp_path / "again", world, Builder([_the_pass]))
    ordinary = runner2.repair_ci("#41", "take it out", pr_url=PR, human=True)
    assert ordinary.pass_began_at == ""


def _a_builder_that_stashes_first(ws, box):
    """What a builder does to see the tree as it was: stash, work, and (maybe) put it back."""
    _git("stash", "push", "--include-untracked", cwd=ws.path)
    (ws.path / "mended.py").write_text("OK = 1\n")


def test_a_builder_that_stashes_does_not_lose_the_main_that_came_in(tmp_path, world):
    runner, _box, _forge, origin = _waiting(tmp_path, world, Builder([_a_builder_that_stashes_first]))
    was = _branch_tip(origin)
    _base_moves(origin, tmp_path, {"other.py": "X = 1\n"})

    done = runner.repair_ci("#41", "take the extra file out", pr_url=PR, human=True, main_in=True)

    tip = _branch_tip(origin)
    assert done.state is JobState.PR_OPEN and done.code_changed is True, done.note
    files = _git("ls-tree", "--name-only", tip, cwd=origin).split()
    assert "other.py" in files and "mended.py" in files
    assert _git("rev-parse", f"{tip}^1", cwd=origin) == was
    assert _git("rev-parse", f"{tip}^2", cwd=origin) == _git("rev-parse", "main", cwd=origin)
