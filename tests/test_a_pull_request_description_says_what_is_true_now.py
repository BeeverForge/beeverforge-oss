"""A pull request's description says what is true NOW, not what was true when it opened.

Seen on a deployment: a card's workspace could not be prepared (an impossible tool pin in the
repository's dev requirements), the builder's one repair pass loosened the pin, and the pull request
opened saying "Review — rejected (score 30)", "This change loosens the project's own checks, so it
does not merge by itself" and "the builder's one repair pass changed `requirements-dev.txt` … those
changes are part of this pull request". The Tech Lead's one pass put the pin back, the re-read
approved it (score 97) and the policy merged it. At the merge the description still said all three,
and ended "[cut to fit this forge's description limit]": the second pass appeared nowhere on it.

THE RULE, as `orchestrator/description.py` keeps it, from the forge's current state:
  * the review section is the latest verdict;
  * the paragraph about the project's own checks is re-read from the CURRENT diff, and says so when
    nothing is loosened any more;
  * the setup repair's paragraph says it was undone when none of its files differs from the base;
  * the state comes first and the history after, and the history is cut first.
And the job asks for it before a merge the policy makes (the real workflow, on a test server).
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.contracts.review import AcceptanceCheck
from beeverforge.contracts.run import PassAccount, SetupRepair
from beeverforge.orchestrator import description
from beeverforge.orchestrator.machine import _plan_lines, _review_lines
from beeverforge.policy import loosened
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import (
    CoordinatorSayInput,
    HoldSyncInput,
    KnowledgeRefreshInput,
    MergeCheckInput,
    MergedInput,
    PrDescriptionInput,
    PreflightInput,
    PreflightVerdict,
    PrEndingInput,
    PrSeen,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

PR = "https://github.com/acme/app/pull/44"


def _diff(path: str, *lines: str) -> str:
    return "\n".join((f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}",
                      "@@ -1,5 +1,6 @@", *lines)) + "\n"


#: the pin loosened by the builder's repair, as the pull request opened
FIRST = _diff("requirements-dev.txt", "-ruff==0.99.0", "+ruff==0.6.9", " pytest==8.3.3") + _diff(
    "app.py", "+x = 1")
#: …and as it stands once the Tech Lead's pass put the pin back
NOW = _diff("app.py", "+x = 1")

REPAIR = SetupRepair(command="pip install -r requirements-dev.txt", exit_code=1,
                     changed=["requirements-dev.txt"], head="abcdef0123456789")
REJECTED = ReviewResult(decision="rejected", score=30, summary="It loosens a pin.")
APPROVED = ReviewResult(decision="approved", score=97, summary="The pin is back; all met.")
SETUP_PASS = PassAccount(kind="setup repair", words="loosened the pin", head="abcdef012345")
TL_PASS = PassAccount(kind="adjust", words="put the pin back", head="123456abcdef")


def _opening(passes: list[PassAccount] | None = None) -> str:
    """The description as the pull request opened, with the sections that go stale."""
    rows = ["Closes card 44.", "", "## Objective", "Add x.", "", "## Validations",
            "- ✅ `lint`: `ruff check` (exit 0)", "", *_review_lines(REJECTED), "",
            loosened.reason(loosened.said(FIRST)), "", REPAIR.said(), "",
            "## What the agent says it did", "> added x", "", "Cost: $0.4200"]
    body = "\n".join(rows)
    return description.bring_up_to_date(body, review=None, diff=None, passes=passes or [])


def test_THE_DEFECT_after_a_pass_that_undoes_a_loosening_the_description_no_longer_says_it():
    now = description.bring_up_to_date(_opening(), review=APPROVED, diff=NOW, setup_repair=REPAIR,
                                       passes=[SETUP_PASS, TL_PASS])

    assert "does not merge by itself" not in now, now
    assert "**This change loosens the project's own checks**" not in now, now
    assert "part of this pull request" not in now, now
    assert description.NO_LONGER_LOOSENS in now
    assert "a later pass undid that" in now, now


def test_the_review_line_is_the_latest_verdict():
    now = description.bring_up_to_date(_opening(), review=APPROVED, diff=NOW)

    assert "## Review — approved (score 97)" in now and "rejected (score 30)" not in now, now


def test_each_pass_is_listed_with_what_it_changed():
    now = description.bring_up_to_date(_opening(), review=APPROVED, diff=NOW,
                                       passes=[SETUP_PASS, TL_PASS])

    assert "loosened the pin" in now and "put the pin back" in now, now


def test_what_is_still_loosened_is_said_from_the_diff_as_it_stands_and_nothing_else():
    again = _diff("requirements-dev.txt", "-mypy==1.11.2", " pytest==8.3.3")

    now = description.bring_up_to_date(_opening(), review=APPROVED, diff=again,
                                       setup_repair=REPAIR)

    assert "**This change loosens the project's own checks**" in now
    assert "`mypy`" in now and "`ruff`" not in now, now
    assert "part of this pull request" in now, "the repair's file is still in the change"


def test_a_diff_nobody_could_read_changes_no_claim_about_the_checks():
    body = _opening()

    assert description.bring_up_to_date(body, review=None, diff=None, setup_repair=REPAIR) == body


def test_what_follows_the_review_is_not_taken_with_it():
    rows = _opening().splitlines()
    at = rows.index("## What the agent says it did")
    rows[at:at] = ["risk: normal — touches `app.py`", ""]

    now = description.bring_up_to_date("\n".join(rows), review=APPROVED, diff=NOW)

    assert "risk: normal — touches `app.py`" in now, now


def test_it_is_idempotent():
    once = description.bring_up_to_date(_opening(), review=APPROVED, diff=NOW,
                                        setup_repair=REPAIR, passes=[SETUP_PASS, TL_PASS])

    assert description.bring_up_to_date(once, review=APPROVED, diff=NOW, setup_repair=REPAIR,
                                        passes=[SETUP_PASS, TL_PASS]) == once


def test_the_state_comes_first_and_the_history_is_cut_first_on_a_forge_with_a_limit():
    passes = [PassAccount(kind=f"gate repair {i}", head=f"{i:012x}",
                          words=f"pass {i} " + "w" * 120) for i in range(1, 9)]
    body = _opening(passes)
    limit = len(body) - 200

    now = description.bring_up_to_date(body, review=APPROVED, diff=NOW, setup_repair=REPAIR,
                                       passes=[TL_PASS], ceiling=(limit, len))

    assert len(now) <= limit, (len(now), limit)
    assert "## Review — approved (score 97)" in now and description.NO_LONGER_LOOSENS in now
    assert "Cost: $0.4200" in now
    assert "put the pin back" in now, "the newest pass is the last history to go"
    assert "pass 1 " not in now, "the oldest pass is the first history to go"


# ── ONE COMPOSITION FROM THE CURRENT FACTS: the criteria, every pass, one cut note ───────────────


def _criteria_result(review: ReviewResult) -> RunResult:
    return RunResult(ticket_id="44", state=JobState.PR_OPEN, proofs=["reading", "reading"],
                     criteria=["it adds x", "only docs change"], review=review)


def _checks(status: str) -> list[AcceptanceCheck]:
    return [AcceptanceCheck(criterion="1. it adds x", status="passed", evidence="app.py"),
            AcceptanceCheck(criterion="2. only docs change", status=status,
                            evidence="the diff also changes requirements-dev.txt")]


FIRST_READ = REJECTED.model_copy(update={"acceptance": _checks("failed")})
LATEST_READ = APPROVED.model_copy(update={"acceptance": _checks("passed")})


def _opened_with_criteria(extra: list[str] | None = None) -> str:
    rows = _opening().splitlines()
    at = rows.index("## What the agent says it did")
    rows[at:at] = [*_plan_lines(_criteria_result(FIRST_READ))[1:], "", *(extra or [])]
    return "\n".join(rows)


def test_THE_DEFECT_after_a_re_review_that_approves_each_criterion_shows_the_latest_verdict():
    body = _opened_with_criteria()
    assert "NOT MET" in body, "the opening said it: the fixture is the defect's first state"

    now = description.bring_up_to_date(
        body, review=LATEST_READ, diff=NOW, setup_repair=REPAIR,
        criteria=_plan_lines(_criteria_result(LATEST_READ)))

    assert "NOT MET" not in now, now
    assert "2. `reading` — proven" in now, now
    assert "## How each criterion is proven" in now and "## What the agent says it did" in now
    assert description.bring_up_to_date(
        now, review=LATEST_READ, diff=NOW, setup_repair=REPAIR,
        criteria=_plan_lines(_criteria_result(LATEST_READ))) == now


def test_THE_DEFECT_a_pass_a_person_asked_for_is_listed_with_who_asked_and_what_it_put_back():
    wf = JobWorkflow()
    passed = RunResult(ticket_id="44", state=JobState.PR_OPEN, code_changed=True,
                       pass_changed=["requirements-dev.txt"],
                       pass_restored=["requirements-dev.txt"], agent_passes=[TL_PASS])
    wf._an_asked_pass_is_listed(passed, "Ana", "asked for a change")
    [asked] = wf._asked_passes
    # the machine's own line for the pass is already there, with the agent's words only
    body = description.bring_up_to_date(_opening([SETUP_PASS, TL_PASS]), review=None, diff=None)

    now = description.bring_up_to_date(body, review=APPROVED, diff=NOW, setup_repair=REPAIR,
                                       passes=[SETUP_PASS, asked])

    assert "Ana asked for a change" in now and "put back `requirements-dev.txt`" in now, now
    assert "put the pin back" in now and now.count("> - adjust") == 1, now
    assert "setup repair" in now


def test_THE_DEFECT_an_old_cut_note_is_taken_out_and_at_most_one_stands_at_the_end():
    note = "[cut to fit this forge's description limit]"
    rows = _opening().splitlines()
    at = rows.index("## Validations")
    rows[at:at] = ["- a knowledge bullet that was cut thr", "", note, ""]
    body = "\n".join(rows)

    now = description.bring_up_to_date(body, review=APPROVED, diff=NOW, setup_repair=REPAIR,
                                       passes=[SETUP_PASS, TL_PASS])
    again = description.bring_up_to_date(now, review=APPROVED, diff=NOW, setup_repair=REPAIR,
                                         passes=[SETUP_PASS, TL_PASS])

    assert note not in now and again == now, now
    assert "## Review — approved (score 97)" in now and "Cost: $0.4200" in now
    assert description.NO_LONGER_LOOSENS in now


# ── the job asks for it before a merge the policy makes ──────────────────────────────────────────

pytestmark = [pytest.mark.owns_its_engine]

TQ = "test-the-description-is-current"
ASKED: list[PrDescriptionInput] = []
STATE = {"status": "open"}


@pytest.fixture(autouse=True)
def _fresh():
    ASKED.clear()
    STATE["status"] = "open"


@activity.defn(name="run_job")
async def opens_with_an_armed_auto_merge(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR, auto_merge=True,
                     review=APPROVED, setup_repair=REPAIR)


@activity.defn(name="refresh_pr_description")
async def spy_description(inp: PrDescriptionInput) -> bool:
    ASKED.append(inp)
    return True


@activity.defn(name="check_pr_status")
async def forge_status(inp: MergeCheckInput) -> str:
    return STATE["status"]


@activity.defn(name="the_pr_ending")
async def watch_sees_nothing(inp: PrEndingInput) -> PrSeen:
    raise RuntimeError("still open")


@activity.defn(name="settle_ticket")
async def settle(inp: HoldSyncInput) -> str:
    return inp.state


@activity.defn(name="tell_the_requester_it_merged")
async def told(inp: MergedInput) -> bool:
    return True


@activity.defn(name="preflight_check")
async def fits(inp: PreflightInput) -> PreflightVerdict:
    return PreflightVerdict(verdict="fit")


@activity.defn(name="notify_coordinator_say")
async def quiet(inp: CoordinatorSayInput) -> None:
    return None


@activity.defn(name="fetch_ticket_title")
async def a_title(inp) -> str:
    return "the card"


@activity.defn(name="record_outcome")
async def journalled(inp: HoldSyncInput) -> str:
    return "ok"


@activity.defn(name="refresh_knowledge")
async def refreshed(inp: KnowledgeRefreshInput) -> str:
    return "published"


@activity.defn(name="read_ci_checks")
async def green(inp: MergeCheckInput) -> CiDecision:
    return CiDecision(verdict="success")


@activity.defn(name="pr_mergeable_state")
async def blocked(inp: MergeCheckInput) -> str:
    return "blocked"


@activity.defn(name="mark_needs_action")
async def mark(inp: HoldSyncInput) -> str:
    return ""


@activity.defn(name="stop_job")
async def stopped(inp: RunJobInput) -> int:
    return 1


QUIET = [opens_with_an_armed_auto_merge, spy_description, forge_status, watch_sees_nothing, settle,
         told, fits, quiet, a_title, journalled, refreshed, green, blocked, mark, stopped]


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def test_THE_DEFECT_the_description_is_brought_up_to_date_before_an_automatic_merge(env):
    from beeverforge.runtime.temporal.io import JobParams

    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=QUIET):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="10", promote=False),
            id=tv.job_id("p", "10"), task_queue=TQ)
        await env.sleep(timedelta(minutes=5))
        assert ASKED, "the job waited on its armed merge and the description was never refreshed"
        STATE["status"] = "merged"
        result = await h.result()

    assert result.state == JobState.MERGED
    [asked] = ASKED
    assert asked.pr_url == PR and asked.review == APPROVED and asked.setup_repair == REPAIR
    assert asked.proof_of is not None and asked.proof_of.agent_account == "", \
        "the criteria are composed from the card's result, without its long texts"
