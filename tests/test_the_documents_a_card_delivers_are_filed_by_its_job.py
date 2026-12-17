"""The documents a card delivers are filed into the product's context repository by its job, and
the card is delivered when they are (T7, WRITE — the job and the start check).

WHAT IT COST BEFORE: a design record a business person asked for took the lane, opened a pull
request in the code repository, waited for a merge, and set off the deploy of the whole
application; one card stayed "not delivered" for three days because that deploy failed.

What is pinned here, on the real `JobWorkflow` over the engine's time-skipping environment with the
activities doubled (each records what it was asked):

  1. a card of documents only: the run hands them back, the job files them (`file_documents`) and
     settles the card Done — no merge watch, no pull request status, no deploy; the agent ran once;
  2. a filing that fails parks the job, the card NOT delivered and the documents KEPT; the operators
     are told by the park; `resume` files them again and never runs the agent;
  3. a card of code and a document: the document is filed once the pull request merged, and the
     merge's tail goes on as always;
  4. a code card files nothing;
and, on the real local board, the start check writes what a card delivers on it, through its door,
with one comment — before it starts — and writes nothing on a code card or a project with no
context repository.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from temporalio import activity
from temporalio.client import Client, WorkflowHandle
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.run import DeliveredDocument
from beeverforge.runtime.temporal.io import (
    FiledDocuments,
    FileDocumentsInput,
    GatherInput,
    GatherVerdict,
    HoldSyncInput,
    JobParams,
    MergeCheckInput,
    PreflightInput,
    PreflightVerdict,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import the_git_bed

TQ = "test-documents-are-filed"
pytestmark = pytest.mark.owns_its_engine
git_bed = the_git_bed.git_bed

RECORD = DeliveredDocument(path="design-records/0004-the-history-is-kept-a-week.md",
                           text="# ADR-0004: The history is kept a week\n")

#: what each double was asked, in order
_RUNS: list[RunJobInput] = []
_FILINGS: list[FileDocumentsInput] = []
_SETTLED: list[HoldSyncInput] = []
_PR_READS: list[str] = []
#: what the run hands back, and what each filing answers (`True` filed, else why not)
_RUN: list[RunResult] = []
_FILES: list[object] = []


@activity.defn(name="run_job")
async def run_job(inp: RunJobInput) -> RunResult:
    _RUNS.append(inp)
    answer = _RUN.pop(0) if len(_RUN) > 1 else _RUN[0]
    return answer.model_copy(update={"ticket_id": inp.issue})


@activity.defn(name="file_documents")
async def file_documents(inp: FileDocumentsInput) -> FiledDocuments:
    _FILINGS.append(inp)
    answer = _FILES.pop(0) if _FILES else True
    if answer is True:
        return FiledDocuments(ok=True, repo="acme/shop-context", commit="c0ffee" * 6 + "c0ff",
                              paths=[d.path for d in inp.documents],
                              links=[f"/api/product/p/documents/file/{d.path}"
                                     for d in inp.documents])
    return FiledDocuments(ok=False, repo="acme/shop-context", detail=str(answer))


@activity.defn(name="settle_ticket")
async def settle(inp: HoldSyncInput) -> str:
    _SETTLED.append(inp)
    return inp.state


@activity.defn(name="check_pr_status")
async def pr_status(inp: MergeCheckInput) -> str:
    _PR_READS.append(inp.pr_url)
    return "merged"


@activity.defn(name="preflight_check")
async def fits(inp: PreflightInput) -> PreflightVerdict:
    return PreflightVerdict(verdict="fit")


@activity.defn(name="gather_context")
async def gathered(inp: GatherInput) -> GatherVerdict:
    return GatherVerdict(verdict="proceed")


@activity.defn(name="mark_needs_action")
async def mark(inp: HoldSyncInput) -> str:
    return "somebody"


@activity.defn(name="diagnose_impediment")
async def diagnose(inp: HoldSyncInput) -> bool:
    return False


@activity.defn(name="fetch_ticket_title")
async def title(inp) -> str:
    return "Keep a week of price history"


@activity.defn(name="refresh_knowledge")
async def refresh(inp) -> str:
    return "published"


@activity.defn(name="notify_coordinator_say")
async def say(inp) -> None:
    return None


@activity.defn(name="tell_the_requester_it_merged")
async def told_merged(inp) -> bool:
    return True


@activity.defn(name="tell_the_requester")
async def told(inp) -> bool:
    return True


@activity.defn(name="record_outcome")
async def journalled(inp: HoldSyncInput) -> str:
    return "ok"


@activity.defn(name="record_job_metrics")
async def measured(inp) -> None:
    return None


MOCKS = [run_job, file_documents, settle, pr_status, fits, gathered, mark, diagnose, title,
         refresh, say, told_merged, told, journalled, measured]


@pytest.fixture(autouse=True)
def _fresh():
    for kept in (_RUNS, _FILINGS, _SETTLED, _PR_READS, _RUN, _FILES):
        kept.clear()
    yield


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _start(client: Client) -> WorkflowHandle:
    return await client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue="31", promote=False),
        id=f"wf-{uuid.uuid4()}", task_queue=TQ)


async def _wait_for_park(h: WorkflowHandle, env: WorkflowEnvironment) -> dict:
    for _ in range(60):
        parked = await h.query(JobWorkflow.awaiting_action)
        if parked:
            return parked
        await env.sleep(timedelta(seconds=1))
    raise AssertionError("the job never parked")


def _documents_ready() -> RunResult:
    return RunResult(ticket_id="31", state=JobState.DOCUMENTS_READY, branch="beeverforge/31",
                     delivers="documents", documents=[RECORD], note="written and read")


async def test_a_card_of_documents_is_filed_and_delivered_with_no_merge_and_no_deploy(env):
    _RUN.append(_documents_ready())
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS):
        result = await (await _start(env.client)).result()

    assert result.state == JobState.DONE, result.note
    assert len(_RUNS) == 1 and len(_FILINGS) == 1
    assert _FILINGS[0].documents == [RECORD] and _FILINGS[0].delivers == "documents"
    assert _FILINGS[0].title == "Keep a week of price history" and _FILINGS[0].pr_url == ""
    assert _PR_READS == [], "a card of documents only waited on a pull request"
    assert [s.state for s in _SETTLED] == ["done"], "the card was not delivered by its filing"
    said = _SETTLED[0].note
    assert RECORD.path in said and "No pull request, no merge and no deploy" in said
    assert f"/api/product/p/documents/file/{RECORD.path}" in said, "no link to the document"


async def test_a_filing_that_fails_parks_keeps_the_documents_and_a_resume_files_them_again(env):
    _RUN.append(_documents_ready())
    _FILES.append("the repository does not take a direct commit (protected branch)")
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await _start(env.client)
        parked = await _wait_for_park(h, env)
        assert "could not be filed" in parked["note"] and "Nothing is lost" in parked["note"]
        assert "protected branch" in parked["note"] and RECORD.path in parked["note"]
        assert [s.state for s in _SETTLED] == [], "a card whose filing failed was delivered"

        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        result = await h.result()

    assert result.state == JobState.DONE
    assert len(_RUNS) == 1, "the resume ran the builder again instead of filing again"
    assert [f.documents for f in _FILINGS] == [[RECORD], [RECORD]], "the documents were lost"
    assert [s.state for s in _SETTLED] == ["done"]


async def test_a_pause_hands_what_was_written_to_the_resumed_run_and_it_is_filed(env):
    """THE PAUSE PATH: the run pauses on the usage limit carrying what its builder wrote in the
    outbox; the job resumes it, handing that back as the next attempt's starting point."""
    _RUN.append(RunResult(ticket_id="31", state=JobState.PAUSED, note="rate limited",
                          resume_handle="sess-abc", delivers="documents", documents=[RECORD]))
    _RUN.append(_documents_ready())
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS):
        result = await (await _start(env.client)).result()

    assert result.state == JobState.DONE, result.note
    assert len(_RUNS) == 2 and _RUNS[0].outbox == [] and _RUNS[1].outbox == [RECORD], \
        "the resumed run was not handed what the paused one wrote"
    assert _RUNS[1].resume_handle == "sess-abc" and len(_FILINGS) == 1


async def test_a_card_of_code_and_a_record_files_the_record_when_its_pull_request_merges(env):
    _RUN.append(RunResult(ticket_id="31", state=JobState.MERGED, branch="beeverforge/31",
                          pr_url="https://forge/pr/9", delivers="both", documents=[RECORD]))
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS):
        result = await (await _start(env.client)).result()

    assert result.state == JobState.MERGED
    assert len(_FILINGS) == 1 and _FILINGS[0].pr_url == "https://forge/pr/9"
    assert _FILINGS[0].delivers == "both"
    assert [s.state for s in _SETTLED] == ["done"], "the merge's own tail did not go on"


async def test_a_card_of_code_and_a_record_whose_pull_request_was_merged_by_hand_files_the_record(
        env):
    """THE OTHER ROAD TO A MERGE (#766): the job parked after its pull request was opened, a person
    merged it by hand and resumed. The job ends there, and the record the card also delivers was
    dropped with the workflow: merged code, no record, and a card that reads Done."""
    _RUN.append(RunResult(ticket_id="31", state=JobState.ON_HOLD, branch="beeverforge/31",
                          pr_url="https://forge/pr/9", delivers="both", documents=[RECORD],
                          note="CI is red"))
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await _start(env.client)
        await _wait_for_park(h, env)
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        result = await h.result()

    assert result.state == JobState.MERGED, result.note
    assert [f.documents for f in _FILINGS] == [[RECORD]], \
        "the record of a card whose pull request was merged by hand was never filed"
    assert _FILINGS[0].pr_url == "https://forge/pr/9"


async def test_a_filing_that_fails_after_a_merge_by_hand_parks_and_the_card_is_not_settled_done(
        env):
    _RUN.append(RunResult(ticket_id="31", state=JobState.ON_HOLD, branch="beeverforge/31",
                          pr_url="https://forge/pr/9", delivers="both", documents=[RECORD],
                          note="CI is red"))
    _FILES.append("the repository does not take a direct commit (protected branch)")
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await _start(env.client)
        await _wait_for_park(h, env)
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        parked = await _wait_for_park(h, env)
        assert "could not be filed" in parked["note"] and RECORD.path in parked["note"]
        assert [s.state for s in _SETTLED] == [], "a card whose record was not filed was Done"
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        result = await h.result()

    assert result.state == JobState.MERGED and len(_RUNS) == 1
    assert [f.documents for f in _FILINGS] == [[RECORD], [RECORD]]
    assert [s.state for s in _SETTLED] == ["done"]


async def test_documents_an_earlier_attempt_held_are_not_filed_by_a_later_attempt_that_wrote_none(
        env):
    """A hold keeps the documents it held for the resume that runs them again. When that resume is
    decided as code (a person said `delivers: code`), its merge must not file the old attempt's
    documents, which nothing read."""
    _RUN.append(RunResult(ticket_id="31", state=JobState.ON_HOLD, branch="beeverforge/31",
                          delivers="both", documents=[RECORD], note="the review rejected it"))
    _RUN.append(RunResult(ticket_id="31", state=JobState.MERGED, branch="beeverforge/31",
                          pr_url="https://forge/pr/9"))
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await _start(env.client)
        await _wait_for_park(h, env)
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        result = await h.result()

    assert result.state == JobState.MERGED and len(_RUNS) == 2
    assert _FILINGS == [], "the documents of an earlier attempt, which nothing read, were filed"


async def test_a_code_card_files_nothing(env):
    _RUN.append(RunResult(ticket_id="31", state=JobState.MERGED, branch="beeverforge/31",
                          pr_url="https://forge/pr/9"))
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=MOCKS):
        result = await (await _start(env.client)).result()
    assert result.state == JobState.MERGED and _FILINGS == []


# ── the start check says it on the card, before it starts ──────────────────────────────────────

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "design_records"


@pytest.fixture
def board(tmp_path, monkeypatch, git_bed):
    """A registered local project with a product whose context repository keeps its design
    records, its board made, and its tracker."""
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    context = the_git_bed.a_served_tree(git_bed, FIXTURE / "context", tmp_path / "context")
    # …and one whose product keeps no design records in its context repository: no folder
    bare = the_git_bed.a_served_tree(
        git_bed, Path(__file__).resolve().parent / "fixtures" / "the_builder_has_the_product" /
        "context", tmp_path / "no-records-context")
    served = {"acme/shop-context": context, "acme/plain-context": bare}
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo="", *, token=None: str(served.get(repo, context)))
    for name, where in (("BEEVERFORGE_BOARD_DB", "board.db"), ("BEEVERFORGE_REGISTRY",
                                                               "registry.yaml"),
                        ("BEEVERFORGE_LOG_DIR", "logs"), ("BEEVERFORGE_REPO_CACHE", "cache")):
        monkeypatch.setenv(name, str(tmp_path / where))
    registry = ProjectRegistry()
    for name, docs in (("shop", "acme/shop-context"), ("plain", ""),
                       ("unmoved", "acme/plain-context")):
        registry.add(Project(name=name, repo_path=str(tmp_path), language="en",
                             tracker=ProviderRef(kind="local", repo=name, options={}),
                             product=ProductConfig(docs_repo=docs) if docs else None))
        LocalBoardSetup().create(project=registry.get(name), owner="", title=name, token=None)
    forget_board()
    yield {name: (registry.get(name), build_tracker(registry.get(name)))
           for name in ("shop", "plain", "unmoved")}
    forget_board()


def _queued(project, tracker, title: str, body: str) -> str:
    from beeverforge.adapters.board import build_board

    ref = tracker.create_ticket(title=title, body=body).lstrip("#")
    build_board(project).set_column(issue=ref, issue_url="", name="To Do")
    return ref


def _comments(tracker, ref: str) -> list[str]:
    return [c.body for c in tracker.comments(ref) or []]


def test_the_start_check_writes_on_a_record_card_that_it_delivers_documents_once(board):
    from beeverforge.runtime.temporal.activities import _say_what_it_delivers

    project, tracker = board["shop"]
    ref = _queued(project, tracker, "ADR proposal: keep a week of price history",
                  "## Objective\n\nWrite the design record for the price history.\n")

    assert _say_what_it_delivers(project, tracker, tracker.get_ticket(ref), lang="en") == \
        "documents"
    card = tracker.get_ticket(ref)
    assert card.delivers == "documents", "what the card delivers is not written on it"
    said = [c for c in _comments(tracker, ref) if "no pull request in the code repository" in c]
    assert len(said) == 1 and "design-records/" in said[0]

    # ONCE: a card that says it is not written again
    assert _say_what_it_delivers(project, tracker, card, lang="en") == "documents"
    assert len([c for c in _comments(tracker, ref) if "no pull request" in c]) == 1


def test_the_start_check_writes_nothing_on_a_code_card_or_a_project_with_no_context(board):
    from beeverforge.runtime.temporal.activities import _say_what_it_delivers

    project, tracker = board["shop"]
    body = "## Objective\n\nThe totals add up.\n"
    ref = _queued(project, tracker, "Fix the totals", body)
    assert _say_what_it_delivers(project, tracker, tracker.get_ticket(ref), lang="en") == "code"
    assert tracker.get_ticket(ref).delivers is None and _comments(tracker, ref) == []

    plain, plain_tracker = board["plain"]
    ref = _queued(plain, plain_tracker, "ADR proposal: keep a week of price history", body)
    assert _say_what_it_delivers(plain, plain_tracker, plain_tracker.get_ticket(ref),
                                 lang="en") == ""
    assert plain_tracker.get_ticket(ref).delivers is None and _comments(plain_tracker, ref) == []


def test_the_start_check_writes_nothing_on_a_record_card_of_a_product_whose_records_are_not_there(
        board):
    """THE FOLDER IS THE ONE SWITCH: a product with a context repository and no `design-records/`
    in it has its record card left exactly as written, and nothing said on it."""
    from beeverforge.runtime.temporal.activities import _say_what_it_delivers

    project, tracker = board["unmoved"]
    ref = _queued(project, tracker, "ADR proposal: keep a week of price history",
                  "## Objective\n\nWrite the design record for the price history.\n")
    body = tracker.get_ticket(ref).raw
    assert _say_what_it_delivers(project, tracker, tracker.get_ticket(ref), lang="en") == "code"
    assert tracker.get_ticket(ref).raw == body and _comments(tracker, ref) == []


def test_the_start_check_says_it_before_the_sizer_is_paid_for():
    """WHERE IT IS SAID: the start check (`_do_preflight`) asks it of every card it does not return
    as not ready, before the sizer's pass — read off its syntax tree, since a whole start check
    with a sizer and a forge is not what this file drives."""
    import ast
    import inspect
    import textwrap

    from beeverforge.runtime.temporal import activities

    tree = ast.parse(textwrap.dedent(inspect.getsource(activities._do_preflight)))
    calls = [(n.lineno, getattr(n.func, "id", getattr(n.func, "attr", "")),
              getattr(getattr(n.func, "value", None), "id", "")) for n in ast.walk(tree)
             if isinstance(n, ast.Call)]
    said = [line for line, name, _of in calls if name == "_say_what_it_delivers"]
    # THE SIZER'S PASS IS THE REHEARSAL'S ONE CALL since the door moved before the lane
    # (`rehearsal.ask`, which calls the harness's `size`)
    sized = [line for line, name, of in calls
             if name == "size" or (name == "ask" and of == "rehearsal")]
    assert said and sized and said[0] < min(sized), \
        "the start check does not say what the card delivers before it sizes it"


def _worker_side(monkeypatch):
    """The worker's own `run_job`, over a runner double that records what it was handed."""
    from types import SimpleNamespace

    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.runtime import endings

    ran: list[dict] = []
    project = SimpleNamespace(name="p", knowledge_experiment=False)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(acts, "_runner_view", lambda _p, _i: (project, ""))
    monkeypatch.setattr(acts, "installed_box_traits", lambda _s: SimpleNamespace(remote=False))
    monkeypatch.setattr(endings, "instruction_for", lambda _p, _card, *, tracker: [])

    def runner(*_a, **_kw):
        def run(issue, **kw):
            ran.append(kw)
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)

        return SimpleNamespace(run=run, tracker=object(), knowledge_arm=lambda: None)

    monkeypatch.setattr(acts, "build_runner", runner)
    return acts, ran


def test_the_worker_hands_the_run_what_an_earlier_attempt_wrote(monkeypatch):
    acts, ran = _worker_side(monkeypatch)
    acts._do_run_job(RunJobInput(project="p", issue="31", sandbox="worktree",  # noqa: SLF001
                                 outbox=[RECORD]))
    acts._do_run_job(RunJobInput(project="p", issue="31", sandbox="worktree"))  # noqa: SLF001
    assert ran[0]["outbox"] == [RECORD] and "outbox" not in ran[1]


def test_a_card_whose_front_matter_cannot_be_read_keeps_its_body_and_is_told_instead(board):
    """`with_delivers` refuses a fence it cannot read (an anchor, here): the card's body is not
    rewritten — nothing of it is lost — and what it delivers is said on it as a comment."""
    from beeverforge.runtime.temporal.activities import _say_what_it_delivers

    project, tracker = board["shop"]
    body = ("---\nrequester: &who \"ana\"\nalso: *who\n---\n## Objective\n\n"
            "Write the design record for the price history.\n")
    ref = _queued(project, tracker, "ADR proposal: keep a week of price history", body)
    kept = tracker.get_ticket(ref).raw

    assert _say_what_it_delivers(project, tracker, tracker.get_ticket(ref), lang="en") == \
        "documents"
    assert tracker.get_ticket(ref).raw == kept, "the card's body was rewritten or lost"
    said = [c for c in _comments(tracker, ref) if "no pull request in the code repository" in c]
    assert len(said) == 1, "what the card delivers was not said on it"
