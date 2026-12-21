"""A job that stops after a repair pass keeps what the agent wrote (#449).

#11 made the first gate park commit the work, push the job's branch and carry a resume handle. The
holds behind it did none of that: the cost ceiling reached in the gate repairs, a suppression or a
review repair that left a gate red, a CI repair whose agent stopped, and a refused agent credential.
The work was then on the worker's local branch until the worktree was removed, and Resume started
from the base.

Git and the worktree are real. Only the forge, the tracker and the two models are faked.
"""

from __future__ import annotations

import ast
import runpy
import subprocess
from pathlib import Path

import pytest
import test_walking_skeleton as spine

from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    Finding,
    JobState,
    Manifest,
    ReviewResult,
    Ticket,
)
from beeverforge.techlead.classify import REQUIREMENT, classify
from tests.the_tree_read_once import parsed

# each compares a red gate with the base, in a checkout two workers would share (tests/conftest.py)
pytestmark = pytest.mark.usefixtures("a_temp_directory_of_its_own")

repo = spine.repo

BRANCH = "beeverforge/9"
PR = "https://forge/pr/1"
ON_THE_BRANCH = f"The work is on branch `{BRANCH}`: Resume continues it"

#: red while `broken` is in the tree, so each pass decides what the gate says next — in words that
#: read as a service's limit, which a hold must not be classified by
GATE = "test ! -f broken || { echo 'FAILED tests/test_x.py::test_y - rate limit exceeded'; exit 1; }"


class _Recording(WorktreeSandbox):
    """The real box, recording each push of the job's branch before it makes it."""

    def __init__(self, root) -> None:
        super().__init__(root=root)
        self.published: list[str] = []

    def publish_branch(self, *, workspace, remote_url=None) -> None:
        self.published.append(workspace.branch)
        super().publish_branch(workspace=workspace, remote_url=remote_url)


class _Agent:
    """Writes `feature.py`, and in every later pass does `then` and returns its result."""

    def __init__(self, then=None, *, first: str = "VALUE = 42\n", broken: bool = False) -> None:
        self.then, self.first, self.broken, self.contexts = then, first, broken, []

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        self.contexts.append(context)
        (workspace.path / "feature.py").write_text(self.first)
        if self.broken:
            (workspace.path / "broken").write_text("x\n")
        return AgentRunResult(ok=True, summary="wrote it", cost_usd=0.01, resume_handle="s-1")

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return self.then(workspace.path)


class _Rejects:
    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        return ReviewResult(decision="rejected", score=40, summary="no", findings=[
            Finding(severity="high", description="say why", file="feature.py")])


class _AuthStopped:
    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        return ReviewResult(decision="rejected", score=0, summary="", pause_reason="auth")


def _wrote(path, *, broken: bool, **result) -> AgentRunResult:
    (path / "partial.txt").write_text("what the pass wrote\n")
    if broken:
        (path / "broken").write_text("x\n")
    return AgentRunResult(**{"ok": True, "summary": "did it", "cost_usd": 0.02,
                             "resume_handle": "s-2", **result})


def _job(repo, tmp_path, agent, *, reviewer=None, forge=None, **manifest):
    tracker = spine.FakeTracker(
        Ticket(id="#9", title="feature", objective="add a feature", repo="o/app",
               acceptance_criteria=[AcceptanceCriterion(text="VALUE exists")]),
        assignees=["someone"])
    box = _Recording(tmp_path / "wt")
    runner = spine._runner(
        repo, tracker, Manifest(validate={"test": GATE, "security": "true"}, **manifest), tmp_path,
        agent=agent, reviewer=reviewer, sandbox=box, forge=forge)
    return runner, tracker, box


def _on_the_forge(tmp_path, path: str, branch: str = BRANCH) -> bool:
    return subprocess.run(["git", "-C", str(tmp_path / "origin.git"), "cat-file", "-e",
                           f"refs/heads/{branch}:{path}"], capture_output=True).returncode == 0


# ── the holds of a job with no pull request yet ──────────────────────────────────────────────────

def _the_cost_ceiling(repo, tmp_path):
    agent = _Agent(lambda p: _wrote(p, broken=True, cost_usd=5.0), broken=True)
    return _job(repo, tmp_path, agent, max_cost_usd=1.0)


def _a_suppression_repair(repo, tmp_path, **manifest):
    agent = _Agent(lambda p: _wrote(p, broken=True), first="VALUE = 42  # type: ignore\n")
    return _job(repo, tmp_path, agent, **manifest)


def _a_review_repair(repo, tmp_path, **manifest):
    return _job(repo, tmp_path, _Agent(lambda p: _wrote(p, broken=True)), reviewer=_Rejects(),
                review_mode="blocking", **manifest)


def _a_refused_credential(repo, tmp_path):
    agent = _Agent(lambda p: _wrote(p, broken=True, ok=False, pause_reason="auth"), broken=True)
    return _job(repo, tmp_path, agent)


HOLDS = [(_the_cost_ceiling, "cost ceiling reached"),
         (_a_suppression_repair, "suppression-repair 1 broke a gate"),
         (_a_review_repair, "review-repair 1 broke a gate"),
         (_a_refused_credential, "agent auth failed")]


@pytest.mark.parametrize(("job", "starts"), HOLDS, ids=[h[0].__name__[1:] for h in HOLDS])
def test_the_hold_pushes_the_work_and_its_resume_continues_it(repo, tmp_path, job, starts):
    runner, tracker, box = job(repo, tmp_path)

    result = runner.run("#9")

    assert result.state is JobState.ON_HOLD and result.note.startswith(starts), result.note
    assert box.published == [BRANCH], box.published
    assert _on_the_forge(tmp_path, "partial.txt"), "the last pass's work is not on the forge"
    assert result.resume_handle == "s-2", "a Resume would start from the base"
    assert any(ON_THE_BRANCH in c for c in tracker.comments), tracker.comments


@pytest.mark.parametrize("job", [_a_suppression_repair, _a_review_repair],
                         ids=["suppression", "review"])
def test_with_no_repair_left_the_resume_continues_the_pass_that_broke_the_gate(repo, tmp_path, job):
    runner, _, _ = job(repo, tmp_path, repair_max_attempts=0)

    result = runner.run("#9")

    assert "No repair pass was made" in result.note and result.resume_handle == "s-2", result.note


def test_a_credential_refused_while_the_review_reads_keeps_the_work_too(repo, tmp_path):
    """The reviewer has no session to hand on, so the handle is the branch alone."""
    runner, _, box = _job(repo, tmp_path, _Agent(), reviewer=_AuthStopped())

    result = runner.run("#9")

    assert result.note == "agent auth failed" and box.published == [BRANCH]
    assert result.resume_handle, "a Resume would start from the base"
    resumed = _Agent()
    runner, _, _ = _job(repo, tmp_path, resumed)
    runner.run("#9", resume_handle=result.resume_handle)
    assert _on_the_forge(tmp_path, "feature.py")


def test_the_cost_hold_names_the_gate_that_is_still_red_and_stays_the_tickets(repo, tmp_path):
    runner, _, _ = _the_cost_ceiling(repo, tmp_path)

    result = runner.run("#9")

    assert "`test` exited 1" in result.note and "tests/test_x.py::test_y" in result.note
    verdict = classify(result.note, state=result.state.value, cause=result.hold_cause)
    assert verdict.cause == REQUIREMENT, "what the gate printed decides whose problem it is"




# ── every place that keeps the work has a mutation row of its own ────────────────────────────────

ROOT = Path(__file__).resolve().parents[1]
MACHINE = "beeverforge/orchestrator/machine.py"
MUTATIONS_449 = ROOT / "tools" / "mutations" / "449_a_hold_after_a_repair_keeps_the_work.py"

#: Every `self._kept_for_a_hold(` call in machine.py, by the method that holds it. A new place
#: fails here until it is named and has a row in the 449 plan that cuts it.
KEEP_CALL_SITES = {"run": 1, "_park_on_a_red_gate": 1, "_paused": 1}


def _method_spans() -> list[tuple[str, int, int]]:
    spans: list[tuple[str, int, int]] = []

    class Methods(ast.NodeVisitor):
        def __init__(self) -> None:
            self.names: list[str] = []

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self.visit_FunctionDef(node)

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self.names.append(node.name)
            spans.append((".".join(self.names), node.lineno, node.end_lineno or node.lineno))
            self.generic_visit(node)
            self.names.pop()

    Methods().visit(parsed(MACHINE))
    return spans


def _keep_call_sites() -> dict[str, int]:
    calls: dict[str, int] = {}

    class Calls(ast.NodeVisitor):
        def __init__(self) -> None:
            self.names: list[str] = []

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self.visit_FunctionDef(node)

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self.names.append(node.name)
            self.generic_visit(node)
            self.names.pop()

        def visit_Call(self, node: ast.Call) -> None:
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "_kept_for_a_hold":
                where = ".".join(self.names)
                calls[where] = calls.get(where, 0) + 1
            self.generic_visit(node)

    Calls().visit(parsed(MACHINE))
    return calls


def test_every_keep_call_has_a_mutation_row_of_its_own():
    """Every `_kept_for_a_hold` call in machine.py has a row in the 449 plan that cuts it."""
    assert _keep_call_sites() == KEEP_CALL_SITES, (
        "a new `_kept_for_a_hold` call in machine.py: name its method here and give it a row "
        "in tools/mutations/449_a_hold_after_a_repair_keeps_the_work.py")
    source = (ROOT / MACHINE).read_text(encoding="utf-8")
    spans = _method_spans()
    rows = runpy.run_path(str(MUTATIONS_449))["MUTATIONS"]
    covered: dict[str, int] = {}
    for label, rel, old, *_ in rows:
        if rel != MACHINE or "_kept_for_a_hold" not in old:
            continue
        assert old in source, f"row [{label}] is not an anchor of machine.py"
        at = source[:source.index(old)].count("\n") + 1
        holder = next((name for name, first, last in spans if first <= at <= last), "")
        covered[holder] = covered.get(holder, 0) + 1
    assert covered == KEEP_CALL_SITES, (
        "the 449 plan does not cut one `_kept_for_a_hold` call per method: "
        f"covered {covered}, calls {KEEP_CALL_SITES}")


# ── the CI repair of an open pull request ────────────────────────────────────────────────────────

def _an_open_pull_request(repo, tmp_path, then, *, forge=None):
    forge = forge or spine.FakeForge()
    runner, tracker, box = _job(repo, tmp_path, _Agent(then), forge=forge)
    first = runner.run("#9")
    assert first.state is JobState.PR_OPEN, first.note
    box.published.clear()
    return runner, tracker, box, forge


def _is_still_the_stop_it_was(result) -> bool:
    """The CI repair's hold declares no cause, so its whole note is read for one: where the work is
    must not decide it."""
    bare = classify(result.note.splitlines()[0])
    read = classify(result.note)
    return (read.cause, read.detail) == (bare.cause, bare.detail)


STOPS = [({"ok": False, "summary": "turn cap"}, "ci-repair agent stopped"),
         ({"ok": False, "pause_reason": "auth"}, "agent auth failed")]
stops = pytest.mark.parametrize(("stopped", "starts"), STOPS, ids=["stopped", "credential"])


@stops
@pytest.mark.parametrize("human", [False, True], ids=["a check's", "a person's"])
def test_a_pass_that_stopped_leaves_an_open_pull_request_as_it_was_and_the_card_says_so(
        repo, tmp_path, stopped, starts, human):
    """The next read starts from the checks of the commit the pull request has (#1205)."""
    runner, tracker, box, forge = _an_open_pull_request(
        repo, tmp_path, lambda p: _wrote(p, broken=False, **stopped))

    result = runner.repair_ci("#9", "CI failed: test_x broke", pr_url=PR, human=human)

    assert result.state is JobState.ON_HOLD and result.note.startswith(starts), result.note
    assert box.published == [] and not _on_the_forge(tmp_path, "partial.txt")
    assert not forge.auto_merge_disabled
    assert result.resume_handle is None and result.code_changed is False
    assert _is_still_the_stop_it_was(result), result.note
    assert any("Nothing was pushed: the pass did not finish" in c for c in tracker.comments), (
        tracker.comments)


@pytest.mark.parametrize("human", [False, True], ids=["a check's", "a person's"])
def test_a_limit_pause_in_a_pass_on_an_open_pull_request_pushes_nothing(repo, tmp_path, human):
    """A usage limit is an unfinished pass too: nothing of it goes over the pull request."""
    runner, tracker, box, forge = _an_open_pull_request(
        repo, tmp_path,
        lambda p: _wrote(p, broken=False, ok=False, pause_reason="rate_limit",
                         retry_at="2026-12-20T01:00:00Z"))

    result = runner.repair_ci("#9", "CI failed: test_x broke", pr_url=PR, human=human)

    assert result.state is JobState.PAUSED and result.note.startswith("rate limited")
    assert box.published == [] and not _on_the_forge(tmp_path, "partial.txt")
    assert not forge.auto_merge_disabled
    assert result.resume_handle is None and result.code_changed is False
    assert any("Nothing was pushed: the pass did not finish" in c for c in tracker.comments), (
        tracker.comments)


def test_a_credential_refused_in_an_adjusts_gate_repair_says_the_same(repo, tmp_path):
    """The adjust finished and left the gate red; the pass that mends it was refused."""
    passes = iter([{}, {"ok": False, "pause_reason": "auth"}])
    runner, tracker, box, _ = _an_open_pull_request(
        repo, tmp_path, lambda p: _wrote(p, broken=True, **next(passes)))

    result = runner.repair_ci("#9", "please change it", pr_url=PR, human=True)

    assert result.state is JobState.ON_HOLD and result.note == "agent auth failed", result.note
    assert box.published == [] and not _on_the_forge(tmp_path, "partial.txt")
    assert any("Nothing was pushed: the pass did not finish" in c for c in tracker.comments), (
        tracker.comments)


def test_a_limit_pause_in_an_adjusts_gate_repair_says_the_same(repo, tmp_path):
    """The adjust finished and left the gate red; the pass that mends it hit the limit."""
    passes = iter([{}, {"ok": False, "pause_reason": "rate_limit",
                        "retry_at": "2026-12-20T01:00:00Z"}])
    runner, tracker, box, _ = _an_open_pull_request(
        repo, tmp_path, lambda p: _wrote(p, broken=True, **next(passes)))

    result = runner.repair_ci("#9", "please change it", pr_url=PR, human=True)

    assert result.state is JobState.PAUSED and result.note.startswith("rate limited")
    assert box.published == [] and not _on_the_forge(tmp_path, "partial.txt")
    assert result.resume_handle is None
    assert any("Nothing was pushed: the pass did not finish" in c for c in tracker.comments), (
        tracker.comments)


class _ItsBaseMoves(spine.FakeForge):
    """Somebody merges into the base while the job opens its pull request."""

    def __init__(self, repo, **files: str) -> None:
        super().__init__()
        self.repo, self.files = repo, files

    def open_pr(self, **asked) -> str:
        for name, text in self.files.items():
            (self.repo / name.replace("_py", ".py")).write_text(text)
        for args in (["add", "-A"], ["commit", "-q", "-m", "somebody else's"],
                     ["push", "-q", "origin", "HEAD:main"]):
            subprocess.run(["git", "-c", "user.name=p", "-c", "user.email=p@p.dev", *args],
                           cwd=self.repo, check=True, capture_output=True)
        return super().open_pr(**asked)


@pytest.mark.parametrize("files", [{"broken": "x\n"}, {"feature_py": "VALUE = 'theirs'\n"}],
                         ids=["a red rebase", "a conflict"])
def test_a_limit_pause_before_the_merge_leaves_the_pull_request_as_it_was(repo, tmp_path, files):
    agent = _Agent(lambda p: _wrote(p, broken=False, ok=False, pause_reason="rate_limit",
                                    retry_at="2026-12-20T01:00:00Z"))
    runner, tracker, box = _job(repo, tmp_path, agent, forge=_ItsBaseMoves(repo, **files),
                                merge_policy="auto", review_mode="advisory")

    result = runner.run("#9")

    assert result.state is JobState.PAUSED and result.note.startswith("rate limited")
    assert box.published == [BRANCH], "more than the pull request's own commit was pushed"
    assert not _on_the_forge(tmp_path, "partial.txt")
    assert result.resume_handle == "s-2", "the paused pass's session was dropped"
    assert any("Nothing was pushed: the pass did not finish" in c for c in tracker.comments), (
        tracker.comments)


@pytest.mark.parametrize("files", [{"broken": "x\n"}, {"feature_py": "VALUE = 'theirs'\n"}],
                         ids=["a red rebase", "a conflict"])
def test_a_credential_refused_before_the_merge_leaves_the_pull_request_as_it_was(repo, tmp_path,
                                                                                 files):
    """The pass is made on the rebased branch of a pull request that is open: pushed unfinished, it
    put there what no gate and no review had read."""
    agent = _Agent(lambda p: _wrote(p, broken=False, ok=False, pause_reason="auth"))
    runner, tracker, box = _job(repo, tmp_path, agent, forge=_ItsBaseMoves(repo, **files),
                                merge_policy="auto", review_mode="advisory")

    result = runner.run("#9")

    assert result.state is JobState.ON_HOLD and result.note == "agent auth failed", result.note
    assert box.published == [BRANCH], "more than the pull request's own commit was pushed"
    assert not _on_the_forge(tmp_path, "partial.txt")
    assert any("Nothing was pushed: the pass did not finish" in c for c in tracker.comments), (
        tracker.comments)
