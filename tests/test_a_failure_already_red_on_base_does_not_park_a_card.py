"""A test that already fails on main must not park a card (#1143, part a of #1123).

When the gate fails, the failed test IDs alone are rerun on the base commit, in the box. A failure
that is red there too is not the card's: it spends no repair, and the pull request opens with the
list in its body. These tests drive `JobRunner.run` with the walking-skeleton harness: a real
`WorktreeSandbox`, a bare origin, and a real pytest as the gate.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import test_walking_skeleton as spine

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    RunResult,
    Ticket,
)
from beeverforge.orchestrator import base_red

# each compares a red gate with the base, in a checkout two workers would share (tests/conftest.py)
pytestmark = pytest.mark.usefixtures("a_temp_directory_of_its_own")

_GATE = f"{sys.executable} -m pytest -q -p no:cacheprovider tests"
_RED = "def test_{n}():\n    assert False, 'red'\n"
_GREEN = "def test_{n}():\n    assert True\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return spine.repo.__wrapped__(tmp_path)


def _git(args: list[str], cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


def _base_with(repo: Path, tests: dict[str, str]) -> None:
    (repo / "tests").mkdir(exist_ok=True)
    for name, body in tests.items():
        (repo / "tests" / f"test_{name}.py").write_text(body.format(n=name))
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "tests on main"], repo)
    _git(["push", "origin", "main"], repo)


class _Agent:
    """Writes `feature.py` and, per `card_tests`, tests of its own; counts and records repairs."""

    def __init__(self, card_tests: dict[str, str] | None = None, handle: str | None = None):
        self.card_tests = card_tests or {}
        self.handle = handle
        self.briefs: list[str] = []

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        (workspace.path / "feature.py").write_text("x = 1\n")
        for name, body in self.card_tests.items():
            (workspace.path / "tests" / f"test_{name}.py").write_text(body.format(n=name))
        return AgentRunResult(ok=True, cost_usd=0.01, actions=["Edit: feature.py"],
                              resume_handle=self.handle)

    def repair(self, *, sandbox, workspace, context, failure_log, **_) -> AgentRunResult:
        self.briefs.append(failure_log)
        return AgentRunResult(ok=True, cost_usd=0.01)


def _ticket(n: str, criteria: str = "feature.py defines x") -> Ticket:
    return Ticket(id=f"#{n}", title="feature", objective="add x", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text=criteria)])


def _run(repo, tmp_path, n, agent, *, sandbox=None, criteria="feature.py defines x",
         resume_handle=None):
    tracker = spine.FakeTracker(_ticket(n, criteria), assignees=["someone"])
    runner = spine._runner(repo, tracker, Manifest(validate={"test": _GATE},
                                                   repair_max_attempts=2), tmp_path,
                           agent=agent, sandbox=sandbox)
    return runner, runner.run(f"#{n}", resume_handle=resume_handle), tracker


# ── 1. A and B fail on the gate and on base ──────────────────────────────────────────────────────

def test_failures_red_on_base_spend_no_repair_and_the_pr_names_them(repo, tmp_path):
    _base_with(repo, {"a": _RED, "b": _RED})
    agent = _Agent()

    runner, result, _ = _run(repo, tmp_path, "2001", agent)

    assert result.state is JobState.PR_OPEN
    assert result.repair_attempts == 0 and agent.briefs == []
    assert result.base_red == ["tests/test_a.py::test_a", "tests/test_b.py::test_b"]
    body = runner.forge.opened["body"]
    assert "red on base" in body.lower()
    assert "`tests/test_a.py::test_a`" in body and "`tests/test_b.py::test_b`" in body
    # a red gate never merges itself: a person decides
    assert not runner.forge.merged


# ── 2. A and C fail on the gate, only A on base ──────────────────────────────────────────────────

def test_only_the_failure_the_card_caused_is_repaired_and_the_brief_names_it_alone(repo, tmp_path):
    _base_with(repo, {"a": _RED})
    agent = _Agent({"c": _RED})

    _, result, _ = _run(repo, tmp_path, "2002", agent)

    assert result.repair_attempts == 2  # C stays red: the budget is spent on C, and only C
    assert len(agent.briefs) == 2
    for brief in agent.briefs:
        assert "test_c" in brief
        assert "test_a" not in brief


def test_exactly_one_repair_runs_when_it_fixes_c(repo, tmp_path):
    _base_with(repo, {"a": _RED})

    class _Fixes(_Agent):
        def repair(self, *, sandbox, workspace, context, failure_log, **_):
            (workspace.path / "tests" / "test_c.py").write_text(_GREEN.format(n="c"))
            return super().repair(sandbox=sandbox, workspace=workspace, context=context,
                                  failure_log=failure_log)

    agent = _Fixes({"c": _RED})
    runner, result, _ = _run(repo, tmp_path, "2003", agent)

    assert result.repair_attempts == 1 and len(agent.briefs) == 1
    assert "test_a" not in agent.briefs[0] and "test_c" in agent.briefs[0]
    assert result.state is JobState.PR_OPEN
    assert result.base_red == ["tests/test_a.py::test_a"]


# ── 3. the rerun holds only the failed ids ───────────────────────────────────────────────────────

class _Recording(WorktreeSandbox):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.commands: list[str] = []

    def run(self, *, workspace, command, timeout):
        self.commands.append(command)
        return super().run(workspace=workspace, command=command, timeout=timeout)


def test_the_base_rerun_command_holds_only_the_failed_test_ids(repo, tmp_path):
    _base_with(repo, {"a": _RED, "b": _RED, "ok": _GREEN})
    sandbox = _Recording(root=tmp_path / "wt")

    _run(repo, tmp_path, "2004", _Agent(), sandbox=sandbox)

    reruns = [c for c in sandbox.commands if "pytest" in c and "::" in c]
    assert len(reruns) == 1
    cmd = reruns[0]
    assert "tests/test_a.py::test_a" in cmd and "tests/test_b.py::test_b" in cmd
    assert "test_ok" not in cmd
    assert not cmd.rstrip().endswith(" tests")  # not the suite


# ── 4. opt-out: the criteria name the test or its file ───────────────────────────────────────────

@pytest.mark.parametrize("criteria", [
    "test_a passes", "tests/test_a.py is green", "test_a.py no longer fails"])
def test_a_card_whose_criteria_name_the_test_or_its_file_is_repaired_as_before(
        repo, tmp_path, criteria):
    _base_with(repo, {"a": _RED})
    agent = _Agent()

    _, result, _ = _run(repo, tmp_path, "2005", agent, criteria=criteria)

    assert result.repair_attempts == 2 and len(agent.briefs) == 2
    assert result.state is JobState.ON_HOLD and not result.base_red


# ── 5. an unknown answer is a failure, as today ──────────────────────────────────────────────────

class _Failing(_Recording):
    """The rerun's own command fails the way `how` says."""

    def __init__(self, how, *a, **k):
        super().__init__(*a, **k)
        self.how = how

    def run(self, *, workspace, command, timeout):
        if "::" in command and "pytest" in command and self.how == "raise":
            raise TimeoutError("timed out")
        if "worktree add" in command and self.how == "checkout":
            self.commands.append(command)
            return 128, "fatal: invalid reference"
        if "::" in command and "pytest" in command and self.how == "usage":
            self.commands.append(command)
            return 4, "ERROR: usage"
        return super().run(workspace=workspace, command=command, timeout=timeout)


@pytest.mark.parametrize("how", ["checkout", "raise", "usage"])
def test_a_base_that_cannot_be_checked_or_a_rerun_that_errors_is_a_failed_card(
        repo, tmp_path, how):
    _base_with(repo, {"a": _RED})
    agent = _Agent()
    sandbox = _Failing(how, root=tmp_path / "wt")

    _, result, _ = _run(repo, tmp_path, "2006", agent, sandbox=sandbox)

    assert result.state is JobState.ON_HOLD
    assert result.repair_attempts == 2 and not result.base_red
    assert not _leftovers(sandbox)


# ── 6. a flaky test counts against the card ──────────────────────────────────────────────────────

def test_a_test_that_fails_on_the_card_but_passes_on_base_counts_against_the_card(repo, tmp_path):
    _base_with(repo, {"a": _GREEN})
    agent = _Agent({"a": _RED})  # the card breaks a test that is green on base

    _, result, _ = _run(repo, tmp_path, "2007", agent)

    assert result.repair_attempts == 2 and not result.base_red
    assert "test_a" in agent.briefs[0]


# ── 7. the base checkout is removed; the card's tree is untouched ────────────────────────────────

def _leftovers(sandbox) -> list[str]:
    out = subprocess.run(["git", "worktree", "list", "--porcelain"], capture_output=True,
                         text=True, cwd=sandbox.root.parent / "repo").stdout
    return [line for line in out.splitlines()
            if line.startswith("worktree ") and "beeverforge-base-" in line]


def _state(ws) -> tuple[str, str]:
    return (_git(["rev-parse", "HEAD"], ws.path), _git(["status", "--porcelain"], ws.path))


def test_the_base_checkout_is_removed_and_the_cards_tree_untouched(repo, tmp_path):
    _base_with(repo, {"a": _RED})
    sandbox = _Recording(root=tmp_path / "wt")
    ws = sandbox.prepare(repo_path=repo, base_branch="main", branch="beeverforge/probe")
    (ws.path / "feature.py").write_text("x = 1\n")
    before = _state(ws)
    from beeverforge.contracts import ValidationResult
    failed = ValidationResult(
        name="test", command=_GATE, exit_code=1, passed=False,
        output_tail="FAILED tests/test_a.py::test_a - AssertionError\n1 failed in 0.1s\n")

    from beeverforge.orchestrator.machine import _failing_tests
    got = base_red.compare(sandbox=sandbox, ws=ws, ref="main", failing=[failed],
                           parse=_failing_tests, criteria="", timeout=120)

    assert got is not None and got.base_red == ("tests/test_a.py::test_a",)
    assert _state(ws) == before
    assert not _leftovers(sandbox)
    assert not Path(base_red._checkout_dir(ws.branch, "main")).exists()


def test_the_base_checkout_is_removed_when_the_rerun_times_out(repo, tmp_path):
    _base_with(repo, {"a": _RED})
    sandbox = _Failing("raise", root=tmp_path / "wt")
    ws = sandbox.prepare(repo_path=repo, base_branch="main", branch="beeverforge/probe")
    before = _state(ws)
    from beeverforge.contracts import ValidationResult
    from beeverforge.orchestrator.machine import _failing_tests
    failed = ValidationResult(
        name="test", command=_GATE, exit_code=1, passed=False,
        output_tail="FAILED tests/test_a.py::test_a - AssertionError\n1 failed in 0.1s\n")

    got = base_red.compare(sandbox=sandbox, ws=ws, ref="main", failing=[failed],
                           parse=_failing_tests, criteria="", timeout=120)

    assert got is None
    assert _state(ws) == before
    assert not _leftovers(sandbox)
    assert not Path(base_red._checkout_dir(ws.branch, "main")).exists()


# ── 7b. a relative interpreter in the gate, and other worktrees' records ─────────────────────────

def test_a_gate_with_a_relative_interpreter_still_reruns_on_the_base(repo, tmp_path):
    """This repo's own gate is `.venv/bin/python -m pytest`: the base checkout has no `.venv`."""
    _base_with(repo, {"a": _RED})
    gate = ".venv/bin/python -m pytest -q -p no:cacheprovider tests"

    class _WithVenv(_Agent):
        def execute(self, *, sandbox, workspace, context):
            (workspace.path / ".venv" / "bin").mkdir(parents=True)
            py = workspace.path / ".venv" / "bin" / "python"
            py.write_text(f'#!/bin/sh\nexec {sys.executable} "$@"\n')
            py.chmod(0o755)
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

    agent = _WithVenv()
    tracker = spine.FakeTracker(_ticket("2009"), assignees=["someone"])
    runner = spine._runner(repo, tracker, Manifest(validate={"test": gate},
                                                   repair_max_attempts=2), tmp_path, agent=agent)
    result = runner.run("#2009")

    assert result.state is JobState.PR_OPEN
    assert result.repair_attempts == 0 and agent.briefs == []
    assert result.base_red == ["tests/test_a.py::test_a"]


def test_the_rerun_leaves_the_record_of_another_worktree_whose_folder_is_missing(repo, tmp_path):
    _base_with(repo, {"a": _RED})
    sandbox = _Recording(root=tmp_path / "wt")
    ws = sandbox.prepare(repo_path=repo, base_branch="main", branch="beeverforge/probe")
    other = tmp_path / "other-tree"
    _git(["worktree", "add", "--detach", str(other), "main"], repo)
    import shutil
    shutil.rmtree(other)
    from beeverforge.contracts import ValidationResult
    from beeverforge.orchestrator.machine import _failing_tests
    failed = ValidationResult(
        name="test", command=_GATE, exit_code=1, passed=False,
        output_tail="FAILED tests/test_a.py::test_a - AssertionError\n1 failed in 0.1s\n")

    got = base_red.compare(sandbox=sandbox, ws=ws, ref="main", failing=[failed],
                           parse=_failing_tests, criteria="", timeout=120)

    assert got is not None
    assert str(other) in _git(["worktree", "list", "--porcelain"], repo)
    assert not any("worktree prune" in c for c in sandbox.commands)


# ── 8. upgrade: a job parked on a base-red failure resumes into the new comparison ───────────────

def test_a_job_parked_on_a_base_red_failure_resumes_into_the_new_comparison(
        repo, tmp_path, monkeypatch):
    from beeverforge.orchestrator.machine import JobRunner

    _base_with(repo, {"a": _RED})
    # the old behaviour: no comparison, so the card repairs and parks
    with monkeypatch.context() as old:
        old.setattr(JobRunner, "_compare_with_base", lambda self, *a, **k: None)
        _, parked, _ = _run(repo, tmp_path, "2008", _Agent(handle="sess-1"))
    assert parked.state is JobState.ON_HOLD and parked.resume_handle

    # what the journal recorded: a result from before `base_red` existed
    recorded = RunResult.model_validate_json(parked.model_dump_json(exclude={"base_red"}))
    assert recorded.base_red == []

    agent = _Agent(handle="sess-1")
    runner, result, _ = _run(repo, tmp_path, "2008", agent, resume_handle=recorded.resume_handle)

    assert result.state is JobState.PR_OPEN
    assert result.repair_attempts == 0 and agent.briefs == []
    assert result.base_red == ["tests/test_a.py::test_a"]
    assert "`tests/test_a.py::test_a`" in runner.forge.opened["body"]


# ── the pure parts ───────────────────────────────────────────────────────────────────────────────

def test_the_runner_is_taken_from_the_gate_and_its_other_arguments_dropped():
    assert base_red.runner_of("python -m pytest -q -n 4 --cov tests") == "python -m pytest"
    assert base_red.runner_of("cd app && pytest tests") == "pytest"
    assert base_red.runner_of("make test") is None


def test_a_summary_without_the_failed_test_is_cut_from_a_brief():
    out = ("____ test_a ____\nboom a\n____ test_c ____\nboom c\n"
           "==== short test summary info ====\nFAILED tests/t.py::test_a - x\n"
           "FAILED tests/t.py::test_c - y\n2 failed\n")
    kept = base_red.without(out, {("tests/t.py", "test_a")})
    assert "test_c" in kept and "boom c" in kept
    assert "test_a" not in kept and "boom a" not in kept


def test_the_gates_config_flags_follow_it_into_the_rerun():
    got = base_red.runner_of("python -m pytest -c ci/pytest.ini --rootdir=. -q -n 4 tests")
    assert got == "python -m pytest -c ci/pytest.ini --rootdir=."


def test_a_criterion_mentioning_a_name_in_passing_does_not_remove_the_exemption():
    assert not base_red._named("tests/test_a.py", "test_x", "the test_all.py suite and test_xy")
    assert base_red._named("tests/test_a.py", "test_x", "fix tests/test_a.py")
    assert base_red._named("tests/test_a.py", "test_x", "make test_x pass")


# ── C. a gate that starts with `cd <dir> &&` reruns from that dir inside the base checkout ───────

def test_a_gate_that_changes_directory_first_reruns_from_that_directory_on_the_base(
        repo, tmp_path):
    (repo / "app" / "tests").mkdir(parents=True)
    (repo / "app" / "pytest.ini").write_text("[pytest]\n")  # rootdir is app/: ids are relative to it
    (repo / "app" / "tests" / "test_a.py").write_text(_RED.format(n="a"))
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "an app with a red test"], repo)
    _git(["push", "origin", "main"], repo)
    gate = f"cd app && {sys.executable} -m pytest -q -p no:cacheprovider tests"
    agent = _Agent()
    tracker = spine.FakeTracker(_ticket("2010"), assignees=["someone"])
    runner = spine._runner(repo, tracker, Manifest(validate={"test": gate},
                                                   repair_max_attempts=2), tmp_path, agent=agent)

    result = runner.run("#2010")

    assert result.state is JobState.PR_OPEN
    assert result.repair_attempts == 0 and agent.briefs == []
    assert result.base_red == ["tests/test_a.py::test_a"]


def test_the_directory_a_gate_changes_to_is_read_from_the_gate_alone():
    assert base_red.workdir_of("cd app && pytest tests") == "app"
    assert base_red.workdir_of("cd app && cd sub && pytest") == "app/sub"
    assert base_red.workdir_of("pytest tests") == ""
    # a directory that leaves the tree is not one the rerun can stand in
    assert base_red.workdir_of("cd ../x && pytest") is None
    assert base_red.workdir_of("cd /abs && pytest") is None


# ── D. the base checkout is the job's own, not the branch's ──────────────────────────────────────

def test_two_projects_on_the_same_branch_and_base_get_different_checkout_directories():
    one = base_red._checkout_dir("beeverforge/7", "abc", "alpha\0#7")
    two = base_red._checkout_dir("beeverforge/7", "abc", "beta\0#7")
    again = base_red._checkout_dir("beeverforge/7", "abc", "alpha\0#7")
    assert one != two and one == again


def test_the_runner_scopes_the_checkout_by_its_project_and_its_job(repo, tmp_path, monkeypatch):
    from types import SimpleNamespace

    seen: list[str] = []
    real = base_red.compare

    def spy(**kw):
        seen.append(kw["scope"])
        return real(**kw)

    monkeypatch.setattr(base_red, "compare", spy)
    _base_with(repo, {"a": _RED})
    tracker = spine.FakeTracker(_ticket("2011"), assignees=["someone"])
    runner = spine._runner(repo, tracker, Manifest(validate={"test": _GATE},
                                                   repair_max_attempts=2), tmp_path,
                           agent=_Agent())
    runner.project = SimpleNamespace(name="alpha")

    runner.run("#2011")

    assert seen and "alpha" in seen[0] and "#2011" in seen[0]


# ── E. the review-repair pass: a card whose only red tests are base-red is not parked ────────────

def test_a_blocking_review_repair_does_not_park_a_card_whose_only_red_tests_are_base_red(
        repo, tmp_path):
    _base_with(repo, {"a": _RED})
    reviewer = spine._ScriptedReviewer([spine._rejected(), spine._approved()])
    agent = _Agent()
    tracker = spine.FakeTracker(_ticket("2012"), assignees=["someone"])
    manifest = Manifest(validate={"test": _GATE}, repair_max_attempts=2,
                        review_mode="blocking", review_repair_max_attempts=1)
    runner = spine._runner(repo, tracker, manifest, tmp_path, agent=agent, reviewer=reviewer)

    result = runner.run("#2012")

    assert reviewer.calls == 2  # reviewed, repaired once, re-reviewed
    assert result.state is JobState.PR_OPEN
    assert result.base_red == ["tests/test_a.py::test_a"]
    assert "`tests/test_a.py::test_a`" in runner.forge.opened["body"]
    assert len(agent.briefs) == 1  # the review repair's own; the gate spent none


# ── F. the rerun is given strictly less time than the gate it answers ────────────────────────────

@pytest.mark.parametrize("gate_seconds", [60, 120, 599, 600, 1800, 7200])
def test_the_rerun_timeout_is_strictly_under_the_gates_own(gate_seconds):
    got = base_red.rerun_timeout(gate_seconds)
    assert 0 < got < gate_seconds
    assert got <= base_red.RERUN_TIMEOUT


def test_a_gate_with_a_timeout_under_ten_minutes_reruns_in_less_than_it(repo, tmp_path):
    from beeverforge.contracts.manifest import Gate

    _base_with(repo, {"a": _RED})

    class _Timed(_Recording):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.timeouts: list[int] = []

        def run(self, *, workspace, command, timeout):
            if "::" in command and "pytest" in command:
                self.timeouts.append(timeout)
            return super().run(workspace=workspace, command=command, timeout=timeout)

    sandbox = _Timed(root=tmp_path / "wt")
    tracker = spine.FakeTracker(_ticket("2013"), assignees=["someone"])
    manifest = Manifest(validate={"test": Gate(command=_GATE, timeout_minutes=5)},
                        repair_max_attempts=2)
    runner = spine._runner(repo, tracker, manifest, tmp_path, agent=_Agent(), sandbox=sandbox)

    result = runner.run("#2013")

    assert result.base_red == ["tests/test_a.py::test_a"]
    assert sandbox.timeouts and all(0 < t < 300 for t in sandbox.timeouts)  # the gate has 300 s


# ── A. real conditions: the platform actions and how each fails ──────────────────────────────────

def test_a_forge_that_cannot_open_the_pull_request_holds_the_job_as_for_any_card(
        repo, tmp_path):
    """The one platform action after the comparison: open a PR with a body. Its failure is the
    forge's, in its own words, and parks the job as for any card — no repair was spent on the
    base-red test before it, and nothing merged. It was raised to the worker, which parked it; a
    hold made here keeps what was red on the base for the Resume that opens the PR (#952)."""
    _base_with(repo, {"a": _RED})

    class _Refusing(spine.FakeForge):
        def open_pr(self, **_):
            raise RuntimeError("the forge refused the pull request")

    tracker = spine.FakeTracker(_ticket("2014"), assignees=["someone"])
    agent = _Agent()
    runner = spine._runner(repo, tracker, Manifest(validate={"test": _GATE},
                                                   repair_max_attempts=2), tmp_path,
                           agent=agent, forge=_Refusing())

    result = runner.run("#2014")

    assert result.state is JobState.ON_HOLD and not result.pr_url
    assert "RuntimeError: the forge refused the pull request" in result.note.splitlines()[0]
    assert result.finished.result.base_red == ["tests/test_a.py::test_a"]
    assert agent.briefs == [] and not runner.forge.merged


# ── G. auto-merge: a gate red only on the base's own tests opens its PR and never merges ─────────

def _auto(repo, tmp_path, n, agent):
    tracker = spine.FakeTracker(_ticket(n), assignees=["someone"])
    manifest = Manifest(validate={"test": _GATE}, repair_max_attempts=2, merge_policy="auto",
                        review_mode="blocking")
    return spine._runner(repo, tracker, manifest, tmp_path, agent=agent,
                         reviewer=spine.FakeReviewer())


def test_an_auto_merge_project_merges_a_card_whose_gate_is_green(repo, tmp_path):
    """The control for the test below: this harness DOES merge, so a refusal there is the gate's."""
    _base_with(repo, {"ok": _GREEN})
    runner = _auto(repo, tmp_path, "2015", _Agent())

    runner.run("#2015")

    assert runner.forge.merged


def test_an_auto_merge_project_never_merges_a_card_whose_only_failures_are_base_red(
        repo, tmp_path):
    _base_with(repo, {"a": _RED})
    agent = _Agent()
    runner = _auto(repo, tmp_path, "2016", agent)

    result = runner.run("#2016")

    assert result.state is JobState.PR_OPEN and runner.forge.opened is not None
    assert result.base_red == ["tests/test_a.py::test_a"] and agent.briefs == []
    assert not runner.forge.merged and runner.forge.merge_calls == 0
    assert not result.auto_merge


# ── H. every other path that runs the gates again: suppression repair and the adjust pass ────────

def test_a_suppression_repair_does_not_park_a_card_whose_only_red_tests_are_base_red(
        repo, tmp_path):
    _base_with(repo, {"a": _RED})

    class _Suppresses(_Agent):
        def execute(self, *, sandbox, workspace, context):
            got = super().execute(sandbox=sandbox, workspace=workspace, context=context)
            (workspace.path / "feature.py").write_text("x = 1  # noqa: E501\n")
            return got

        def repair(self, *, sandbox, workspace, context, failure_log, **_):
            (workspace.path / "feature.py").write_text("x = 1\n")  # the suppression goes
            return super().repair(sandbox=sandbox, workspace=workspace, context=context,
                                  failure_log=failure_log)

    agent = _Suppresses()
    runner, result, _ = _run(repo, tmp_path, "2017", agent)

    assert len(agent.briefs) == 1 and "suppression" in agent.briefs[0].lower()
    assert result.state is JobState.PR_OPEN, result.note
    assert result.base_red == ["tests/test_a.py::test_a"]
    assert "`tests/test_a.py::test_a`" in runner.forge.opened["body"]
    assert not runner.forge.merged


def _an_open_pull_request(repo: Path) -> str:
    """The card's first pass, already on the forge as `beeverforge/9`."""
    _git(["checkout", "-b", "beeverforge/9"], repo)
    (repo / "feature.py").write_text("x = 1\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "the first pass"], repo)
    _git(["push", "-u", "origin", "beeverforge/9"], repo)
    _git(["checkout", "main"], repo)
    _git(["branch", "-D", "beeverforge/9"], repo)
    return _on_the_forge(repo)


def _on_the_forge(repo: Path) -> str:
    return subprocess.run(
        ["git", "--git-dir", str(repo.parent / "origin.git"), "rev-parse", "beeverforge/9"],
        check=True, capture_output=True, text=True).stdout.strip()


class _Adjusts:
    """An adjust pass: writes `button.py`, and per `card_tests` tests of its own; records briefs."""

    def __init__(self, card_tests: dict[str, str] | None = None):
        self.card_tests = card_tests or {}
        self.briefs: list[str] = []

    def repair(self, *, sandbox, workspace, context, failure_log, **_):
        self.briefs.append(failure_log)
        if len(self.briefs) == 1:
            (workspace.path / "button.py").write_text("SIDE = 'right'\n")
            for name, body in self.card_tests.items():
                (workspace.path / "tests" / f"test_{name}.py").write_text(body.format(n=name))
        return AgentRunResult(ok=True, summary=f"pass {len(self.briefs)}", cost_usd=0.01)


def _adjust(repo, tmp_path, agent):
    tracker = spine.FakeTracker(spine._sizing_ticket_id("#9"))
    runner = spine._runner(repo, tracker, Manifest(validate={"test": _GATE},
                                                   repair_max_attempts=2), tmp_path,
                           agent=agent, forge=spine.FakeForge())
    return runner, runner.repair_ci("#9", "put the button on the right",
                                    pr_url="https://forge/pr/1", human=True)


def test_an_adjust_pass_red_only_on_base_red_tests_spends_no_repair_and_is_pushed(
        repo, tmp_path):
    _base_with(repo, {"a": _RED})
    first = _an_open_pull_request(repo)
    agent = _Adjusts()

    runner, got = _adjust(repo, tmp_path, agent)

    assert len(agent.briefs) == 1, "a gate repair was spent on a test red on the base"
    assert got.state is JobState.PR_OPEN, got.note
    assert _on_the_forge(repo) != first
    assert got.base_red == ["tests/test_a.py::test_a"]
    # a red gate never merges itself: the watch is told a person decides, and a merge armed on
    # the pull request before is withdrawn
    assert not got.auto_merge and not runner.forge.merged
    assert runner.forge.auto_merge_disabled


def test_an_adjust_gate_repair_brief_names_only_what_the_card_owes(repo, tmp_path):
    _base_with(repo, {"a": _RED})
    _an_open_pull_request(repo)
    agent = _Adjusts({"c": _RED})

    _, got = _adjust(repo, tmp_path, agent)

    repairs = agent.briefs[1:]
    assert len(repairs) == 2  # C stays red: the budget goes on C, and only on C
    for brief in repairs:
        assert "test_c" in brief and "test_a" not in brief
    assert got.state is JobState.ON_HOLD


# ── I. a gate whose output was cut names fewer failures than it counts: unknown, so failed ───────

_CUT = "FAILED tests/test_a.py::test_a - AssertionError\n2 failed in 0.1s\n"


def test_a_cut_summary_that_names_fewer_tests_than_it_counts_is_no_reading():
    from beeverforge.orchestrator.machine import _failing_tests

    assert _failing_tests(_CUT) == set()


def test_a_cut_summary_is_no_comparison(repo, tmp_path):
    from beeverforge.contracts import ValidationResult
    from beeverforge.orchestrator.machine import _failing_tests

    _base_with(repo, {"a": _RED, "b": _RED})
    sandbox = _Recording(root=tmp_path / "wt")
    ws = sandbox.prepare(repo_path=repo, base_branch="main", branch="beeverforge/probe")
    cut = ValidationResult(name="test", command=_GATE, exit_code=1, passed=False,
                           output_tail=_CUT)

    got = base_red.compare(sandbox=sandbox, ws=ws, ref="main", failing=[cut],
                           parse=_failing_tests, criteria="", timeout=120)

    assert got is None
    assert not [c for c in sandbox.commands if "pytest" in c and "::" in c]  # nothing rerun


def test_a_card_whose_gate_output_was_cut_is_treated_as_failed(repo, tmp_path):
    """Both tests are red on the base, but the gate's tail lost one of their summary lines: the
    comparison cannot say every failure is the base's, so the card is repaired and held as today."""
    _base_with(repo, {"a": _RED, "b": _RED})

    class _CutsTheTail(_Recording):
        def run(self, *, workspace, command, timeout):
            rc, out = super().run(workspace=workspace, command=command, timeout=timeout)
            if "::" not in command and "pytest" in command:
                out = "\n".join(line for line in out.splitlines()
                                if not line.startswith("FAILED tests/test_b.py"))
            return rc, out

    agent = _Agent()
    _, result, _ = _run(repo, tmp_path, "2018", agent,
                        sandbox=_CutsTheTail(root=tmp_path / "wt"))

    assert result.state is JobState.ON_HOLD
    assert result.repair_attempts == 2 and not result.base_red
