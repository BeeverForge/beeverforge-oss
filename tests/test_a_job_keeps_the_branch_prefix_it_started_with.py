"""A deployment chooses what its job branches start with, and a job keeps what it started under (#742).

A repository whose CI validates branch names failed every pull request the factory opened, because
every job branch was `beeverforge/<card>`. `BEEVERFORGE_JOB_BRANCH_PREFIX=feature` gives
`feature/<card>`. The maintainer's decision on the issue has three parts, and so has this file:

  1. the default is unchanged, and the platform's own branches keep their prefix;
  2. a value that cannot start a branch name is refused in a sentence that names the variable,
     never in a traceback, at each door that starts a job and in `doctor`;
  3. a setting changed while a pull request is open strands nothing: the job goes on pushing to
     the branch that pull request follows, in a repair, an adjust, a re-review, a resume, a
     remote box, and in a NEW job of the same card.
"""
# ruff: noqa: F811 — `button`, `start`, `deployment` and `records` are fixtures, imported by name

from __future__ import annotations

import ast
import asyncio
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge import actions, namespace
from beeverforge.contracts import AcceptanceCriterion, JobState, Manifest, RunResult, Ticket
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.contracts.run import HandedBack
from beeverforge.runtime import job_branch
from beeverforge.runtime.temporal import activities as act
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    CiRepairInput,
    ConflictPassInput,
    HoldSyncInput,
    JobParams,
    ReviewPassInput,
    RunJobInput,
    StartJobsInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.test_a_project_runs_only_as_many_cards_as_its_lane import button  # noqa: F401
from tests.test_a_projects_lane_is_its_own_and_nothing_bypasses_it import (  # noqa: F401
    command_line,
    spawned,
    start,
)
from tests.test_the_box_hands_its_outcomes_back import (  # noqa: F401
    _a_card_the_box_is_working,
    _handed,
    deployment,
)
from tests.test_whatever_the_roles_cite_can_be_opened import _git as _git_in
from tests.test_whatever_the_roles_cite_can_be_opened import git_bed, records  # noqa: F401
from tests.the_tree_read_once import parsed

SETTING = namespace.JOB_BRANCH_PREFIX_ENV
BAD = ["feature/", "Feature", "1feature", "..", "feat.ure", "fea ture", "-feature", "_feature",
       "a" * 41, "feature\n"]


class _Forge:
    """A forge that knows which pull request was opened from which branch, and in which state."""

    def __init__(self, opened: dict[str, str] | None = None, *, state: str = "open",
                 unread: bool = False) -> None:
        self.opened, self.state, self.unread = opened or {}, state, unread
        self.asked: list[tuple[str, str]] = []

    def pr_for_head(self, head: str, *, repo: str = "") -> str | None:
        self.asked.append((head, repo))
        return None if self.unread else self.opened.get(head, "")

    def pr_status(self, *, pr: str, repo: str = "") -> str:
        return self.state


@pytest.fixture
def forge(monkeypatch):
    def _set(*args, **kw) -> _Forge:
        double = _Forge(*args, **kw)
        monkeypatch.setattr(job_branch, "_forge_of", lambda _project: double)
        return double
    return _set


def _project(**more) -> Project:
    return Project(name="acme", repo_path="/tmp/acme",
                   tracker=ProviderRef(kind="github", repo="o/acme"), **more)


def _its_pull_request_opened_from(project, branch: str, *, needs_person: bool = True) -> str:
    """A card whose job opened a pull request from `branch`, through the door the worker uses."""
    card = _a_card_the_box_is_working(project)
    result = _handed(HandedBack(state=JobState.PR_OPEN, needs_person=needs_person))
    result.branch, result.pr_url = branch.format(card=card), f"https://x/pr/{card}"
    act._the_worker_applies("acme", card, "handed-back-run-1", result)  # noqa: SLF001
    return card


# ── 1. the name ─────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("asked, prefix", [
    (None, "beeverforge"), ("", "beeverforge"), ("  ", "beeverforge"),
    *((p, p) for p in ("beeverforge", "feature", "fix", "task_1", "a", "a" * 40, "team-a"))])
def test_a_job_branch_starts_with_what_the_deployment_asks(asked, prefix, monkeypatch):
    if asked is not None:
        monkeypatch.setenv(SETTING, asked)

    got = namespace.job_branch_prefix()

    assert got == prefix
    assert namespace.job_branch("#9", prefix=got) == f"{prefix}/9"
    assert namespace.job_branch("#9", change=1, prefix=got) == f"{prefix}/9-2"
    assert namespace.job_branch("CONT-12", change=2, prefix=got) == f"{prefix}/CONT-12-3"


def test_the_platforms_own_branches_keep_its_name(monkeypatch):
    monkeypatch.setenv(SETTING, "feature")
    from beeverforge.onboarding.firstrun import REHEARSAL_BRANCH
    from beeverforge.product.onboard import proposal_branch

    assert namespace.BRANCH_PREFIX == "beeverforge"
    assert proposal_branch("acme") == "beeverforge/onboard-acme"
    assert REHEARSAL_BRANCH == "beeverforge/env-rehearsal"


def test_no_pass_reads_the_setting(monkeypatch):
    """The name is the job's: asked for with no prefix in hand it is the product's own, whatever
    the environment of the process that asks holds."""
    monkeypatch.setenv(SETTING, "feature")

    assert namespace.job_branch("9") == "beeverforge/9"


def test_a_deployment_that_sets_nothing_starts_its_jobs_as_it_did(forge, deployment):
    asked = forge()

    assert job_branch.for_a_new_job(deployment, "7") == ""
    assert asked.asked == [], "the forge was asked about a prefix nobody changed"
    assert "branch_prefix" not in JobParams(project="p", issue="7").model_dump(
        exclude_defaults=True)


# ── 2. a value that is none ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value", BAD)
def test_a_value_no_branch_can_start_with_is_refused_by_name(value, monkeypatch):
    monkeypatch.setenv(SETTING, value)

    with pytest.raises(namespace.BadJobBranchPrefix) as refused:
        namespace.job_branch_prefix()

    assert SETTING in str(refused.value) and repr(value[:60]) in str(refused.value)


def _in_a_process(code: str, *, home, cwd, env: dict | None = None):
    clean = {k: v for k, v in os.environ.items() if k != SETTING}
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          timeout=120, cwd=cwd, env={**clean, "HOME": str(home), **(env or {})})


def test_a_bad_value_ends_no_command_that_starts_no_job(tmp_path):
    """Refused while `namespace` was imported, it ended every command in a traceback, the one
    that would have said what is wrong included."""
    got = _in_a_process("from beeverforge.cli import app\napp(['--help'])", home=tmp_path,
                        cwd=tmp_path, env={SETTING: "Feature/"})

    assert got.returncode == 0, got.stderr
    assert "Traceback" not in got.stderr


@pytest.mark.parametrize("module", [
    "beeverforge.environ", "beeverforge.cli", "beeverforge.doctor", "beeverforge.factory",
    "beeverforge.runtime.temporal.worker", "beeverforge.runtime.temporal.starter",
    "beeverforge.runtime.temporal.activities", "beeverforge.runtime.boxed_job"])
def test_a_bad_value_ends_no_process_that_is_loading_the_package(module, tmp_path):
    """Every entry point imports the modules above before it has loaded `.env`, and none may
    read the setting there: the sentence is said where a job starts, and `doctor` says it."""
    got = _in_a_process(f"import {module}", home=tmp_path, cwd=tmp_path,
                        env={SETTING: "Feature/"})

    assert got.returncode == 0 and "Traceback" not in got.stderr, got.stderr


def test_a_worker_booted_on_a_bad_value_says_so_in_a_line_and_boots(monkeypatch, caplog):
    """It starts no job itself, and the jobs it carries already have their prefix: it says, in
    the line an operator reads, what each door will refuse, and goes on."""
    from beeverforge.runtime.temporal import schedule
    from tests.test_an_openfactory_0_7_deployments_temporal_work_is_picked_up import (
        _boot_faked,
        _decided_upgrade,
        _Worker,
    )

    worker = _boot_faked(monkeypatch)
    monkeypatch.setattr(schedule, "decide_former", _decided_upgrade, raising=False)
    monkeypatch.setenv(SETTING, "Feature/")

    with caplog.at_level("ERROR"):
        asyncio.run(asyncio.wait_for(worker.main(), timeout=10))

    [said] = [r.getMessage() for r in caplog.records if "JOB_BRANCH_PREFIX_REFUSED" in r.getMessage()]
    assert SETTING in said and _Worker.built, "the worker did not go on to poll"


@pytest.mark.parametrize("where", [".env", ".beeverforge/env"])
def test_the_value_holds_when_it_comes_from_a_file_loaded_after_the_import(where, tmp_path):
    """`./.env` and the operator's own file are loaded by the command, long after `namespace` is
    imported: a value read at import was the one nobody had set yet."""
    written = tmp_path / where
    written.parent.mkdir(exist_ok=True)
    written.write_text(f"{SETTING}=feature\n")

    got = _in_a_process(
        "from beeverforge import namespace\n"
        "from beeverforge import cli\n"
        "cli._load_environment()\n"
        "print(namespace.job_branch('7', prefix=namespace.job_branch_prefix()))",
        home=tmp_path, cwd=tmp_path)

    assert got.stdout.strip().splitlines()[-1:] == ["feature/7"], got.stderr


def test_doctor_points_at_a_value_that_starts_no_job(monkeypatch):
    from beeverforge.doctor import diagnose
    from tests.pinned_probes import a_fully_pinned_probe_set

    def line():
        found = diagnose(a_fully_pinned_probe_set(
            job_branch_prefix=namespace.job_branch_prefix))
        return next((f for f in found.findings if f.check == "job_branches"), None)

    assert line() is None, "a deployment that sets nothing has nothing to read"
    monkeypatch.setenv(SETTING, "feature")
    assert line().ok and "`feature/<card>`" in line().message
    monkeypatch.setenv(SETTING, "Feature/")
    assert not line().ok and SETTING in line().message and SETTING in line().remedy


def test_the_real_doctor_reads_the_setting(deployment):
    from beeverforge.doctor import probes_for

    assert probes_for(deployment).job_branch_prefix is namespace.job_branch_prefix


async def test_a_start_by_name_is_refused_in_a_sentence(start, monkeypatch):
    monkeypatch.setenv(SETTING, "Feature/")
    client = start([])

    out = await actions.perform("start", by=actions.SYSTEM, project="tar", issue="58",
                                durable=True, sandbox="container")

    assert out.code == actions.INVALID and SETTING in out.message
    assert client.launched == []


async def test_the_scan_button_starts_nothing_and_says_why(button, monkeypatch):
    monkeypatch.setenv(SETTING, "Feature/")
    client = button(["1", "2"], [], "1")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert out.code == actions.INVALID and SETTING in out.message
    assert client.launched == []


async def test_a_detached_start_is_refused_in_a_sentence(start, spawned, monkeypatch):
    start([])
    monkeypatch.setenv(SETTING, "Feature/")

    out = await actions.perform("start", by=actions.SYSTEM, project="tar", issue="58",
                                durable=False, sandbox="container")

    assert out.code == actions.INVALID and SETTING in out.message
    assert spawned == []


async def test_a_detached_start_whose_pull_request_cannot_be_asked_about_is_refused(
        start, forge, spawned, monkeypatch):
    start([])
    forge(unread=True)
    monkeypatch.setenv(SETTING, "feature")

    out = await actions.perform("start", by=actions.SYSTEM, project="tar", issue="58",
                                durable=False, sandbox="container")

    assert out.code == actions.UNAVAILABLE and "`beeverforge/58`" in out.message
    assert spawned == []


def test_the_command_line_ends_in_a_sentence(command_line, monkeypatch):
    from beeverforge.runtime.temporal import starter

    monkeypatch.setenv(SETTING, "Feature/")
    client = command_line([], argv=["58"])

    with pytest.raises(SystemExit) as stopped:
        asyncio.run(starter.main())

    assert SETTING in str(stopped.value) and client.launched == []


def test_an_attended_run_ends_in_a_sentence(monkeypatch, capsys):
    import typer

    from beeverforge import cli

    monkeypatch.setenv(SETTING, "Feature/")
    monkeypatch.setattr(cli, "build_runner", lambda *_a, **_kw: pytest.fail("a job was built"))

    with pytest.raises(typer.Exit) as stopped:
        cli._drive_one(_project(), "7", sandbox="worktree", image="")  # noqa: SLF001

    assert stopped.value.exit_code == 1 and SETTING in capsys.readouterr().err


class _Engine:
    def __init__(self) -> None:
        self.params: list[JobParams] = []

    async def start_workflow(self, _name, params, **_kw):
        self.params.append(params)


@pytest.fixture
def poller(deployment, monkeypatch):
    """The activity an unattended factory starts its jobs with, on a registered project."""
    engine = _Engine()
    monkeypatch.setenv("BEEVERFORGE_OWN_WORK", "1")  # the worktree box may run a durable job
    monkeypatch.setattr(act, "engine_client", lambda: engine)
    monkeypatch.setattr(act, "_resolved_image", lambda _project, sandbox: "img")

    def _start(*issues: str) -> list[str]:
        return asyncio.run(act.start_jobs(StartJobsInput(project="acme", issues=list(issues),
                                                         sandbox="worktree")))
    return SimpleNamespace(start=_start, engine=engine, project=deployment)


def test_the_poller_starts_nothing_on_it(poller, monkeypatch):
    from temporalio.exceptions import ApplicationError

    monkeypatch.setenv(SETTING, "Feature/")

    with pytest.raises(ApplicationError, match=SETTING) as refused:
        poller.start("7")

    assert refused.value.non_retryable and poller.engine.params == []


# ── 3. each door stamps it ──────────────────────────────────────────────────────────────────────

def test_the_poller_stamps_the_prefix(poller, forge, monkeypatch):
    forge()
    monkeypatch.setenv(SETTING, "feature")

    poller.start("7")

    assert [p.branch_prefix for p in poller.engine.params] == ["feature"]


async def test_a_start_by_name_and_the_button_stamp_it(start, button, forge, monkeypatch):
    forge()
    monkeypatch.setenv(SETTING, "feature")

    by_name = start([])
    await actions.perform("start", by=actions.SYSTEM, project="tar", issue="58", durable=True,
                          sandbox="container")

    assert [p.branch_prefix for _, p in by_name.launched] == ["feature"]


async def test_the_button_stamps_it(button, forge, monkeypatch):
    forge()
    monkeypatch.setenv(SETTING, "feature")
    client = button(["1"], [], "1")

    await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert [p.branch_prefix for _, p in client.launched] == ["feature"]


def test_the_command_line_stamps_it(command_line, forge, monkeypatch):
    from beeverforge.runtime.temporal import starter

    forge()
    monkeypatch.setenv(SETTING, "feature")
    client = command_line([], argv=["58"])

    asyncio.run(starter.main())

    assert [p.branch_prefix for _, p in client.launched] == ["feature"]


def test_an_attended_run_works_on_it(deployment, forge, monkeypatch):
    from beeverforge import cli

    forge()
    monkeypatch.setenv(SETTING, "feature")
    built: list[dict] = []

    class _Box:
        def run(self, issue):
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)

    monkeypatch.setattr(cli, "build_runner", lambda *_a, **kw: built.append(kw) or _Box())
    monkeypatch.setattr("beeverforge.observability.job_record.record_job", lambda **_kw: None)

    cli._drive_one(deployment, _a_card_the_box_is_working(deployment),  # noqa: SLF001
                   sandbox="worktree", image="")

    assert [kw["branch_prefix"] for kw in built] == ["feature"]


# ── 4. a setting changed while a pull request is open ───────────────────────────────────────────

@pytest.mark.parametrize("was, now, kept", [
    ("feature", "task", "feature"), ("feature", None, "feature"), ("beeverforge", "feature", "")])
def test_a_new_job_of_a_card_goes_on_where_its_open_pull_request_is(
        was, now, kept, poller, forge, monkeypatch):
    card = _its_pull_request_opened_from(poller.project, was + "/{card}")
    asked = forge({f"{was}/{card}": "https://x/pr/7"})
    if now:
        monkeypatch.setenv(SETTING, now)

    poller.start(card)

    assert [p.branch_prefix for p in poller.engine.params] == [kept]
    assert asked.asked == [(f"{was}/{card}", "")]


@pytest.mark.parametrize("state", ["merged", "closed"])
def test_a_new_job_takes_the_new_prefix_once_that_pull_request_ended(
        state, poller, forge, monkeypatch):
    card = _its_pull_request_opened_from(poller.project, "feature/{card}")
    forge({f"feature/{card}": "https://x/pr/7"}, state=state)
    monkeypatch.setenv(SETTING, "task")

    poller.start(card)

    assert [p.branch_prefix for p in poller.engine.params] == ["task"]


def test_a_pull_request_from_before_the_record_kept_its_branch_is_found_under_our_own_name(
        deployment, forge, monkeypatch):
    forge({"beeverforge/7": "https://x/pr/7"})
    monkeypatch.setenv(SETTING, "feature")

    assert job_branch.for_a_new_job(deployment, "7") == ""


def test_a_telling_of_the_pull_request_does_not_erase_the_branch_its_job_opened_from(
        deployment, forge, monkeypatch):
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.lifecycle.handed_back import gate_event

    card = _its_pull_request_opened_from(deployment, "feature/{card}", needs_person=False)
    pr_url = f"https://x/pr/{card}"
    transition(deployment, card, CardEvent.PR_OPENED, by="the workflow",
               facts={"pr_url": pr_url, "review": "", "needs_person": True, "note": "",
                      "preview_url": ""}, event_id=gate_event(pr_url))
    monkeypatch.setenv(SETTING, "task")
    asked = forge({f"feature/{card}": pr_url})

    assert job_branch.for_a_new_job(deployment, card) == "feature"
    assert asked.asked == [(f"feature/{card}", "")]


def test_a_card_whose_record_cannot_be_read_keeps_the_job_alive(deployment, monkeypatch):
    """A store that cannot be built for the card's record is a record that cannot be read, not a
    failed job: telemetry that cannot be written does not touch the work it measures."""
    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda: (_ for _ in ()).throw(RuntimeError("no sink")))

    assert job_branch.recorded_prefix(deployment, "7") == ""


def test_a_card_whose_pull_request_cannot_be_asked_about_waits_alone(poller, forge, monkeypatch,
                                                                     caplog):
    """`Could not look` is not `there is none`: a job under the new prefix would build the card a
    second time beside the pull request. The poller asks again at its next tick."""
    forge(unread=True)
    monkeypatch.setenv(SETTING, "feature")

    with caplog.at_level("WARNING"):
        assert poller.start("7") == []

    assert poller.engine.params == [] and "BEEVERFORGE_JOB_BRANCH_UNREAD acme#7" in caplog.text


async def test_the_doors_a_person_uses_say_that_it_could_not_be_read(start, forge, monkeypatch):
    forge(unread=True)
    monkeypatch.setenv(SETTING, "feature")
    client = start([])

    out = await actions.perform("start", by=actions.SYSTEM, project="tar", issue="58",
                                durable=True, sandbox="container")

    assert out.code == actions.UNAVAILABLE and "`beeverforge/58`" in out.message
    assert client.launched == []


async def test_the_button_says_that_it_could_not_be_read(button, forge, monkeypatch):
    forge(unread=True)
    monkeypatch.setenv(SETTING, "feature")
    client = button(["1"], [], "1")

    out = await actions.perform("scan", by=actions.SYSTEM, project="demo")

    assert client.launched == [] and out.data["skipped"] == ["1"]
    assert out.message.startswith("Nothing was started.") and "`beeverforge/1`" in out.message


def test_a_card_of_another_repository_is_asked_about_there(forge, monkeypatch):
    asked = forge({"beeverforge/3": "https://x/pr/3"})
    monkeypatch.setenv(SETTING, "feature")

    job_branch.for_a_new_job(_project(), "o/web#3")
    job_branch.for_a_new_job(_project(), "o/acme#3")

    assert asked.asked == [("beeverforge/3", "o/web"), ("beeverforge/3", "")]


# ── 5. every pass of the job works under the prefix it was started with ─────────────────────────

@pytest.mark.owns_its_engine
async def test_the_job_hands_its_prefix_to_the_run_the_repair_the_adjust_and_the_re_review(
        monkeypatch):
    """The real workflow, whose worker's environment says another prefix by then: what the job
    was started with is what each pass is handed, and what the park it publishes names."""
    import uuid

    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    import tests.test_a_new_head_at_the_gate_is_read_and_decided as bed

    monkeypatch.setenv(SETTING, "task")
    runs: list[RunJobInput] = []
    from temporalio import activity

    @activity.defn(name="run_job")
    async def run_job(inp: RunJobInput) -> RunResult:
        runs.append(inp)
        return await bed.mock_run_job(inp)

    mocks = [run_job if m is bed.mock_run_job else m for m in bed.MOCKS]
    for kept in (bed._ADJUSTS, bed._REPAIRS, bed._READS, bed._SAID):  # noqa: SLF001
        kept.clear()
    bed._PUSHED[0], bed._MERGES[0], bed._AUTO[0] = True, False, False  # noqa: SLF001
    bed.gate._CI[0], bed.gate._MSTATE[0] = bed.gate.RED, "blocked"  # noqa: SLF001
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        async with Worker(env.client, task_queue=bed.gate.TQ, workflows=[JobWorkflow],
                          activities=mocks):
            h = await env.client.start_workflow(
                JobWorkflow.run, JobParams(project="p", issue="12", merge_deadline_days=3650,
                                           branch_prefix="feature"),
                id=f"wf-{uuid.uuid4()}", task_queue=bed.gate.TQ)
            waiting = None
            for _ in range(200):  # the red check is repaired, its head read, and the gate opens
                waiting = await h.query(JobWorkflow.awaiting_merge)
                if bed._READS and waiting and waiting.get("gate_live") \
                        and not waiting.get("working"):  # noqa: SLF001
                    break
                await env.sleep(timedelta(seconds=30))
            assert waiting["branch_prefix"] == "feature"
            await bed._one_more_pass(h)  # noqa: SLF001
            await bed._at_the_gate(h, after=2, of=bed._READS)  # noqa: SLF001
            await bed._discard(h)  # noqa: SLF001
    finally:
        await env.shutdown()

    handed = [*runs, *bed._REPAIRS, *bed._ADJUSTS, *bed._READS]  # noqa: SLF001
    assert {type(i) for i in handed} == {RunJobInput, CiRepairInput, AdjustInput, ReviewPassInput}
    assert {i.branch_prefix for i in handed} == {"feature"}


def test_no_pass_or_workflow_reads_the_job_branch_setting():
    root = Path(__file__).resolve().parent.parent
    offenders = []
    for rel in ("beeverforge/runtime/temporal/workflow.py",
                "beeverforge/runtime/temporal/activities.py",
                "beeverforge/orchestrator/machine.py",
                "beeverforge/runtime/boxed_job.py"):
        for node in ast.walk(parsed(root / rel)):
            if isinstance(node, ast.Name) and node.id in (
                    "job_branch_prefix", "JOB_BRANCH_PREFIX_ENV"):
                offenders.append(f"{rel}:{node.lineno} {node.id}")
            elif isinstance(node, ast.Attribute) and node.attr in (
                    "job_branch_prefix", "JOB_BRANCH_PREFIX_ENV"):
                offenders.append(f"{rel}:{node.lineno} {node.attr}")
            elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and "BEEVERFORGE_JOB_BRANCH_PREFIX" in node.value):
                offenders.append(f"{rel}:{node.lineno} {node.value[:60]}")
    assert not offenders, offenders


@pytest.mark.whole_tree
def test_every_pass_a_job_is_handed_and_every_runner_built_carries_the_prefix():
    root = Path(__file__).resolve().parent.parent
    missing, sites = [], []
    for path in sorted((root / "beeverforge").rglob("*.py")):
        for node in ast.walk(parsed(path)):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            name = node.func.id
            where = f"{path.relative_to(root)}:{node.lineno}"
            if name in ("CiRepairInput", "ConflictPassInput", "AdjustInput", "ReviewPassInput",
                        "JobParams"):
                sites.append(where)
                if "branch_prefix" not in {kw.arg for kw in node.keywords}:
                    missing.append(f"{where} {name} has no branch_prefix")
            elif name == "build_runner":
                sites.append(where)
                carried = any(kw.arg is None and isinstance(kw.value, ast.Call)
                              and isinstance(kw.value.func, ast.Name)
                              and kw.value.func.id == "_of_the_change"
                              for kw in node.keywords)
                if "branch_prefix" not in {kw.arg for kw in node.keywords} and not carried:
                    missing.append(f"{where} build_runner has no branch_prefix")
    assert len(sites) >= 12, f"the scan found only {sites} — it is looking at the wrong tree"
    assert not missing, missing


def test_a_pass_past_its_limit_parks_on_the_branch_the_job_works_on():
    from temporalio.exceptions import TimeoutError as TimedOut
    from temporalio.exceptions import TimeoutType

    from beeverforge.runtime.temporal.workflow import _an_attempt_past_its_limit
    from tests.test_a_timed_out_pass_keeps_its_work import _activity_error

    parked = _an_attempt_past_its_limit(
        _activity_error(TimedOut("activity StartToClose timeout",
                                 type=TimeoutType.START_TO_CLOSE, last_heartbeat_details=[])),
        JobParams(project="acme", issue="#12", change=1, branch_prefix="feature"))

    assert parked.branch == "feature/12-2" and "`feature/12-2`" in parked.note


@pytest.mark.owns_its_engine
async def test_a_job_that_parks_hands_its_diagnosis_the_branch_it_works_on():
    """The real workflow, parked by a run that holds: the tech lead's read clones the branch the
    job works on, and not the one the product would name."""
    import uuid

    from temporalio import activity
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    import tests.test_a_new_head_at_the_gate_is_read_and_decided as bed

    asked: list[str] = []

    @activity.defn(name="run_job")
    async def run_job(inp: RunJobInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD, note="a gate is red")

    @activity.defn(name="diagnose_impediment")
    async def diagnose(inp: HoldSyncInput) -> bool:
        asked.append(inp.branch)
        return False

    ours = {"run_job", "diagnose_impediment"}
    mocks = [run_job, diagnose, *(m for m in bed.MOCKS
                                  if getattr(m, "__temporal_activity_definition").name not in ours)]
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        async with Worker(env.client, task_queue=bed.gate.TQ, workflows=[JobWorkflow],
                          activities=mocks):
            h = await env.client.start_workflow(
                JobWorkflow.run, JobParams(project="p", issue="12", change=1,
                                           branch_prefix="feature"),
                id=f"wf-{uuid.uuid4()}", task_queue=bed.gate.TQ)
            for _ in range(200):
                if asked:
                    break
                await env.sleep(timedelta(seconds=30))
            await h.terminate()
    finally:
        await env.shutdown()

    assert asked == ["feature/12-2"]


async def test_a_parked_job_is_diagnosed_on_its_own_branch(monkeypatch):
    from tests.test_an_on_demand_diagnosis_reads_the_branch_of_the_change_that_parked import _asked

    job = JobWorkflow()
    job._params = JobParams(project="demo", issue="412", change=1,  # noqa: SLF001
                            branch_prefix="feature")
    job._paused = {"kind": "impediment", "state": "on_hold", "note": "n"}  # noqa: SLF001
    monkeypatch.setenv(SETTING, "task")
    seen = _asked(monkeypatch, job.awaiting_action())

    out = await actions.perform("diagnose", by=actions.SYSTEM, project="demo", issue="412")

    assert out.ok and seen["branch"] == "feature/412-2"


@pytest.fixture
def worker_side(monkeypatch):
    """The worker's activities, with what each builds its runner with kept."""
    built: list[str] = []
    project = SimpleNamespace(name="p", knowledge_experiment=False)
    monkeypatch.setattr(act, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(act, "_ref_repo", lambda _p, _i: ("acme/x", ""))
    monkeypatch.setattr(act, "_runner_view", lambda _p, _i: (project, ""))
    monkeypatch.setattr(act, "_resolved_image", lambda _p, sandbox: "")
    monkeypatch.setattr(act, "installed_box_traits", lambda _s: SimpleNamespace(remote=False))

    def runner(*_a, **kw):
        built.append(kw.get("branch_prefix", ""))

        def passed(issue, *_a, **_kw):
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)
        return SimpleNamespace(run=passed, repair_ci=passed, review_pr=passed,
                               settle_a_conflict=passed, knowledge_arm=lambda: None)

    monkeypatch.setattr(act, "build_runner", runner)
    return built


def test_the_worker_builds_every_runner_with_the_jobs_prefix(worker_side, monkeypatch):
    monkeypatch.setenv(SETTING, "task")
    pr = {"project": "p", "issue": "12", "pr_url": "https://x/pr/2", "sandbox": "worktree",
          "branch_prefix": "feature"}

    act._do_run_job(RunJobInput(project="p", issue="12", sandbox="worktree",  # noqa: SLF001
                                branch_prefix="feature"))
    act._run_adjust(AdjustInput(**pr, instruction="move it"))  # noqa: SLF001
    act._run_review_pass(ReviewPassInput(**pr))  # noqa: SLF001
    act._run_conflict_pass(ConflictPassInput(**pr))  # noqa: SLF001

    assert worker_side == ["feature"] * 4


def test_a_remote_box_works_under_the_jobs_prefix_and_not_its_own_machines(monkeypatch):
    """The box's machine may carry the deployment's setting, and the setting may have changed
    since the job started: what the worker hands is what counts, and for a job under the
    product's own name nothing is handed and nothing is read."""
    from beeverforge.runtime.boxed_job import _of_the_change, config_from_env

    box = {"BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "12", "BEEVERFORGE_REPO": "o/a",
           SETTING: "task"}
    launched: list[dict] = []
    monkeypatch.setattr(act, "ProjectRegistry", lambda: SimpleNamespace(
        get=lambda _n: SimpleNamespace(name="p", knowledge_experiment=False)))
    monkeypatch.setattr(act, "installed_box_traits", lambda _s: SimpleNamespace(remote=True))
    monkeypatch.setattr(act, "_ref_repo", lambda _p, _i: ("o/a", "12"))
    monkeypatch.setattr(act, "_said_since", lambda *_a: [])
    monkeypatch.setattr(act, "_tracker_for_the_card", lambda *_a: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *_a: os.devnull)
    monkeypatch.setattr(act, "what_to_repair", lambda *_a, **_kw: (None, "red"))
    monkeypatch.setattr(act, "_remote_launch", lambda *_a, extra_env, **_kw: (
        launched.append(extra_env) or RunResult(ticket_id="12", state=JobState.PR_OPEN)))
    pr = {"project": "p", "issue": "12", "pr_url": "https://x/pr/2", "sandbox": "far"}

    for prefix in ("feature", ""):
        act._run_remote(RunJobInput(project="p", issue="12", sandbox="far",  # noqa: SLF001
                                    branch_prefix=prefix))
        act._run_adjust(AdjustInput(**pr, instruction="x", branch_prefix=prefix))  # noqa: SLF001
        act._run_review_pass(ReviewPassInput(**pr, branch_prefix=prefix))  # noqa: SLF001
        act._run_conflict_pass(ConflictPassInput(**pr, branch_prefix=prefix))  # noqa: SLF001

    built = [_of_the_change(config_from_env({**box, **handed})) for handed in launched]
    assert built == [{"change": 0, "branch_prefix": "feature"}] * 4 + [{}] * 4


def test_a_repair_pushes_to_the_branch_the_open_pull_request_follows(
        tmp_path, monkeypatch, git_bed):  # noqa: F811
    """On a real repository: the run opens `feature/1`, the setting then changes, and the repair
    of that pull request is a commit on `feature/1`, with no other branch made."""
    from beeverforge.contracts import AgentRunResult
    from tests import the_git_bed
    from tests.test_walking_skeleton import FakeForge, FakeTracker, _runner

    origin = tmp_path / "origin.git"
    repo = the_git_bed.a_repository_with_an_origin(git_bed, tmp_path)

    class _Agent:
        def execute(self, *, sandbox, workspace, context):
            (workspace.path / "feature.py").write_text("VALUE = 1\n")
            return AgentRunResult(ok=True, summary="done", actions=["Edit: feature.py"])

        def repair(self, *, sandbox, workspace, context, failure_log):
            (workspace.path / "feature.py").write_text("VALUE = 2\n")
            return AgentRunResult(ok=True, summary="mended", actions=["Edit: feature.py"])

    ticket = Ticket(id="#1", title="export", objective="export it", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])
    forge = FakeForge()

    def runner(n):
        made = _runner(repo, FakeTracker(ticket), Manifest(validate={"test": "true"}),
                       tmp_path / f"box{n}", agent=_Agent(), forge=forge)
        made.branch_prefix = "feature"  # what `build_runner` is handed from the job
        return made

    opened = runner(1).run("#1")
    first = _git_in(origin, "rev-parse", "refs/heads/feature/1")
    monkeypatch.setenv(SETTING, "task")
    repaired = runner(2).repair_ci("#1", "the build is red", pr_url="https://forge/pr/1")

    assert opened.state is JobState.PR_OPEN and forge.opened["head"] == "feature/1"
    assert repaired.state is JobState.PR_OPEN, repaired.note
    assert _git_in(origin, "show", "feature/1:feature.py") == "VALUE = 2"
    assert _git_in(origin, "rev-parse", "refs/heads/feature/1") != first
    assert _git_in(origin, "for-each-ref", "--format=%(refname:short)", "refs/heads").split() == [
        "feature/1", "main"]


def test_the_factory_hands_the_runner_the_prefix_it_is_given(deployment, tmp_path, monkeypatch):
    from beeverforge import factory
    from beeverforge.adapters.sandbox import WorktreeSandbox

    monkeypatch.setenv(SETTING, "task")
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_kw: tmp_path)
    monkeypatch.setattr("beeverforge.loader.load_manifest",
                        lambda *_a, **_kw: Manifest(validate={"test": "true"}))
    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.build_sandbox",
                        lambda *_a, **_kw: WorktreeSandbox(root=tmp_path / "wt"))

    made = [factory.build_runner(deployment, "7", sandbox="worktree", image="", review=False, **kw)
            for kw in ({"branch_prefix": "feature"}, {})]

    named = Ticket(id="7", title="t", objective="o", repo="acme")
    assert [r._job_branch(named) for r in made] == ["feature/7", "beeverforge/7"]  # noqa: SLF001


# ── 6. whoever looks for a card's pull request finds it ─────────────────────────────────────────

@pytest.mark.parametrize("opened, setting", [
    ("feature", "feature"), ("feature", "task"), ("feature", None), ("beeverforge", "feature"),
    ("beeverforge", "Feature/")])
def test_a_cards_pull_request_is_found_under_the_prefix_it_was_opened_with(
        opened, setting, deployment, monkeypatch):
    card = _its_pull_request_opened_from(deployment, opened + "/{card}")
    if setting:
        monkeypatch.setenv(SETTING, setting)
    forge = _Forge({f"{opened}/{card}": "https://x/pr/7"})

    assert job_branch.pull_request_of(deployment, card, forge) == (
        "https://x/pr/7", f"{opened}/{card}")


def test_one_read_answers_where_nothing_is_configured(deployment):
    forge = _Forge()

    assert job_branch.pull_request_of(deployment, "7", forge) == ("", "beeverforge/7")
    assert forge.asked == [("beeverforge/7", "")]


def test_a_forge_that_could_not_say_is_not_a_card_with_no_pull_request(deployment, monkeypatch):
    monkeypatch.setenv(SETTING, "feature")

    assert job_branch.pull_request_of(deployment, "7", _Forge(unread=True))[0] is None


@pytest.mark.whole_tree
def test_every_other_reader_of_a_cards_pull_request_asks_that_one_function():
    root = Path(__file__).resolve().parent.parent
    allowed = {root / "beeverforge" / rel for rel in (
        "onboarding/propose_manifest.py", "orchestrator/machine.py",
        "product/authoring.py", "runtime/job_branch.py")}
    direct = []
    for path in sorted((root / "beeverforge").rglob("*.py")):
        for node in ast.walk(parsed(path)):
            if (isinstance(node, ast.Attribute) and node.attr == "pr_for_head"
                    and path not in allowed):
                direct.append(f"{path.relative_to(root)}:{node.lineno}")
    assert not direct, direct
    readers = ("actions/catalog.py", "preview/demand.py", "preview/siblings.py",
               "runtime/card_state.py", "runtime/test_evidence.py",
               "runtime/temporal/activities.py")
    missing = []
    for rel in readers:
        found = any(
            isinstance(node, ast.Name) and node.id == "pull_request_of"
            or isinstance(node, ast.Attribute) and node.attr == "pull_request_of"
            for node in ast.walk(parsed(root / "beeverforge" / rel)))
        if not found:
            missing.append(rel)
    assert not missing, missing


def test_the_readers_ask_through_that_one_function(deployment, monkeypatch):
    """The panel's card, a card's test evidence, a preview started by hand and a requirement's
    siblings each looked for `beeverforge/<card>` and nothing else."""
    from beeverforge.preview import demand, siblings
    from beeverforge.runtime import card_state, test_evidence

    monkeypatch.setenv(SETTING, "feature")
    forge = _Forge({"feature/7": "https://x/pr/7"})
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                        lambda *_a, **_kw: forge)
    monkeypatch.setattr(test_evidence, "_the_forge", lambda _p: (forge, None))
    forge.merge_commit_sha = lambda *, pr: forge.asked.append(("read", pr)) or ""
    sibling = Ticket(id="7", title="t", objective="o", repo="acme", satisfies=["REQ-0012"])

    assert card_state._forge_pull_request(deployment, "7") == ("open", "https://x/pr/7")  # noqa: SLF001
    assert demand.branches_of("7", None, forge, project=deployment) == (
        {"https://x/pr/7": "feature/7"}, "")
    test_evidence.of_card(deployment, "7")
    assert ("read", "https://x/pr/7") in forge.asked
    monkeypatch.setattr(siblings, "cards_citing", lambda *_a, **_kw: ([("acme", "7")], []))
    unit = siblings.of_requirement(12, [sibling], sources=["acme"], default_repo="acme",
                                   forge=forge, project=deployment)
    assert [(c.url, c.branch) for c in unit.open] == [("https://x/pr/7", "feature/7")], unit
    assert forge.asked[-1] == ("feature/7", "acme"), "a sibling is asked about in its repository"


def test_a_record_is_credited_to_the_card_whose_branch_added_it(records, monkeypatch):
    """The merge of `feature/57` through pull request #90 is card 57's, not card 90's."""
    from beeverforge.product import design_records

    monkeypatch.setenv(SETTING, "feature")
    (records.root / "docs" / "adr" / "0038-a-third.md").write_text("# A third\n\nOne more.\n")
    _git_in(records.root, "add", ".")
    _git_in(records.root, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qm",
            "Merge pull request #90 from acme/feature/57")

    assert design_records._delivered_by(records.root, "docs/adr/0038-a-third.md") == "57"  # noqa: SLF001
    assert design_records._delivered_by(  # noqa: SLF001
        records.root, "docs/adr/0037-the-ledger-is-append-only.md") == "41"
