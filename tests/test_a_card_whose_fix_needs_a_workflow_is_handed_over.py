"""A card whose fix needs a workflow file is handed over, not repaired in a loop (#1122, part a).

THE BOT MAY NOT PUSH `.github/workflows/**`, so `_commit` drops what the agent wrote there. Before
this, the drop was a to-do in the pull request body and the job went on: the gate ran on a tree
without the change, failed on tests that read the workflow, and the repair loop spent its budget on
a failure no edit of the code could settle (#656, #883, #982).

These tests drive `JobRunner.run` with the walking-skeleton harness: a real `WorktreeSandbox`, a
bare origin, and gates that are real shell commands.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import test_walking_skeleton as spine

from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)
from beeverforge.orchestrator import machine

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ".github/workflows/nightly.yml"
NEW_WORKFLOW = ".github/workflows/visual.yml"

#: what pytest prints at the end of a red run, written by `printf` so no line is a substring of
#: the command itself
_RED = ("printf 'FAILED tests/test_pin.py::test_shape - AssertionError\\n"
        "1 failed in 0.01s\\n'; exit 1")


def _git(args: list[str], cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """The spine's repository (its bare origin included), with one tracked workflow added on
    `main`."""
    r = spine.repo.__wrapped__(tmp_path)
    (r / ".github" / "workflows").mkdir(parents=True)
    (r / WORKFLOW).write_text("name: nightly\non: [push]\njobs: {}\n")
    _git(["add", "-A"], r)
    _git(["commit", "-m", "workflow"], r)
    _git(["push", "origin", "main"], r)
    return r


class _WorkflowAgent:
    """Edits the tracked workflow, adds a new one, writes real code and a test with `test_body`,
    and counts its repair passes."""

    def __init__(self, test_body: str = "") -> None:
        self.test_body = test_body
        self.repairs = 0

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        root = workspace.path
        (root / WORKFLOW).write_text("name: nightly\non: [push]\njobs: {}\n# the new step\n")
        (root / NEW_WORKFLOW).write_text("name: visual\non: [push]\n")
        (root / "feature.py").write_text("x = 1\n")
        if self.test_body:
            (root / "tests").mkdir(exist_ok=True)
            (root / "tests" / "test_pin.py").write_text(self.test_body)
        return AgentRunResult(ok=True, cost_usd=0.01, actions=["Edit: workflow"])

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        self.repairs += 1
        # each pass writes something: no other follows one that changed nothing
        (workspace.path / "notes.txt").write_text(f"pass {self.repairs}\n")
        return AgentRunResult(ok=True, cost_usd=0.01)


def _ticket(n: str) -> Ticket:
    return Ticket(id=f"#{n}", title="nightly", objective="change the nightly workflow", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text="the nightly workflow runs it")])


def _run(repo: Path, tmp_path: Path, n: str, validate: dict, agent: _WorkflowAgent):
    tracker = spine.FakeTracker(_ticket(n), assignees=["someone"])
    # red for the card and green on its base: what is red there too is the main line's
    manifest = Manifest(validate={n: spine.of_the_card(g) for n, g in validate.items()},
                        repair_max_attempts=2)
    runner = spine._runner(repo, tracker, manifest, tmp_path, agent=agent)
    return runner, runner.run(f"#{n}"), tracker


def _patch_in(body: str) -> str:
    """The diff block of the pull request's section for the dropped workflow changes."""
    section = body.split("## ⚠️ CI/workflow changes NOT included", 1)[1]
    m = re.search(r"^(`{3,})diff\n(.*?)\n\1$", section, re.S | re.M)
    assert m, f"no fenced diff in the section:\n{section}"
    return m.group(2) + "\n"


# ── 1. the dropped diff is kept and travels with the pull request ────────────────────────────────

def test_the_pull_request_carries_the_dropped_diff_as_a_patch_git_apply_accepts(repo, tmp_path):
    runner, result, _ = _run(repo, tmp_path, "1201", {"test": "true"}, _WorkflowAgent())

    assert result.state is JobState.PR_OPEN
    body = runner.forge.opened["body"]
    patch = _patch_in(body)
    # the modification AND the new file are both in it
    assert WORKFLOW in patch and NEW_WORKFLOW in patch and "new file mode" in patch

    # …and it applies, as written, on the base branch
    check = tmp_path / "base-checkout"
    _git(["clone", "-q", "-b", "main", str(tmp_path / "origin.git"), str(check)], tmp_path)
    (check / "the.patch").write_text(patch)
    subprocess.run(["git", "apply", "--check", "the.patch"], cwd=check, check=True,
                   capture_output=True)
    subprocess.run(["git", "apply", "the.patch"], cwd=check, check=True, capture_output=True)
    assert "# the new step" in (check / WORKFLOW).read_text()
    assert (check / NEW_WORKFLOW).read_text() == "name: visual\non: [push]\n"
    # the commit itself still carries no workflow change
    _git(["fetch", "-q", "origin", result.branch], check)
    changed = _git(["diff", "--name-only", "main", "FETCH_HEAD"], check).split()
    assert "feature.py" in changed
    assert not [f for f in changed if f.startswith(".github/workflows")]


def test_a_patch_holding_a_code_fence_still_sits_in_one_block(repo, tmp_path):
    class _Fenced(_WorkflowAgent):
        def execute(self, *, sandbox, workspace, context):
            out = super().execute(sandbox=sandbox, workspace=workspace, context=context)
            (workspace.path / NEW_WORKFLOW).write_text("# ```\n# ````\nname: visual\n")
            return out

    runner, _, _ = _run(repo, tmp_path, "1202", {"test": "true"}, _Fenced())

    patch = _patch_in(runner.forge.opened["body"])
    assert "+# ````" in patch


# ── 2. a gate that fails only on tests reading a dropped path parks, with no repair ──────────────

_READS_THE_WORKFLOW = (f'from pathlib import Path\nTEXT = Path("{WORKFLOW}").read_text()\n\n\n'
                       "def test_shape():\n    assert 'x' in TEXT\n")
_READS_NOTHING_OF_IT = "def test_shape():\n    assert 1 == 2\n"


def test_a_gate_failing_only_on_tests_that_read_a_dropped_path_parks_at_once(repo, tmp_path):
    counter = tmp_path / "gate-runs"
    gate = f"echo run >> {counter}; {_RED}"
    agent = _WorkflowAgent(_READS_THE_WORKFLOW)

    _, result, tracker = _run(repo, tmp_path, "1203", {"test": gate}, agent)

    assert result.state is JobState.NEEDS_WORKFLOW_CHANGE
    assert result.repair_attempts == 0 and agent.repairs == 0
    assert counter.read_text().count("run") == 1, "a second gate run"
    assert result.pr_url is None
    # the person is told which files, and is handed the patch
    note = result.note or ""
    assert WORKFLOW in note and NEW_WORKFLOW in note
    comment = [c for c in tracker.comments if WORKFLOW in c]
    assert comment, tracker.comments
    assert "```diff" in "\n".join(tracker.comments) and "# the new step" in "\n".join(
        tracker.comments)
    # the work is not lost: it is on the branch
    assert result.branch


def test_a_gate_failing_on_a_test_that_reads_no_dropped_path_still_repairs(repo, tmp_path):
    agent = _WorkflowAgent(_READS_NOTHING_OF_IT)

    _, result, _ = _run(repo, tmp_path, "1204", {"test": _RED}, agent)

    assert result.state is JobState.ON_HOLD
    assert agent.repairs == 2 and result.repair_attempts == 2


def test_one_failing_test_that_reads_nothing_of_it_keeps_the_repair_loop(repo, tmp_path):
    gate = ("printf 'FAILED tests/test_pin.py::a - x\\nFAILED tests/test_other.py::b - x\\n"
            "2 failed in 0.01s\\n'; exit 1")
    agent = _WorkflowAgent(_READS_THE_WORKFLOW)

    class _Two(_WorkflowAgent):
        def execute(self, **kw):
            out = super().execute(**kw)
            (kw["workspace"].path / "tests" / "test_other.py").write_text("x = 1\n")
            return out

    agent = _Two(_READS_THE_WORKFLOW)
    _, result, _ = _run(repo, tmp_path, "1205", {"test": gate}, agent)

    assert result.state is JobState.ON_HOLD and agent.repairs == 2


def test_a_summary_that_counts_more_failures_than_it_names_is_not_read_as_all_of_them(
        repo, tmp_path):
    gate = ("printf 'FAILED tests/test_pin.py::a - x\\n3 failed in 0.01s\\n'; exit 1")
    agent = _WorkflowAgent(_READS_THE_WORKFLOW)

    _, result, _ = _run(repo, tmp_path, "1206", {"test": gate}, agent)

    assert result.state is JobState.ON_HOLD and agent.repairs == 2


def test_a_gate_that_prints_no_test_names_keeps_the_repair_loop(repo, tmp_path):
    agent = _WorkflowAgent(_READS_THE_WORKFLOW)

    _, result, _ = _run(repo, tmp_path, "1207", {"test": "echo boom; exit 1"}, agent)

    assert result.state is JobState.ON_HOLD and agent.repairs == 2


# ── 3. the new state is a known one, a park the card keeps ───────────────────────────────────────

def test_the_new_state_is_a_park_a_person_answers():
    from beeverforge.adapters.tracker.base import STATE_KEYS
    from beeverforge.contracts.state import KEEPS_ITS_CLAIM
    from beeverforge.floor.words import STATES
    from beeverforge.lifecycle.handed_back import OUTCOMES
    from beeverforge.lifecycle.table import CardEvent

    state = JobState.NEEDS_WORKFLOW_CHANGE
    assert state in KEEPS_ITS_CLAIM
    assert OUTCOMES[state] is CardEvent.PARKED
    assert STATE_KEYS[state] == "needs_action"
    assert state.value in STATES


# ── 4. the strip still runs, and the executor still may not edit a workflow ──────────────────────

def test_the_strip_still_runs_and_the_executor_role_still_forbids_the_edit():
    src = __import__("inspect").getsource(machine.JobRunner._commit)
    assert "git checkout -- .github/workflows" in src
    assert "git clean -fdq .github/workflows" in src
    assert src.index("git checkout -- .github/workflows") < src.index("git commit")

    role = (ROOT / "beeverforge" / "org_defaults" / "roles" / "executor.md").read_text()
    assert "Never touch `.github/workflows/`" in role
    assert "human-only" in role


# ── 5. the match is per failing TEST, and by the dropped path as a path (review of #1133) ────────

def _red(*names: str) -> str:
    lines = "".join(f"FAILED {n} - AssertionError\\n" for n in names)
    return f"printf '{lines}{len(names)} failed in 0.01s\\n'; exit 1"


_ONE_READS_ONE_DOES_NOT = _READS_THE_WORKFLOW + "\n\ndef test_unrelated():\n    assert 1 == 2\n"


def test_an_unrelated_failure_inside_a_file_that_names_the_workflow_keeps_the_repair_loop(
        repo, tmp_path):
    agent = _WorkflowAgent(_ONE_READS_ONE_DOES_NOT)

    _, result, _ = _run(repo, tmp_path, "1210", {"test": _red("tests/test_pin.py::test_unrelated")},
                        agent)

    assert result.state is JobState.ON_HOLD and agent.repairs == 2


def test_one_failing_test_that_reads_it_beside_one_that_does_not_keeps_the_repair_loop(
        repo, tmp_path):
    agent = _WorkflowAgent(_ONE_READS_ONE_DOES_NOT)
    gate = _red("tests/test_pin.py::test_shape", "tests/test_pin.py::test_unrelated")

    _, result, _ = _run(repo, tmp_path, "1219", {"test": gate}, agent)

    assert result.state is JobState.ON_HOLD and agent.repairs == 2


def test_the_test_that_reads_it_parks_even_when_an_unrelated_one_shares_its_file(repo, tmp_path):
    agent = _WorkflowAgent(_ONE_READS_ONE_DOES_NOT)

    _, result, _ = _run(repo, tmp_path, "1211", {"test": _red("tests/test_pin.py::test_shape")},
                        agent)

    assert result.state is JobState.NEEDS_WORKFLOW_CHANGE and agent.repairs == 0


def test_a_file_name_alone_is_not_a_read_of_the_dropped_path(repo, tmp_path):
    body = ('from pathlib import Path\n\n\ndef test_shape():\n'
            '    assert Path("elsewhere/nightly.yml").name == "other"\n')
    agent = _WorkflowAgent(body)

    _, result, _ = _run(repo, tmp_path, "1212", {"test": _red("tests/test_pin.py::test_shape")},
                        agent)

    assert result.state is JobState.ON_HOLD and agent.repairs == 2


def test_a_path_built_from_segments_through_module_constants_is_a_read(repo, tmp_path):
    body = ('from pathlib import Path\n\nROOT = Path(__file__).resolve().parent.parent\n'
            'WORKFLOWS = ROOT / ".github" / "workflows"\nWORKFLOW = WORKFLOWS / "nightly.yml"\n\n\n'
            'def _text():\n    return WORKFLOW.read_text()\n\n\n'
            'class TestPin:\n    def test_shape(self):\n        assert "x" in _text()\n')
    agent = _WorkflowAgent(body)

    _, result, _ = _run(repo, tmp_path, "1213",
                        {"test": _red("tests/test_pin.py::TestPin::test_shape")}, agent)

    assert result.state is JobState.NEEDS_WORKFLOW_CHANGE and agent.repairs == 0


def test_a_module_that_fails_to_import_over_a_dropped_path_is_a_read(repo, tmp_path):
    gate = "printf 'ERROR tests/test_pin.py - FileNotFoundError\\n1 error in 0.01s\\n'; exit 1"
    body = ('from pathlib import Path\nTEXT = Path(".github/workflows/nightly.yml").read_text()\n'
            'def test_ok():\n    assert TEXT\n')

    _, result, _ = _run(repo, tmp_path, "1214", {"test": gate}, _WorkflowAgent(body))

    assert result.state is JobState.NEEDS_WORKFLOW_CHANGE


# ── 6. the panel flags the park, and the box hands it back ───────────────────────────────────────

def test_the_panel_flags_the_new_state_as_one_that_waits_for_a_person():
    from beeverforge.runtime.temporal.vocabulary import ATTENTION_STATES

    assert JobState.NEEDS_WORKFLOW_CHANGE.value in ATTENTION_STATES


def test_every_park_a_person_answers_is_in_the_attention_states():
    from beeverforge.contracts.state import KEEPS_ITS_CLAIM
    from beeverforge.runtime.temporal.vocabulary import ATTENTION_STATES

    missing = [s.value for s in KEEPS_ITS_CLAIM
               if s is not JobState.CLAIMED_ELSEWHERE and s.value not in ATTENTION_STATES]
    assert not missing, f"a parked state the panel does not flag: {missing}"


def test_the_park_is_handed_back_in_the_result_for_the_door_to_apply(repo, tmp_path):
    _, result, _ = _run(repo, tmp_path, "1215", {"test": _RED},
                        _WorkflowAgent(_READS_THE_WORKFLOW))

    assert [b.state for b in result.handed_back] == [JobState.NEEDS_WORKFLOW_CHANGE]
    assert "workflow change" in result.handed_back[0].reason


# ── 7. the card says what to do, and Resume works after the person did it ────────────────────────

def _the_patch_on_the_card(comments: list[str]) -> str:
    card = next(c for c in comments if "```diff" in c)
    m = re.search(r"^(`{3,})diff\n(.*?)\n\1$", card, re.S | re.M)
    assert m
    return m.group(2) + "\n"


def test_the_card_says_to_commit_and_push_the_patch_to_the_branch_before_resume(repo, tmp_path):
    _, result, tracker = _run(repo, tmp_path, "1216", {"test": _RED},
                              _WorkflowAgent(_READS_THE_WORKFLOW))

    card = next(c for c in tracker.comments if "```diff" in c)
    assert f"git apply workflows.patch` on branch `{result.branch}`" in card
    assert "commit" in card and "push" in card
    assert "push it to branch" in card and "only then press Resume" in card
    assert card.index("push it to branch") < card.index("press Resume")


def test_resume_after_the_person_pushed_the_patch_runs_the_gate_with_the_change_in(
        repo, tmp_path):
    from beeverforge.contracts.run import FROM_THE_FORGE

    gate = ('grep -q "the new step" .github/workflows/nightly.yml || '
            "{ " + _RED + "; }")
    agent = _WorkflowAgent(_READS_THE_WORKFLOW)
    _, parked, tracker = _run(repo, tmp_path, "1217", {"test": gate}, agent)
    assert parked.state is JobState.NEEDS_WORKFLOW_CHANGE

    # the person does what the card says: apply the patch on the branch, commit, push
    person = tmp_path / "person"
    _git(["clone", "-q", "-b", parked.branch, str(tmp_path / "origin.git"), str(person)], tmp_path)
    (person / "workflows.patch").write_text(_the_patch_on_the_card(tracker.comments))
    _git(["apply", "workflows.patch"], person)
    (person / "workflows.patch").unlink()
    _git(["-c", "user.email=p@p.dev", "-c", "user.name=p", "commit", "-qam", "workflows"], person)
    _git(["add", "-A"], person)
    _git(["-c", "user.email=p@p.dev", "-c", "user.name=p", "commit", "-qm", "new workflow"],
         person)
    _git(["push", "-q", "origin", parked.branch], person)

    class _Idle(_WorkflowAgent):
        def execute(self, *, sandbox, workspace, context):
            return AgentRunResult(ok=True, cost_usd=0.0)

    runner = spine._runner(repo, spine.FakeTracker(_ticket("1217"), assignees=["someone"]),
                           Manifest(validate={"test": gate}, repair_max_attempts=2), tmp_path,
                           agent=_Idle())
    result = runner.run("#1217", resume_handle=parked.resume_handle or FROM_THE_FORGE)

    assert result.state is JobState.PR_OPEN, result.note
    assert result.repair_attempts == 0


# ── 8. a patch posted on a tracker is bounded by what the tracker accepts ────────────────────────

def test_a_patch_too_long_for_the_trackers_comment_is_said_to_be_and_the_comment_fits(
        repo, tmp_path):
    class _Long(_WorkflowAgent):
        def execute(self, *, sandbox, workspace, context):
            out = super().execute(sandbox=sandbox, workspace=workspace, context=context)
            (workspace.path / NEW_WORKFLOW).write_text(
                "name: visual\n" + "".join(f"# line {i}\n" for i in range(400)))
            return out

    tracker = spine.FakeTracker(_ticket("1218"), assignees=["someone"])
    tracker.body_limit = 1500
    runner = spine._runner(repo, tracker, Manifest(validate={"test": _RED}), tmp_path,
                           agent=_Long(_READS_THE_WORKFLOW))
    result = runner.run("#1218")

    assert result.state is JobState.NEEDS_WORKFLOW_CHANGE
    card = next(c for c in tracker.comments if WORKFLOW in c)
    assert len(card) <= 1500
    assert "```diff" not in card and "too long" in card
