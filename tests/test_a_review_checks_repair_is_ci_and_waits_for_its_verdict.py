"""#1206 — a repair from a required review check's findings is a CI repair, waits for the verdict on
the head it pushed, and is never recommended for skip.

WHAT #1205 LEFT UNDONE. The watch repairs from the declared comment, but: the status of a new head
can turn red BEFORE the review edits its one comment in place, so for a few minutes the comment
names the old head and the table asked a person; a review that ended "Inconclusive" or "Review
unavailable" is a verdict with no findings, and nothing re-ran it; the tech lead's take on a park
for such a check recommended `skip`, which drops the work; and the repairs had to be counted
against the CI budget (`_CI_REPAIR_MAX`), never the person's `adjust_passes`.

These cases pin each layer, then two real runs of the watch (`local_flow.py`): a check that fails
twice with findings and then passes, and one that ends Inconclusive.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge.adapters.forge.base import Reran, RerunRefused, rerun_check_of
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.contracts import AgentRunResult, JobState, Manifest, RunResult, checks
from beeverforge.contracts.checks import (
    ASK,
    FINDINGS_HEADING,
    INCONCLUSIVE,
    REPAIR,
    STALE,
    CiDecision,
    decide,
)
from beeverforge.contracts.manifest import CheckDecl
from beeverforge.runtime import ci_park
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import (
    CiRepairInput,
    CoordinatorItem,
    HoldSyncInput,
    JobParams,
    RerunCheckInput,
)
from beeverforge.runtime.temporal.workflow import (
    _CI_POLL,
    _CI_REPAIR_MAX,
    _FINDINGS_WAIT,
    JobWorkflow,
)
from beeverforge.testing.local_flow import ChecksOnPush, FakeGh
from tests import test_a_failing_check_is_read_for_what_it_is as base
from tests import the_git_bed
from tests.test_a_required_review_check_is_repaired_from_its_findings import (
    HEAD,
    MARKER,
    NAME,
    OLD,
    PR,
    PUBLISHER,
    _forge,
    _review,
)
from tests.test_walking_skeleton import FakeForge, FakeTracker, _runner, _sizing_ticket_id

git_bed = the_git_bed.git_bed
engine = pytest.mark.owns_its_engine

WORDS = ["Inconclusive", "Review unavailable"]
DECLARED = {NAME: CheckDecl(findings="comment", marker=MARKER, author=PUBLISHER,
                            inconclusive=WORDS, rerun_workflow="review.yml")}


def _findings(text: str = "1. `app.add` returns the wrong sum.") -> str:
    return f"{FINDINGS_HEADING} '{NAME}':\n\n{text}"


# ═══ the manifest ═══════════════════════════════════════════════════════════════════════════════

def test_the_manifest_reads_which_words_mean_no_verdict_and_which_workflow_re_runs_it():
    manifest = Manifest.model_validate(yaml.safe_load(
        f"checks:\n  {NAME}:\n    findings: comment\n    marker: '{MARKER}'\n"
        f"    author: {PUBLISHER}\n    inconclusive: [Inconclusive, Review unavailable]\n"
        "    rerun_workflow: review.yml\n    rerun_input: pr\n"))
    got = manifest.checks[NAME]
    assert (got.inconclusive, got.rerun_workflow, got.rerun_input) == (WORDS, "review.yml", "pr")


def test_a_declaration_without_them_is_what_it_was():
    got = CheckDecl(findings="comment", marker=MARKER, author=PUBLISHER)
    assert (got.inconclusive, got.rerun_workflow) == ([], "")


def test_a_re_run_workflow_is_a_file_name_not_a_path_or_an_option():
    for bad in ("../x.yml", "--ref", "a b.yml", "-f"):
        with pytest.raises(ValueError, match="rerun_workflow"):
            CheckDecl(findings="comment", marker=MARKER, author=PUBLISHER, rerun_workflow=bad)


# ═══ the table: a verdict with no findings, and findings of a head that is gone ═════════════════

def test_a_status_that_says_inconclusive_has_no_findings_to_repair():
    """The comment naming the head is there, and it is not read: an inconclusive review requested
    no change."""
    f, gh = _forge(comments=[_review()], declared=DECLARED)
    gh.checks[0]["description"] = "Inconclusive"
    got = decide(checks.read(f, PR))
    assert (got.action, got.why) == (ASK, INCONCLUSIVE)
    assert got.checks == [NAME] and got.declared == [NAME]
    assert not any(c[:2] == ["pr", "view"] for c in gh.calls), "the findings were read"


def test_the_words_match_without_regard_to_case_and_the_other_verdict_is_still_repaired():
    f, gh = _forge(comments=[_review()], declared=DECLARED)
    gh.checks[0]["description"] = "review UNAVAILABLE"
    assert decide(checks.read(f, PR)).why == INCONCLUSIVE
    gh.checks[0]["description"] = "Changes requested"
    assert decide(checks.read(f, PR)).action == REPAIR


def test_a_comment_that_names_an_older_head_is_a_review_still_to_come():
    f, _gh = _forge(comments=[_review(OLD)], declared=DECLARED)
    got = decide(checks.read(f, PR))
    assert (got.action, got.why) == (ASK, STALE) and got.declared == [NAME]
    assert "older commit" in got.note


@pytest.mark.parametrize("comments, why", [
    ([], ""),                                        # no comment with the marker
    ([f"{MARKER}\nno commit named"], ""),            # names no commit: not an older one
])
def test_no_comment_and_a_comment_naming_no_commit_are_not_waited_for(comments, why):
    f, _gh = _forge(comments=comments, declared=DECLARED)
    got = decide(checks.read(f, PR))
    assert got.action == ASK and got.why != STALE


def test_a_check_nobody_declared_is_decided_as_before():
    f, _gh = _forge(comments=[_review(OLD)], declared={})
    got = decide(checks.read(f, PR))
    assert (got.action, got.why, got.declared) == (ASK, "no-evidence", [])


def test_the_decision_names_nothing_a_table_that_never_heard_of_declarations_would_not():
    """A project that declares no `checks:` — no field the new code adds is set."""
    got = decide([checks.Check(name="build", bucket="fail", kind="code", evidence="boom")])
    assert (got.declared, got.head) == ([], "")


# ═══ the head the watch waits on, and the park's note ═══════════════════════════════════════════

async def test_the_activity_says_which_head_a_stale_decision_waits_on(monkeypatch):
    f, _gh = _forge(comments=[_review(OLD)], declared=DECLARED)
    monkeypatch.setattr(acts, "_forge_reading_declared_checks", lambda _p, _u: f)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: None))
    f.pr_head_sha = lambda *, pr: HEAD
    # THE ACTIVITY ITSELF: `activity.defn` registers the function and returns it unwrapped
    assert not hasattr(acts.read_ci_checks, "__wrapped__")
    got = await acts.read_ci_checks(acts.MergeCheckInput(project="p", pr_url=PR))
    assert got.why == STALE and got.head == HEAD


def test_the_park_note_of_a_spent_budget_shows_the_first_lines_of_the_findings():
    long = "\n".join(f"{n}. finding number {n}" for n in range(1, 40))
    got = decide([checks.Check(name=NAME, bucket="fail", kind="code", declared=True,
                               evidence=_findings(long))])
    note = ci_park.note(_CI_REPAIR_MAX, got)
    lines = note.split("\n")
    assert lines[0].startswith("CI still failing after 2 repair attempt(s)")
    assert "  1. finding number 1" in lines and "  2. finding number 2" in lines
    assert "finding number 39" not in note, "the tail of the review was shown, not its first lines"
    assert FINDINGS_HEADING not in note


# ═══ the re-run ═════════════════════════════════════════════════════════════════════════════════

def test_the_declared_workflow_is_dispatched_with_the_pull_requests_number():
    f, gh = _forge(declared=DECLARED)
    reran = rerun_check_of(f, PR, NAME)
    assert list(reran) == [NAME]
    (call,) = [c for c in gh.calls if c[:2] == ["workflow", "run"]]
    assert call == ["workflow", "run", "review.yml", "--repo", "acme/x", "-f", "pr=2"]


def test_a_dispatch_the_forge_refuses_is_a_refusal_in_its_words():
    f, gh = _forge(declared=DECLARED)
    gh.refuses_dispatch = "HTTP 403: Resource not accessible by integration"
    reran = rerun_check_of(f, PR, NAME)
    assert isinstance(reran, RerunRefused) and "HTTP 403" in str(reran)


#: A declared check with no `rerun_workflow`: re-run through the run its status links to.
UNDECLARED_RERUN = {NAME: CheckDecl(findings="comment", marker=MARKER, author=PUBLISHER,
                                    inconclusive=WORDS)}
#: …a workflow run of the pull request's own repository (`PR` is acme/x's).
OWN_RUN = "https://github.com/acme/x/actions/runs/4242"


def _reruns(gh) -> list[list[str]]:
    return [c for c in gh.calls if c[:2] in (["workflow", "run"], ["run", "rerun"])]


def test_without_a_declared_workflow_the_run_its_status_links_to_is_re_run():
    """B2 WITHOUT `rerun_workflow`: the check is re-run by re-running, whole, the workflow run that
    published its status — the one forge order that runs THAT check again. `rerun_failed` re-runs
    the failed jobs of the pull request's own red builds and skips a declared check by design."""
    f, gh = _forge(declared=UNDECLARED_RERUN)
    gh.checks[0]["link"] = OWN_RUN
    reran = rerun_check_of(f, PR, NAME)
    assert type(reran) is Reran and reran == [NAME]
    assert _reruns(gh) == [["run", "rerun", "4242", "--repo", "acme/x"]]


@pytest.mark.parametrize("link", [
    "https://github.com/testbed/app/actions/runs/4242",   # a run of another repository
    "https://reviews.example.test/acme/x/2",               # wherever the app that posted it chose
    "",                                                     # no link at all
])
def test_a_status_that_links_to_no_run_of_the_repository_is_re_run_by_nothing(link):
    """Nothing re-runs it, and the answer says exactly that: an empty `Reran`, no order sent."""
    f, gh = _forge(declared=UNDECLARED_RERUN)
    gh.checks[0]["link"] = link
    reran = rerun_check_of(f, PR, NAME)
    assert type(reran) is Reran and reran == [] and _reruns(gh) == []


def test_a_re_run_of_the_linked_run_that_the_forge_refuses_is_a_refusal_in_its_words():
    f, gh = _forge(declared=UNDECLARED_RERUN)
    gh.checks[0]["link"] = OWN_RUN
    gh.refuses_dispatch = "HTTP 403: Resource not accessible by integration"
    reran = rerun_check_of(f, PR, NAME)
    assert isinstance(reran, RerunRefused) and "HTTP 403" in str(reran) and "4242" in str(reran)


def test_a_forge_that_can_re_run_nothing_answers_none():
    assert rerun_check_of(object(), PR, NAME) is None


def test_a_forge_with_no_re_run_of_a_check_does_not_re_run_its_failed_builds_instead():
    """A row that can only re-run failed BUILDS would re-run checks nobody asked about and report
    them as the review's re-run: it answers None, and the person is told this forge has none."""
    asked: list[str] = []
    builds_only = SimpleNamespace(rerun_failed=lambda *, pr: asked.append(pr) or Reran(["build"]))
    assert rerun_check_of(builds_only, PR, NAME) is None and asked == []


def test_an_empty_re_run_is_not_a_re_run():
    """`Reran` is a list: empty is falsy whatever `left` says, so `if not reran` reads an empty
    answer as nothing re-run and never waits on a run that was never ordered."""
    assert not Reran() and not Reran([], left=["build"]) and Reran([NAME])


async def test_the_activity_says_nothing_was_re_run_when_the_forge_re_ran_nothing(monkeypatch):
    f, gh = _forge(declared=UNDECLARED_RERUN)  # its status links to another repository's run
    monkeypatch.setattr(acts, "_forge_reading_declared_checks", lambda _p, _u: f)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: None))
    said = await acts.rerun_declared_check(RerunCheckInput(project="p", pr_url=PR, name=NAME))
    assert NAME in said and "rerun_workflow" in said and "links to no workflow run" in said
    gh.checks[0]["link"] = OWN_RUN
    assert await acts.rerun_declared_check(
        RerunCheckInput(project="p", pr_url=PR, name=NAME)) == ""
    builds_only = SimpleNamespace(rerun_failed=lambda *, pr: Reran(["build"]))
    monkeypatch.setattr(acts, "_forge_reading_declared_checks", lambda _p, _u: builds_only)
    assert "no re-run" in await acts.rerun_declared_check(
        RerunCheckInput(project="p", pr_url=PR, name=NAME))


async def test_the_activity_answers_the_refusal_as_a_sentence_and_success_as_nothing(monkeypatch):
    f, gh = _forge(declared=DECLARED)
    monkeypatch.setattr(acts, "_forge_reading_declared_checks", lambda _p, _u: f)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: None))
    inp = RerunCheckInput(project="p", pr_url=PR, name=NAME)
    assert await acts.rerun_declared_check(inp) == ""
    gh.refuses_dispatch = "HTTP 403: Resource not accessible by integration"
    said = await acts.rerun_declared_check(inp)
    assert "HTTP 403" in said and NAME in said
    f2, _ = _forge(declared=None)
    monkeypatch.setattr(acts, "_forge_reading_declared_checks", lambda _p, _u: f2)
    assert "no re-run" in await acts.rerun_declared_check(inp)


# ═══ the tech lead ══════════════════════════════════════════════════════════════════════════════

def _the_judge(monkeypatch, recommend: str):
    told: list[str] = []

    class Judge:
        def advise(self, *, sandbox, workspace, situation):
            told.append(situation)
            return AgentRunResult(
                ok=True, cost_usd=0.0, actions=[],
                summary='```json\n{"summary": "s", "recommend": "' + recommend
                + '", "rationale": "r", "watch_outs": ""}\n```')

    monkeypatch.setattr(acts, "_judge_for", lambda _p: Judge())
    monkeypatch.setattr(acts, "_project_or_none", lambda _p: None)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: None))
    monkeypatch.setattr(acts, "_tracker_for", lambda _p: SimpleNamespace(comment=lambda *_a: None))
    monkeypatch.setattr(acts, "_queued", lambda _p, t: t)
    import beeverforge.adapters.sandbox.registry as reg
    monkeypatch.setattr(reg, "judging_worktree", lambda _p, root: SimpleNamespace(root=root))
    return told


def _item(**more) -> CoordinatorItem:
    return CoordinatorItem(
        project="p", issue="12", job_id="j", kind="merge", question="PR #2 is held — what now?",
        options=[{"key": "resume", "label": "re-check", "recommended": True},
                 {"key": "skip", "label": "skip"}], **more)


def test_the_tech_lead_never_recommends_skip_for_a_declared_check_with_findings(monkeypatch):
    told = _the_judge(monkeypatch, "skip")
    advice = acts._do_coordinate(_item(declared_checks=[NAME]))
    assert advice["recommend"] == "resume", advice
    assert "Never recommend `skip`" in told[0]
    assert NAME in told[0] and "declared comment" in told[0]
    assert "skip" in advice["watch_outs"] and NAME in advice["watch_outs"]


def test_for_every_other_park_the_tech_leads_skip_stands(monkeypatch):
    told = _the_judge(monkeypatch, "skip")
    assert acts._do_coordinate(_item())["recommend"] == "skip"
    assert "declared comment" not in told[0]


def test_another_recommendation_for_a_declared_check_is_left_as_it_is(monkeypatch):
    _the_judge(monkeypatch, "resume")
    assert acts._do_coordinate(_item(declared_checks=[NAME]))["recommend"] == "resume"


# ═══ the park where the findings ARE: the CI budget spent on them ═══════════════════════════════

def test_a_repair_from_a_declared_checks_findings_names_the_check_as_declared():
    """The decision that repairs carries the declared checks too, so the park that follows a spent
    budget can say where their findings are. A build's log is no declared check."""
    build = checks.Check(name="build", bucket="fail", kind="code", evidence="boom")
    assert FOUND.action == REPAIR and FOUND.declared == [NAME]
    assert decide([build]).declared == []


def _the_lead(monkeypatch, handoff: str) -> dict:
    """`diagnosis.diagnose` with its model answering `handoff` and nothing cloned: what it was told
    and what it answered."""
    from beeverforge.techlead import diagnosis

    seen: dict = {}

    class _Lead:
        def diagnose(self, *, sandbox, workspace, situation):
            seen["situation"] = situation
            return AgentRunResult(ok=True, cost_usd=0.0, actions=[],
                                  summary=f"```json\n{handoff}\n```")

    monkeypatch.setattr(diagnosis, "_situation", lambda *a, **k: "A job PARKED.\n\n")
    monkeypatch.setattr(diagnosis, "_checkout", lambda project, ref, branch="": (Path("."), False))
    monkeypatch.setattr("beeverforge.adapters.agent.build_techlead", lambda _p: _Lead())
    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.judging_worktree",
                        lambda project, root: object())
    monkeypatch.setattr(diagnosis.scratch, "discard", lambda _p: None)
    return seen


_SKIP_IT = ('{"headline": "h", "recommendation": "Skip it; the review is noise.", '
            '"suggested_command": "skip #12"}')


def test_the_diagnosis_of_a_park_on_declared_findings_names_the_comment_and_never_suggests_skip(
        monkeypatch):
    """B3 ON THE PARK OF A SPENT BUDGET. It carries no decision, so the coordinator is never asked:
    the tech lead's take on it is the diagnosis. Told where the findings are, and a `skip` it
    suggests anyway is dropped in code, with the reason in its recommendation."""
    from beeverforge.techlead import diagnosis

    seen = _the_lead(monkeypatch, _SKIP_IT)
    ho = diagnosis.diagnose(SimpleNamespace(name="p"), issue="12", declared_checks=[NAME])
    assert "Never recommend `skip`" in seen["situation"]
    assert NAME in seen["situation"] and "declared comment" in seen["situation"]
    assert ho.suggested_command == ""
    assert ho.recommendation.startswith("`skip` would drop work") and NAME in ho.recommendation
    assert "Skip it; the review is noise." in ho.recommendation


def test_every_other_diagnosis_keeps_its_skip(monkeypatch):
    from beeverforge.techlead import diagnosis

    seen = _the_lead(monkeypatch, _SKIP_IT)
    ho = diagnosis.diagnose(SimpleNamespace(name="p"), issue="12")
    assert ho.suggested_command == "skip #12" and "declared comment" not in seen["situation"]
    seen = _the_lead(monkeypatch, _SKIP_IT.replace("skip #12", "resume #12"))
    ho = diagnosis.diagnose(SimpleNamespace(name="p"), issue="12", declared_checks=[NAME])
    assert ho.suggested_command == "resume #12"


def test_the_impediment_diagnosis_hands_over_the_declared_checks(monkeypatch):
    from beeverforge.techlead import diagnosis

    seen: dict = {}
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: "proj"))
    monkeypatch.setattr(acts, "_tracker_for", lambda _p: SimpleNamespace())
    monkeypatch.setattr(acts, "_the_failing_log", lambda _p, _i: "")
    monkeypatch.setattr(diagnosis, "diagnose", lambda project, **kw: seen.update(kw))
    acts._do_diagnose(HoldSyncInput(project="p", issue="12", note="CI still failing",
                                    declared_checks=[NAME]))
    assert seen.get("declared_checks") == [NAME], seen


# ═══ the watch ══════════════════════════════════════════════════════════════════════════════════

_RERUNS: list[RerunCheckInput] = []
_SAID = [""]
_MARKS: list[HoldSyncInput] = []
_COORD: list[CoordinatorItem] = []


@activity.defn(name="rerun_declared_check")
async def _rerun(inp: RerunCheckInput) -> str:
    _RERUNS.append(inp)
    return _SAID[0]


@activity.defn(name="mark_needs_action")
async def _mark(inp: HoldSyncInput) -> str:
    _MARKS.append(inp)
    return "somebody"


@activity.defn(name="notify_coordinator")
async def _notify(item: CoordinatorItem) -> None:
    _COORD.append(item)


_DIAGNOSED: list[HoldSyncInput] = []


@activity.defn(name="diagnose_impediment")
async def _diagnose(inp: HoldSyncInput) -> bool:
    _DIAGNOSED.append(inp)
    return False


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


def _mocks():
    gone = {base.mock_mark, base.mock_notify, base.mock_diagnose}
    return [*(m for m in base.MOCKS if m not in gone), _rerun, _mark, _notify, _diagnose]


def _reset(*reads: CiDecision, open_for: int, said: str = "") -> None:
    base._reset(*reads, open_for=open_for)
    _RERUNS.clear(), _MARKS.clear(), _COORD.clear(), _DIAGNOSED.clear()
    _SAID[0] = said


FOUND = decide([checks.Check(name=NAME, bucket="fail", kind="code", declared=True,
                             evidence=_findings())])


def _stale(head: str = HEAD) -> CiDecision:
    return decide(checks.read(_forge(comments=[_review(OLD)], declared=DECLARED)[0], PR)
                  ).model_copy(update={"head": head})


def _inconclusive() -> CiDecision:
    f, gh = _forge(comments=[], declared=DECLARED)
    gh.checks[0]["description"] = "Inconclusive"
    return decide(checks.read(f, PR))


async def _go(env, *, open_for: int, until=None, params=None):
    async with Worker(env.client, task_queue=base.TQ, workflows=[JobWorkflow],
                      activities=_mocks()):
        h = await env.client.start_workflow(
            JobWorkflow.run,
            params or JobParams(project="p", issue="12", promote=False, merge_deadline_days=3650),
            id=f"wf-{uuid.uuid4()}", task_queue=base.TQ)
        if until is None:
            return h, await h.result()
        got = await until(h, env)
        await h.terminate()
        return h, got


@engine
async def test_after_a_repair_pushed_the_watch_waits_for_the_review_of_the_new_head(env):
    """B1. The status of the new head is red and the comment still names the old one: no second
    repair on the old head's verdict, and nobody is asked. The review lands, and it passes."""
    _reset(FOUND, _stale(), _stale(), _stale(), base.GREEN, open_for=6)
    h, result = await _go(env, open_for=6)
    assert result.state == JobState.MERGED
    assert len(base._REPAIRS) == 1 and _MARKS == [], (len(base._REPAIRS), _MARKS)
    # …and what it recorded replays on the same code
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(await h.fetch_history())


async def _park_after(h, env):
    for _ in range(400):
        parked = await h.query(JobWorkflow.awaiting_action)
        if parked:
            return parked
        await env.sleep(timedelta(minutes=1))
    raise AssertionError("never parked")


@engine
async def test_a_head_that_never_gets_its_review_is_asked_about_after_the_wait(env):
    """The wait is bounded: past `_FINDINGS_WAIT` on one head a person is asked, and the note says
    which commit the comment names."""
    _reset(FOUND, _stale(), open_for=10_000)
    _, parked = await _go(env, open_for=10_000, until=_park_after)
    assert "older commit" in parked["note"]
    assert len(base._REPAIRS) == 1


@engine
async def test_a_head_that_changes_while_the_watch_waits_restarts_the_wait(env):
    """Each head is waited on for less than the bound, and together for more than it: nobody is
    asked while the head keeps moving."""
    polls = int(_FINDINGS_WAIT / _CI_POLL) - 3
    new = "c" * 40
    _reset(FOUND, *([_stale(HEAD)] * polls), *([_stale(new)] * polls), base.GREEN, open_for=3 * polls)
    _, result = await _go(env, open_for=3 * polls)
    assert result.state == JobState.MERGED and _MARKS == [], _MARKS
    assert len(base._REPAIRS) == 1


@engine
async def test_a_job_whose_history_waited_before_this_keeps_asking(env):
    """A stale decision on a watch no repair has run in is not waited for (B1 is about the head a
    repair pushed): the person is asked, as before."""
    _reset(_stale(), open_for=10_000)
    _, parked = await _go(env, open_for=10_000, until=_park_after)
    assert "older commit" in parked["note"] and base._REPAIRS == []


@engine
async def test_an_inconclusive_review_is_re_run_once_and_then_a_person_is_asked(env):
    """B2. One re-run with the check's name, no repair pass, and the person is asked with the
    reason — the verdict never said what to change."""
    _reset(_inconclusive(), open_for=10_000)
    _, parked = await _go(env, open_for=10_000, until=_park_after)
    assert [(r.name, r.pr_url) for r in _RERUNS] == [(NAME, "https://x/pr/1")]
    assert base._REPAIRS == []
    assert NAME in parked["note"] and "verdict" in parked["note"]
    assert [m.state for m in _MARKS] == ["blocked"]


@engine
async def test_a_re_run_that_gives_a_verdict_goes_on_without_asking(env):
    _reset(_inconclusive(), _inconclusive(), base.GREEN, open_for=5)
    _, result = await _go(env, open_for=5)
    assert result.state == JobState.MERGED and len(_RERUNS) == 1 and _MARKS == []
    assert base._REPAIRS == []


@engine
async def test_a_re_run_the_forge_refuses_asks_a_person_naming_the_refusal(env):
    _reset(_inconclusive(), open_for=10_000, said="HTTP 403: Resource not accessible")
    _, parked = await _go(env, open_for=10_000, until=_park_after)
    assert len(_RERUNS) == 1 and base._REPAIRS == []
    assert "HTTP 403" in parked["note"] and "ran it again and could not" in parked["note"]


@engine
async def test_a_park_for_a_declared_check_tells_the_tech_lead_which(env):
    _reset(_inconclusive(), open_for=10_000, said="refused")
    await _go(env, open_for=10_000, until=_park_after)
    assert _COORD and _COORD[-1].declared_checks == [NAME]


@engine
async def test_a_budget_spent_on_findings_parks_with_their_first_lines_and_the_adjust_budget_is_whole(
        env):
    """B4. Two CI repairs, the third red read parks with the first lines of the findings; no
    `adjust` was spent, and a person's adjusts are all still there to ask for."""
    long = FOUND.model_copy(update={"failing": [checks.Check(
        name=NAME, bucket="fail", kind="code", declared=True,
        evidence=_findings("1. first finding\n2. second finding\n" + "\n".join(
            f"{n}. later finding" for n in range(3, 40))))]})
    _reset(long, open_for=10_000)
    _, result = await _go(env, open_for=10_000)
    assert result.state == JobState.ON_HOLD
    assert len(base._REPAIRS) == _CI_REPAIR_MAX == 2
    assert "1. first finding" in result.note and "2. second finding" in result.note
    assert "39. later finding" not in result.note


@engine
async def test_the_park_of_a_budget_spent_on_a_declared_checks_findings_tells_the_tech_lead_which(
        env):
    """B3 WHERE THE FINDINGS ARE (review finding 1). The decision read by the workflow — not an
    item built by hand — repairs twice from the declared comment and parks on the spent budget;
    the tech lead's diagnosis of that park is told which declared checks it is about. A red build's
    spent budget tells it none."""
    _reset(FOUND, open_for=10_000)
    _, result = await _go(env, open_for=10_000)
    assert result.state == JobState.ON_HOLD and len(base._REPAIRS) == _CI_REPAIR_MAX
    assert [getattr(d, "declared_checks", None) for d in _DIAGNOSED] == [[NAME]], _DIAGNOSED
    _reset(base.RED_BUILD, open_for=10_000)
    await _go(env, open_for=10_000)
    assert [getattr(d, "declared_checks", None) for d in _DIAGNOSED] == [[]], _DIAGNOSED


async def _asked_again_after_a_resume(h, env) -> tuple[int, int]:
    """Answer the first park with `resume`, then count the minutes until the person is asked
    again; and the re-runs ordered before that first park."""
    await _park_after(h, env)
    before = len(_RERUNS)
    await h.signal(JobWorkflow.act_on_impediment, args=["resume", "resume"])
    for minute in range(1, 200):
        await env.sleep(timedelta(minutes=1))
        if minute > 1 and await h.query(JobWorkflow.awaiting_action):
            return before, minute
    raise AssertionError("never asked again")


@engine
async def test_a_persons_resume_runs_an_inconclusive_review_again_and_waits_once_more(env):
    """REVIEW FINDING 3, DEFINED: a person's answer starts the wait over. `resume` on the park after
    an inconclusive verdict orders one more re-run and waits `_FINDINGS_WAIT` for its verdict, as
    the first time; it does not ask again at the next look with nothing re-run."""
    _reset(_inconclusive(), open_for=10_000)
    _, (before, minutes) = await _go(env, open_for=10_000, until=_asked_again_after_a_resume)
    assert before == 1 and len(_RERUNS) == 2, (before, len(_RERUNS))
    assert minutes >= _FINDINGS_WAIT / timedelta(minutes=1) - 5, minutes
    assert base._REPAIRS == []


@engine
async def test_a_persons_resume_waits_again_for_the_review_of_the_head_a_repair_pushed(env):
    _reset(FOUND, _stale(), open_for=10_000)
    _, (_before, minutes) = await _go(env, open_for=10_000, until=_asked_again_after_a_resume)
    assert minutes >= _FINDINGS_WAIT / timedelta(minutes=1) - 5, minutes
    assert len(base._REPAIRS) == 1


@engine
async def test_the_repairs_do_not_spend_a_persons_adjusts(env):
    _reset(FOUND, FOUND, _stale(), open_for=10_000)

    async def at_the_gate(h, env):
        for _ in range(800):
            g = await h.query(JobWorkflow.awaiting_merge)
            if g and g.get("gate_live") and not g.get("working") and len(base._REPAIRS) == 2:
                return g
            await env.sleep(timedelta(minutes=1))
        raise AssertionError("never at the gate")

    base._READS[:] = [FOUND, FOUND, base.GREEN]
    _, gate = await _go(env, open_for=10_000, until=at_the_gate)
    assert len(base._REPAIRS) == 2
    assert gate["adjusts_left"] == gate["adjust_passes"], gate


async def test_a_history_recorded_with_an_adjust_spent_on_review_findings_replays():
    """UPGRADE. `fixtures/histories/an_adjust_spent_on_review_findings_before_1206.json` is a job
    parked on a blind check status whose person spent one `adjust` on the review's findings,
    recorded on main at 6286ac8 (before this change). It replays on today's code with no
    non-determinism error, so a job in the loop keeps the counter it had."""
    from temporalio.client import WorkflowHistory

    raw = (Path(__file__).parent / "fixtures" / "histories"
           / "an_adjust_spent_on_review_findings_before_1206.json").read_text()
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(WorkflowHistory.from_json("adjust-before-1206", raw))


_WAITED = Path(__file__).parent / "fixtures" / "histories" / (
    "a_review_waited_for_re_run_and_resumed_1206.json")


def _what_it_recorded(raw: str) -> dict:
    """The fixture, read as the engine recorded it: patch markers, scheduled activities, signals
    and every activity result's decoded text."""
    import base64
    import json

    events = json.loads(raw)["events"]

    def text(payloads) -> list[str]:
        return [base64.b64decode(p.get("data", "")).decode() for p in payloads.get("payloads", [])]

    return {
        "markers": [json.loads(text(m["details"]["patch-data"])[0])["id"]
                    for e in events if (m := e.get("markerRecordedEventAttributes"))],
        "scheduled": [e["activityTaskScheduledEventAttributes"]["activityType"]["name"]
                      for e in events if "activityTaskScheduledEventAttributes" in e],
        "signals": [e["workflowExecutionSignaledEventAttributes"]["signalName"]
                    for e in events if "workflowExecutionSignaledEventAttributes" in e],
        "results": [t for e in events if (c := e.get("activityTaskCompletedEventAttributes"))
                    for t in text(c.get("result", {}))],
    }


async def test_a_history_that_waited_re_ran_and_was_resumed_replays():
    """REVIEW FINDING 5: THE BRANCHES THIS CHANGE ADDS, REPLAYED. `a_review_waited_for_re_run_and_
    resumed_1206.json` was recorded on this change's code (the fixes of the review of #1334 in): one
    CI repair from a declared check's findings, the review of the pushed head waited for (stale),
    an inconclusive verdict whose re-run the forge refused, the person asked with the coordinator
    told the declared check, their `resume`, the wait started over with a second re-run, and the
    merge. A later change to these branches that a job recorded on this release cannot replay
    fails here. The recording is read first, so the fixture cannot quietly stop covering them."""
    from temporalio.client import WorkflowHistory

    raw = _WAITED.read_text()
    got = _what_it_recorded(raw)
    assert "a-review-check-is-waited-for-and-re-run" in got["markers"]
    assert got["scheduled"].count("rerun_declared_check") == 2 and "repair_ci" in got["scheduled"]
    assert got["signals"] == ["act_on_impediment"]
    assert any('"why":"stale-findings"' in r for r in got["results"])
    assert any('"why":"inconclusive"' in r for r in got["results"])
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(WorkflowHistory.from_json("waited-1206", raw))


# ═══ real conditions: local_flow.py, a real repository, the real gate, a contract-tested forge ═══

GATE = "python -B -c 'import app; assert app.add(2, 3) == 5'"
BRANCH = "beeverforge/12"


class _Fixer:
    """The model, faked: each pass writes the next body of `add`. The real machine writes the
    brief, commits and pushes."""

    def __init__(self, *bodies: str):
        self.bodies, self.briefs = list(bodies), []

    def repair(self, *, sandbox, workspace, context, failure_log):
        self.briefs.append(failure_log)
        body = self.bodies.pop(0) if self.bodies else "a + b"
        (workspace.path / "app.py").write_text(f"def add(a, b):\n    return {body}\n")
        return AgentRunResult(ok=True, summary=f"add is now {body}", cost_usd=0.01, actions=[])


class _Real:
    """A watch on a real repository: a real origin whose branch holds a change the gate rejects,
    the real `JobRunner.repair_ci`, the real `read_ci_checks` and `rerun_declared_check` under the
    real `GitHubForge`, and `FakeGh` — held to what `gh` answers — as the forge."""

    def __init__(self, monkeypatch, tmp_path, git_bed, *, bodies=(), declare=""):
        self.repo = the_git_bed.a_repository_with_an_origin(git_bed, tmp_path / "bed")
        self.origin = self.repo.parent / "origin.git"

        def git(*args: str) -> str:
            return subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True,
                                  check=True).stdout.strip()

        git("checkout", "-q", "-b", BRANCH)
        (self.repo / "app.py").write_text("def add(a, b):\n    return a - b\n")
        git("add", "-A")
        git("commit", "-q", "-m", "the change under review")
        git("push", "-q", "-u", "origin", BRANCH)
        git("checkout", "-q", "main")
        git("branch", "-q", "-D", BRANCH)
        self.reviewed = git("rev-parse", f"origin/{BRANCH}")
        self.gh = FakeGh(head="", required=(NAME,))
        self.fixer = _Fixer(*bodies)
        shown = FakeForge()
        shown.display_name = "GitHub"
        self.manifest = Manifest.model_validate(yaml.safe_load(
            f"validate:\n  test: \"{GATE}\"\nchecks:\n  {NAME}:\n    findings: comment\n"
            f"    marker: '{MARKER}'\n    author: {PUBLISHER}\n{declare}"))
        machine = _runner(self.repo, FakeTracker(_sizing_ticket_id("12")), self.manifest,
                          tmp_path, agent=self.fixer, forge=shown)
        project = SimpleNamespace(name="p", forge=None, tracker=SimpleNamespace(repo="acme/x"))
        gh = self.gh

        def a_forge(_project) -> GitHubForge:
            forge = GitHubForge("acme/x")
            vars(forge)["_gh"] = gh
            return forge

        monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
        monkeypatch.setattr(acts, "_forge_for", a_forge)
        monkeypatch.setattr(acts, "_worker_checkout",
                            lambda _p, _r: (self.repo, self.manifest, "", ""))
        monkeypatch.setattr(acts, "_ref_repo", lambda _p, _i: ("acme/x", ""))
        monkeypatch.setattr(acts, "_runner_view", lambda _p, _i: (project, ""))
        monkeypatch.setattr(acts, "_resolved_image", lambda _p, sandbox: "")
        monkeypatch.setattr(acts, "installed_box_traits", lambda _s: SimpleNamespace(remote=False))
        monkeypatch.setattr(acts, "build_runner", lambda *a, **kw: machine)
        monkeypatch.setattr(acts.time, "sleep", lambda _s: None)

    def tip(self) -> str:
        return subprocess.run(["git", "--git-dir", str(self.origin), "rev-parse", BRANCH],
                              capture_output=True, text=True, check=True).stdout.strip()

    def mocks(self):
        @activity.defn(name="repair_ci")
        async def repair(inp: CiRepairInput) -> RunResult:
            return await asyncio.to_thread(acts._run_ci_repair, inp, "run")

        gone = {base.mock_read, base.mock_repair, base.mock_mark, base.mock_notify}
        return [m for m in base.MOCKS if m not in gone] + [
            acts.read_ci_checks, acts.rerun_declared_check, repair, _mark, _notify]


@engine
async def test_a_check_that_fails_twice_with_findings_and_then_passes_is_two_ci_repairs__real_git_real_gate(
        env, monkeypatch, tmp_path, git_bed):
    """REAL CONDITIONS, B1 + B4. The change under review is red on the real gate, the first repair
    is still red, the second is green: two CI repairs, each from the review's findings of the head
    it reviewed; `adjust_passes` is untouched, and the job is at the merge gate, which still offers
    every adjust. `ChecksOnPush` runs the real gate on each head the branch reaches and publishes
    the review naming it."""
    real = _Real(monkeypatch, tmp_path, git_bed, bodies=("a * b", "a + b"))
    ci = ChecksOnPush(real.gh, origin=real.origin, branch=BRANCH, check=NAME, gate=GATE,
                      review=lambda sha, ok: _review(sha, "no findings" if ok else
                                                     f"1. `app.add` is wrong on {sha[:7]}."))
    real.gh.on_read = ci
    base._reset(base.GREEN, open_for=10_000)
    _MARKS.clear()

    async def at_the_gate(h, env):
        for _ in range(600):
            g = await h.query(JobWorkflow.awaiting_merge)
            if g and g.get("gate_live") and not g.get("working") and len(real.fixer.briefs) == 2:
                return g
            await env.sleep(timedelta(minutes=1))
        raise AssertionError(f"never at the merge gate: {len(real.fixer.briefs)} repairs")

    _, gate = await _go_with(env, real.mocks(), at_the_gate)
    first, second = real.fixer.briefs
    assert f"on {real.reviewed[:7]}" in first and FINDINGS_HEADING in first
    assert f"on {real.reviewed[:7]}" not in second, "the second repair read the first head's review"
    assert [ok for _h, ok in ci.runs] == [False, False, True], ci.runs
    assert ci.runs[0][0] == real.reviewed and ci.runs[-1][0] == real.tip()
    assert gate["adjusts_left"] == gate["adjust_passes"], f"adjusts were spent: {gate}"
    assert _MARKS == [], f"the job parked on a check: {[m.note for m in _MARKS]}"


@engine
async def test_an_inconclusive_review_is_re_run_once_then_a_person_is_asked_and_no_agent_runs__real_git(
        env, monkeypatch, tmp_path, git_bed):
    """REAL CONDITIONS, B2. The required status is red with the description `Inconclusive` and the
    head's comment has no finding: the declared workflow is dispatched once, with the pull
    request's number; the verdict stays what it was, so a person is asked; no repair pass ran and
    the branch on the forge is where it was."""
    real = _Real(monkeypatch, tmp_path, git_bed, declare=(
        "    inconclusive: [Inconclusive, Review unavailable]\n    rerun_workflow: review.yml\n"))
    real.gh.head = real.reviewed
    real.gh.set_check(NAME, "fail", description="Inconclusive")
    real.gh.comment(_review(real.reviewed, "The evidence is not enough to say."))
    base._reset(base.GREEN, open_for=10_000)
    _MARKS.clear()
    _, parked = await _go_with(env, real.mocks(), _park_after)
    assert real.gh.dispatched == [["workflow", "run", "review.yml", "--repo", "acme/x",
                                   "-f", "pr=1"]]
    assert real.fixer.briefs == [] and real.tip() == real.reviewed
    assert NAME in parked["note"] and "without a verdict" in parked["note"]
    assert "ran it again once" in parked["note"]
    assert [m.state for m in _MARKS] == ["blocked"]


@engine
async def test_without_a_declared_workflow_the_linked_run_is_re_run_once_then_a_person_is_asked__real_git(
        env, monkeypatch, tmp_path, git_bed):
    """REAL CONDITIONS, B2 WITHOUT `rerun_workflow` (review finding 2): the project lists the words
    and no workflow. The workflow run that published the status is re-run once, whole, through
    the real `GitHubForge`; the verdict stays what it was, so a person is asked, and no agent ran."""
    real = _Real(monkeypatch, tmp_path, git_bed, declare=(
        "    inconclusive: [Inconclusive, Review unavailable]\n"))
    real.gh.head = real.reviewed
    real.gh.set_check(NAME, "fail", description="Inconclusive")
    real.gh.checks[0]["link"] = OWN_RUN
    real.gh.comment(_review(real.reviewed, "The evidence is not enough to say."))
    base._reset(base.GREEN, open_for=10_000)
    _MARKS.clear()
    _, parked = await _go_with(env, real.mocks(), _park_after)
    assert real.gh.dispatched == [["run", "rerun", "4242", "--repo", "acme/x"]]
    assert real.fixer.briefs == [] and real.tip() == real.reviewed
    assert "ran it again once" in parked["note"], parked["note"]


async def _go_with(env, mocks, until):
    async with Worker(env.client, task_queue=base.TQ, workflows=[JobWorkflow], activities=mocks):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="12", promote=False,
                                       merge_deadline_days=3650),
            id=f"wf-{uuid.uuid4()}", task_queue=base.TQ)
        got = await until(h, env)
        await h.terminate()
        return h, got


def test_a_credential_the_tech_leads_advice_quotes_reaches_no_reader(monkeypatch):
    """In every field, and before the field is cut (#447): the comment on the card, and what goes
    back to the parked decision."""
    token = "ghp_" + "q7" + "ADVICEKEY" * 4
    said = {"summary": "s" * 590 + " " + token, "recommend": "resume " + token,
            "rationale": "the log holds " + token, "watch_outs": "w" * 390 + " " + token}
    _the_judge(monkeypatch, "resume")

    class Judge:
        def advise(self, *, sandbox, workspace, situation):
            return SimpleNamespace(summary="```json\n" + json.dumps(said) + "\n```")

    posted: list[str] = []
    monkeypatch.setattr(acts, "_judge_for", lambda _p: Judge())
    monkeypatch.setattr(acts, "_tracker_for", lambda _p: SimpleNamespace(
        comment=lambda _card, body: posted.append(body)))

    advice = acts._do_coordinate(_item())

    assert posted, "no comment was posted — nothing is measured"
    assert token[:8] not in posted[0] + json.dumps(advice)
