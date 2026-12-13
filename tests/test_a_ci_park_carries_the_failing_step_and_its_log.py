"""A card parked on a failing pipeline says WHICH check, WHICH step, WHERE to read it, and why (#1022).

THE CASE SEEN (a card, 2026-12-06). The merge watch read its checks typed — `Check.name`, `url`,
`evidence` — spent its two repair passes, and parked the card with `CI still failing after 2
repair attempt(s) — needs a human` and nothing else. The Tech Lead looked at the main line, with no
log, so neither it nor the PO could say what failed.

    the note        names the check, the step, the link, and carries the lines that say why;
                    its first line is the one other code keys on
    the bounds      a few lines per check, a few checks, and the rest COUNTED
    the end         the real activity over a forge that fails in a named stage after two repairs,
                    on the real `JobWorkflow`
    the diagnosis   reads the card's branch and the failing log, not the main line
    the screen      the Needs Action banner shows the step and the link
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts.checks import Check, CiDecision, decide
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import JobParams
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import test_a_failing_check_is_read_for_what_it_is as watch

ROOT = Path(__file__).resolve().parents[1]
FIRST_LINE = "CI still failing after 2 repair attempt(s) — needs a human"
URL = "https://github.com/acme/x/actions/runs/777/job/1"

#: `gh run view --log-failed`'s own shape: job, step, then the timestamped line.
GH_LOG = "\n".join([
    "backend / test\tSet up job\t2026-12-09T10:00:00Z Current runner version",
    "backend / test\tRun pytest\t2026-12-09T10:01:00Z tests/test_export.py .F",
    "backend / test\tRun pytest\t2026-12-09T10:01:01Z E   AssertionError: 3 != 4",
    "backend / test\tRun pytest\t2026-12-09T10:01:02Z ##[error]Process completed with exit code 1.",
])
AZURE_LOG = "\n".join([
    "### Initialize job", "Agent: hosted",
    "### dotnet test", "Failed ACM.Tests.Orders.Places [12 ms]", "##[error]Test run failed: 1 test(s)",
])


def _red(name="backend / test", evidence=GH_LOG, url=URL) -> Check:
    return Check(name=name, bucket="fail", blocking=True, kind="code", evidence=evidence, url=url)


def _note(*checks: Check, attempts: int = 2) -> str:
    from beeverforge.runtime import ci_park

    return ci_park.note(attempts, decide(list(checks)))


# ═══ the note ═══════════════════════════════════════════════════════════════════════════════════

def test_the_note_names_the_check_the_step_the_link_and_the_lines_that_say_why():
    note = _note(_red())
    assert note.splitlines()[0] == FIRST_LINE
    assert "backend / test" in note and "Run pytest" in note and URL in note
    assert "Process completed with exit code 1." in note
    assert "Set up job" not in note, "a step that did not fail is not the failing one"


def test_the_first_line_is_unchanged_with_nothing_to_add():
    assert _note(attempts=2) == FIRST_LINE
    assert _note(Check(name="build", bucket="fail", kind="code"), attempts=3).splitlines()[0] == (
        "CI still failing after 3 repair attempt(s) — needs a human")


def test_an_azure_log_names_its_step_by_its_heading():
    note = _note(_red("Build / Test stage", AZURE_LOG, "https://dev.azure.com/o/p/_build/results?buildId=9"))
    assert "dotnet test" in note and "Initialize job" not in note
    assert "Test run failed" in note and "buildId=9" in note


def test_one_log_shared_by_two_failing_checks_is_shown_once_and_the_rest_say_so():
    """`checks.read` makes one `failed_ci_logs` call and attaches that same log to every blind
    check: a second block that repeated the first one's step and lines would blame its own check
    for a failure the log does not place there."""
    note = _note(_red("frontend / lint", url="https://x/1"), _red("backend / test", url="https://x/2"))
    lines = note.splitlines()
    blocks = [i for i, line in enumerate(lines) if line.startswith("Failing check:")]
    assert len(blocks) == 2
    first, second = lines[blocks[0]:blocks[1]], lines[blocks[1]:]
    assert "Run pytest" in first[0] and "Process completed with exit code 1." in " ".join(first)
    assert "backend / test" in second[0] and "https://x/2" in second[0]
    assert "Run pytest" not in second[0], "the step belongs to the log, not to this check"
    assert "Process completed" not in " ".join(second)
    assert "same log as above" in " ".join(second)


def test_two_checks_with_no_log_are_not_said_to_share_one():
    from beeverforge.runtime import ci_park

    failing = [_red("build", evidence="", url="https://x/1"),
               _red("lint", evidence="", url="https://x/2")]
    note = ci_park.note(2, CiDecision(failing=failing, checks=[c.name for c in failing]))
    assert "same log as above" not in note
    assert "'build'" in note and "'lint'" in note
    assert "https://x/1" in note and "https://x/2" in note, "each is named WITH its link"


class _BuildAndAStatusWithNoLog:
    """A typed forge: a required build fails with a log and, beside it, a required check fails
    with none — a status another app posted (`unknown`), or one a person settles (`process`).
    `checks.read` attaches the builds' log to the build alone."""

    checks_are_typed = True

    def __init__(self, kind: str):
        self.kind = kind

    def pr_checks(self, *, pr):
        return [{"name": "backend / test", "bucket": "fail", "blocking": True, "kind": "code",
                 "url": URL},
                {"name": "license/cla", "bucket": "fail", "blocking": True, "kind": self.kind,
                 "url": "https://cla.example/pr/12"}]

    def failed_ci_logs(self, *, pr):
        return GH_LOG


@pytest.mark.parametrize("kind", ["unknown", "process"])
def test_a_failing_check_with_no_log_beside_one_with_a_log_is_named_with_its_link(kind):
    """The repair is about the build, which has a log. The check beside it blocks the merge just
    as much and has none: the park names it too, with its link, and gives it no line of the
    build's log (review of #1080: it was in neither a block nor the count)."""
    from beeverforge.contracts import checks
    from beeverforge.runtime import ci_park

    decision = decide(checks.read(_BuildAndAStatusWithNoLog(kind), "12"))
    assert decision.action == "repair" and decision.checks == ["backend / test"]
    note = ci_park.note(2, decision)
    lines = note.splitlines()
    blocks = [i for i, line in enumerate(lines) if line.startswith("Failing check:")]
    assert len(blocks) == 2, note
    assert "'backend / test'" in lines[blocks[0]] and "Run pytest" in lines[blocks[0]]
    status = lines[blocks[1]:]
    assert "'license/cla'" in status[0] and "https://cla.example/pr/12" in status[0], note
    assert status == [status[0]], f"a check with no log was given lines: {status}"
    assert "same log as above" not in note


def test_a_failing_check_with_no_log_left_out_is_counted_with_the_rest():
    from beeverforge.runtime import ci_park

    built = [_red(f"check-{i}", url=f"https://x/{i}") for i in range(ci_park.MOST_CHECKS)]
    status = Check(name="license/cla", bucket="fail", blocking=True, kind="unknown",
                   url="https://cla.example/pr/12")
    note = ci_park.note(2, decide([*built, status]))
    assert "and 1 more failing check(s): 'license/cla'" in note, note


def test_the_check_with_no_log_is_kept_without_evidence():
    """What travels to the park beside a repair is a name, a link and a remedy, never a log: the
    decision lands in the workflow's history."""
    status = Check(name="review", bucket="fail", blocking=True, kind="process",
                   evidence="a row's own words " * 50, url="https://x/r", remedy="approve it")
    decision = decide([_red(), status])
    assert [(c.name, c.url, c.remedy, c.evidence) for c in decision.unrepaired] == [
        ("review", "https://x/r", "approve it", "")]


def test_the_excerpt_and_the_checks_are_bounded_and_the_rest_counted():
    from beeverforge.runtime import ci_park

    noisy = "\n".join(f"job\tRun it\t2026-12-09T10:00:{i % 60:02d}Z ##[error]boom {i}"
                      for i in range(400))
    checks = [_red(f"check-{i}", noisy, f"https://x/{i}") for i in range(9)]
    note = _note(*checks)
    shown = [line for line in note.splitlines() if line.startswith("Failing check:")]
    assert len(shown) == ci_park.MOST_CHECKS
    assert "6 more failing check(s)" in note, note
    assert len(note.splitlines()) <= 1 + ci_park.MOST_CHECKS * (1 + ci_park.EXCERPT_LINES) + 2
    assert all(len(line) <= 400 for line in note.splitlines())
    assert "https://x/8" not in note and "check-3" in note, "the left-out ones are named, not linked"
    assert "check-8" not in note, "and only a few of them are named"


def test_a_decision_recorded_with_whole_logs_still_writes_a_bounded_note():
    """The history holds decisions written before the kept evidence was bounded: their whole logs
    are read as they were, and the note stays inside its lines."""
    from beeverforge.contracts.checks import CiDecision
    from beeverforge.runtime import ci_park

    noisy = "\n".join(f"job\tRun it\t2026-12-09T10:00:{i % 60:02d}Z ##[error]boom {i}"
                      for i in range(400))
    old = CiDecision(verdict="failure", action="repair", checks=["c"],
                     failing=[_red("c", noisy, "https://x/c")])
    note = ci_park.note(2, old)
    assert len(note.splitlines()) <= 1 + (1 + ci_park.EXCERPT_LINES)
    assert note.count("##[error]boom") <= ci_park.EXCERPT_LINES


def test_a_check_with_no_log_says_so_instead_of_inventing_one():
    note = _note(Check(name="build", bucket="fail", kind="code", evidence="", url=URL), attempts=2)
    assert note == FIRST_LINE, "a decision with nothing to repair carries no failing checks"
    kept = _note(_red("lint", "something broke\nand again", URL))
    assert "something broke" in kept or "and again" in kept


# ═══ the end: a pipeline that fails in a named stage after two repairs ══════════════════════════

TQ = "test-a-ci-park-carries-its-evidence"


class _FailingStage:
    """A forge whose `Tests` check stays red, in the step `Run pytest`, at a named link."""

    checks_are_typed = True

    def pr_checks(self, *, pr):
        return [{"name": "backend / test", "bucket": "fail", "blocking": True, "kind": "code",
                 "url": URL}]

    def failed_ci_logs(self, *, pr):
        return GH_LOG


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.mark.owns_its_engine
async def test_the_card_parks_naming_the_stage_the_step_and_the_link_after_two_repairs(
        env, monkeypatch):
    project = SimpleNamespace(name="p")
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(acts, "_forge_for", lambda _p: _FailingStage())
    mocks = [m for m in watch.MOCKS if m is not watch.mock_read]
    mocks.append(acts.read_ci_checks)
    watch._reset(open_for=999)  # noqa: SLF001
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=mocks):
        h = await _start(env.client)
        parked = None
        for _ in range(80):
            parked = await h.query(JobWorkflow.awaiting_action)
            if parked:
                break
            await env.sleep(timedelta(minutes=1))
    assert parked, "the job never parked"
    note = parked["note"]
    assert len(watch._REPAIRS) == 2  # noqa: SLF001
    assert note.splitlines()[0] == FIRST_LINE
    assert "backend / test" in note and "Run pytest" in note and URL in note, note
    assert "Process completed with exit code 1." in note, note


async def _start(client: Client):
    return await client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue="12", promote=False, merge_deadline_days=3650),
        id=f"wf-{uuid.uuid4()}", task_queue=TQ)


# ═══ the diagnosis reads the card's branch and the failing log ══════════════════════════════════

def test_the_diagnosis_is_given_the_failing_log_and_says_so():
    from beeverforge.techlead import diagnosis

    text = diagnosis._situation(  # noqa: SLF001
        SimpleNamespace(name="p"), issue="12", state="on_hold", note=FIRST_LINE,
        tracker=SimpleNamespace(get_ticket=lambda _i: SimpleNamespace(title="t", body="b"),
                                comments=lambda _i, limit=4: []),
        ci_log=GH_LOG)
    assert "AssertionError: 3 != 4" in text and "failing CI log" in text


def test_the_diagnosis_checks_out_the_pull_requests_branch_not_the_base(monkeypatch):
    from beeverforge.adapters.forge import registry
    from beeverforge.techlead import diagnosis

    cloned: list[tuple] = []
    monkeypatch.setattr(registry, "clone_url_for", lambda project, repo, token=None: "file:///r")
    monkeypatch.setattr(diagnosis, "repo_of", lambda project: "acme/x")
    monkeypatch.setattr(diagnosis, "_clone", lambda url, tmp, branch="": cloned.append((url, branch)))
    monkeypatch.setattr(diagnosis.subprocess, "run", lambda *a, **k: None)
    diagnosis._checkout(SimpleNamespace(name="p"), "#12", branch="beeverforge/12")  # noqa: SLF001
    assert cloned == [("file:///r", "beeverforge/12")]


def test_the_clone_command_asks_for_the_branch(monkeypatch):
    from beeverforge.techlead import diagnosis

    argv: list[list[str]] = []
    monkeypatch.setattr(diagnosis.subprocess, "run", lambda a, **k: (
        argv.append(list(a)) or SimpleNamespace(returncode=0, stdout="", stderr="")))
    diagnosis._clone("file:///r", Path("/tmp/x"), "beeverforge/12")  # noqa: SLF001
    diagnosis._clone("file:///r", Path("/tmp/x"))  # noqa: SLF001
    with_branch, base = argv
    assert with_branch[with_branch.index("--branch") + 1] == "beeverforge/12"
    assert "--branch" not in base


def test_a_branch_that_cannot_be_cloned_falls_back_to_the_base_and_says_so(monkeypatch, caplog):
    from beeverforge.adapters.forge import registry
    from beeverforge.techlead import diagnosis

    cloned: list[str] = []

    def clone(url, tmp, branch=""):
        cloned.append(branch)
        if branch:
            raise RuntimeError("Remote branch beeverforge/12 not found")

    monkeypatch.setattr(registry, "clone_url_for", lambda project, repo, token=None: "file:///r")
    monkeypatch.setattr(diagnosis, "repo_of", lambda project: "acme/x")
    monkeypatch.setattr(diagnosis, "_clone", clone)
    monkeypatch.setattr(diagnosis.subprocess, "run", lambda *a, **k: None)
    with caplog.at_level("WARNING"):
        _tmp, ok = diagnosis._checkout(SimpleNamespace(name="p"), "#12", branch="beeverforge/12")  # noqa: SLF001
    assert ok and cloned == ["beeverforge/12", ""]
    assert "beeverforge/12" in caplog.text


def test_the_impediment_diagnosis_hands_over_the_branch_the_pull_request_and_the_log(monkeypatch):
    from beeverforge.runtime.temporal.io import HoldSyncInput
    from beeverforge.techlead import diagnosis

    seen: dict = {}
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: "proj"))
    monkeypatch.setattr(acts, "_tracker_for", lambda _p: SimpleNamespace())
    monkeypatch.setattr(acts, "_forge_for", lambda _p: _FailingStage())
    monkeypatch.setattr(diagnosis, "diagnose", lambda project, **kw: seen.update(kw))
    acts._do_diagnose(HoldSyncInput(  # noqa: SLF001
        project="p", issue="12", note=FIRST_LINE, pr_url="https://x/pr/1",
        branch="beeverforge/12"))
    assert seen["branch"] == "beeverforge/12" and seen["ci_log"] == GH_LOG


# ═══ the screen ═════════════════════════════════════════════════════════════════════════════════

def test_the_needs_action_banner_shows_the_step_and_the_link_not_only_the_first_cut():
    panel = (ROOT / "beeverforge/api/panel.html").read_text()
    import re

    assert re.search(r"if\(ev\)fc\.innerHTML\+=`<pre data-park-evidence", panel), (
        "the parked banner has no place for the evidence lines")


def test_the_channel_alert_carries_the_failing_line_not_only_the_first_200_characters():
    from beeverforge.runtime import ci_park

    note = _note(_red("a-long-stage-name-" * 8))
    said = ci_park.short(note)
    assert said.splitlines()[0] == FIRST_LINE and "Run pytest" in said and URL in said
    assert ci_park.short("plain note") == "plain note"


def _diagnosed_on(monkeypatch, tmp_path, *, cloned: bool, checked_out: str, branch: str):
    """The situation and workspace the model is handed, the checkout said by `checked_out`."""
    from beeverforge.techlead import diagnosis

    seen: dict = {}

    class _Lead:
        def diagnose(self, *, sandbox, workspace, situation):
            seen.update(workspace=workspace, situation=situation)
            raise RuntimeError("enough: what it was handed is what is checked")

    monkeypatch.setattr(diagnosis, "_situation", lambda *a, **k: "")
    monkeypatch.setattr(diagnosis, "_checkout", lambda project, ref, branch="": (tmp_path, cloned))
    monkeypatch.setattr(diagnosis, "_branch_of", lambda _tmp: checked_out)
    monkeypatch.setattr("beeverforge.adapters.agent.build_techlead", lambda _p: _Lead())
    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.judging_worktree",
                        lambda project, root: object())
    monkeypatch.setattr(diagnosis.scratch, "discard", lambda _p: None)
    assert diagnosis.diagnose(SimpleNamespace(name="p"), issue="12", branch=branch) is None
    return seen


def test_a_diagnosis_on_the_base_is_told_it_reads_the_base_and_not_the_cards_branch(
        monkeypatch, tmp_path):
    """The branch could not be cloned and the base stood in: the model is told so, by the base's
    own name — read as the card's code, a green base explains a red pull request with whatever it
    happens to hold."""
    seen = _diagnosed_on(monkeypatch, tmp_path, cloned=True, checked_out="trunk",
                         branch="beeverforge/12")
    said = seen["situation"]
    assert "BASE branch `trunk`" in said and "NOT on the card's branch `beeverforge/12`" in said
    assert "the pull request's code" not in said, said
    assert (seen["workspace"].branch, seen["workspace"].base_branch) == ("trunk", "trunk")


def test_a_diagnosis_on_the_cards_branch_says_it_reads_the_pull_requests_code(
        monkeypatch, tmp_path):
    seen = _diagnosed_on(monkeypatch, tmp_path, cloned=True, checked_out="beeverforge/12",
                         branch="beeverforge/12")
    assert "on the card's branch `beeverforge/12`" in seen["situation"]
    assert "BASE" not in seen["situation"]
    assert seen["workspace"].branch == "beeverforge/12"


def test_a_diagnosis_asked_for_no_branch_reads_the_checkout_as_it_always_did(
        monkeypatch, tmp_path):
    seen = _diagnosed_on(monkeypatch, tmp_path, cloned=True, checked_out="main", branch="")
    assert "BASE" not in seen["situation"]
    assert "checked out at the workspace root — OPEN" in seen["situation"]
