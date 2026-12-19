"""One job whose worker is gone is one row nobody could ask, never an engine that went silent (#145).

A QUERY IS ANSWERED BY THE JOB'S WORKER, and the job list asks every running job up to three. The
queries had no bound of their own, so one silent job held the whole list until the engine's read
deadline; the read then remembered the ENGINE as silent, and the floor, the inbox, the cards and the
stream were refused for `BEEVERFORGE_ENGINE_UNREACHABLE_FOR`, although the engine had listed every
job. Measured with a stand-in's worker killed: 3.00 s, and the sentence "the engine did not answer
the job list within 3s".

THE CLOCK IS THE LOOP'S OWN, AND IT MOVES ONLY WHEN NOTHING IS LEFT TO RUN (`_Clock`): a timer fires
at its moment, a job that never answers never does, and a slow machine changes no outcome.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from temporalio.client import WorkflowExecutionStatus

from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.deadlines import read_deadline
from beeverforge.runtime.temporal.vocabulary import EngineUnreachable


class _Clock(asyncio.SelectorEventLoop):
    """A loop that jumps to its next timer instead of waiting for it."""

    def __init__(self) -> None:
        super().__init__()
        self.now = 0.0
        ready = self._selector.select

        def select(timeout=None):
            assert timeout is not None, "every task waits for something that will never happen"
            self.now += timeout
            return ready(0)

        self._selector.select = select

    def time(self) -> float:
        return self.now


def _run(main):
    """`main()` on a loop of its own: what it returned, and how long it took by that loop."""
    loop = _Clock()
    try:
        answer = loop.run_until_complete(main())
        left = [t for t in asyncio.all_tasks(loop) if not t.done()]
        assert left == [], "a question outlived the read that asked it"
        return answer, loop.now
    finally:
        loop.close()


async def _never(*_a, **_k):
    await asyncio.get_running_loop().create_future()


class _Wf:
    """A running job as the engine lists it, old enough to be called stuck."""

    def __init__(self, n: int) -> None:
        self.id, self.run_id = f"beeverforge-books-{n}", f"run-{n}"
        self.status = WorkflowExecutionStatus.RUNNING
        self.start_time = datetime.now(UTC) - timedelta(hours=48, minutes=n)
        self.close_time = None

    async def memo(self):
        return {"title": f"card {self.id}"}


class _Page:
    """A plain iterator, as the SDK's is: an abandoned async generator is closed by a task of its
    own, which the check for questions left running would count."""

    def __init__(self, wfs, answers: bool) -> None:
        self._left, self._answers = iter(wfs), answers

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._answers:
            await _never()
        try:
            return next(self._left)
        except StopIteration:
            raise StopAsyncIteration from None


PARK = {"kind": "impediment", "state": "on_hold", "note": "a person is needed"}


class _Engine:
    """Lists `jobs` running jobs. `silent` are the ones whose worker is gone; every other answers
    that it is parked. `describes` and `lists` are the engine's own answers."""

    def __init__(self, jobs: int, silent=(), *, lists=True, describes=True, verdict=True) -> None:
        self.wfs = [_Wf(n) for n in range(jobs)]
        self.silent = {f"beeverforge-books-{n}" for n in silent}
        self.lists, self.describes, self.verdict = lists, describes, verdict
        self.asked: list[str] = []

    def list_workflows(self, _query):
        return _Page(self.wfs, self.lists)

    def get_workflow_handle(self, wf_id, run_id=None):
        engine = self
        wf = next((w for w in self.wfs if w.id == wf_id), None)

        class _Handle:
            id = wf_id

            async def describe(self):
                if not engine.describes:
                    await _never()
                return wf

            async def query(self, question, *_a, **_k):
                engine.asked.append(wf_id)
                name = getattr(question, "__name__", str(question))
                if wf_id in engine.silent or (name == "verdict" and not engine.verdict):
                    await _never()
                if name == "recent":
                    return [{"id": 1, "text": f"from {wf_id}", "kind": "pickup"}]
                return dict(PARK) if name == "awaiting_action" else None

        return _Handle()

    def get_schedule_handle(self, _sid):
        async def describe():
            return SimpleNamespace(
                schedule=SimpleNamespace(state=SimpleNamespace(paused=False, note="")))
        return SimpleNamespace(describe=describe)


@pytest.fixture(autouse=True)
def _a_fresh_engine_memory(monkeypatch, tmp_path):
    monkeypatch.delenv("BEEVERFORGE_ENGINE_DEADLINE", raising=False)
    monkeypatch.delenv("BEEVERFORGE_LIST_CONCURRENCY", raising=False)
    # the breaker reads the machine's clock: an hour, so a slow machine never sees it close again
    monkeypatch.setenv("BEEVERFORGE_ENGINE_UNREACHABLE_FOR", "3600")
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    tv.reset_clients()
    yield
    tv.reset_clients()


def _by_issue(rows) -> dict[str, dict]:
    return {r["issue"]: r for r in rows}


# ── the list ────────────────────────────────────────────────────────────────────────────────────

def test_one_silent_job_is_marked_and_every_other_row_is_read():
    engine = _Engine(12, silent=[3])

    async def main():
        rows = await tv.list_jobs(engine, "default")
        return rows, await tv.intake(engine)

    (rows, intake), took = _run(main)
    read = _by_issue(rows)

    assert len(rows) == 12 and took < read_deadline()
    assert (read["3"]["state"], read["3"]["unread"]) == ("running", True)
    assert {(r["state"], r["unread"]) for n, r in read.items() if n != "3"} == {("on_hold", False)}
    assert tv.unreachable_for() == 0, "a job's silence was remembered as the engine's"
    assert intake["known"] is True


def test_a_silent_job_is_not_called_stuck_and_asks_nobody():
    """It is old enough to be, and whether it stands at a gate is what nobody could ask: the answer
    to a stuck job is to end it."""
    rows, _took = _run(lambda: tv.list_jobs(_Engine(1, silent=[0]), "default"))
    [row] = rows
    assert row["unread"] is True
    assert (row["wedged"], row["attention"], row["need"], row["options"]) == (
        False, False, None, None)


def test_a_job_that_answered_with_an_error_is_still_judged_by_its_age(monkeypatch):
    """A job whose workflow fails every task answers each query with that failure, and is the one
    `stop` exists for: it answered, so it is not unread."""
    engine = _Engine(1)
    real = engine.get_workflow_handle

    def handle(wf_id, run_id=None):
        found = real(wf_id, run_id)

        async def fails(*_a, **_k):
            raise RuntimeError("nondeterminism error")

        found.query = fails
        return found

    monkeypatch.setattr(engine, "get_workflow_handle", handle)
    rows, _took = _run(lambda: tv.list_jobs(engine, "default"))
    assert (rows[0]["state"], rows[0]["unread"], rows[0]["wedged"]) == ("running", False, True)


def test_a_floor_whose_every_worker_is_gone_is_still_listed_in_time():
    """Eight at a time, the fifty that one list takes are seven batches of silence."""
    engine = _Engine(50, silent=range(50))
    rows, took = _run(lambda: tv.list_jobs(engine, "default"))
    assert len(rows) == 50 and all(r["unread"] for r in rows)
    assert took < read_deadline() and tv.unreachable_for() == 0


@pytest.mark.parametrize("engine", [
    pytest.param(lambda: _Engine(3, lists=False), id="the listing"),
    pytest.param(lambda: _Engine(3, describes=False), id="a describe"),
])
def test_what_the_engine_itself_does_not_answer_is_the_engines_silence(engine):
    async def main():
        with pytest.raises(EngineUnreachable, match="BEEVERFORGE_ENGINE_DEADLINE"):
            await tv.list_jobs(engine(), "default")

    _answer, took = _run(main)
    assert took == read_deadline() and tv.unreachable_for() > 0


# ── the other reads that ask a job ──────────────────────────────────────────────────────────────

def test_opening_the_card_of_a_silent_job_says_so_and_closes_nothing():
    engine = _Engine(1, silent=[0])
    detail, took = _run(lambda: tv.job_detail(engine, "books", "0", "default"))
    assert (detail["state"], detail["unread"], detail["review"]) == ("running", True, None)
    assert "did not answer" in detail["why"]
    assert engine.asked == ["beeverforge-books-0"], "a job that did not answer was asked again"
    assert took < read_deadline() and tv.unreachable_for() == 0


def test_a_verdict_that_never_comes_leaves_the_card_readable():
    detail, took = _run(lambda: tv.job_detail(_Engine(1, verdict=False), "books", "0", "default"))
    assert (detail["state"], detail["review"]) == ("on_hold", None)
    assert took < read_deadline() and tv.unreachable_for() == 0


def test_a_silent_coordinator_takes_only_its_own_messages():
    engine = _Engine(3, silent=[1])
    said, took = _run(lambda: tv.coordinator_messages(engine))
    assert {m["text"] for m in said} == {"from beeverforge-books-0", "from beeverforge-books-2"}
    assert took < read_deadline() and tv.unreachable_for() == 0


# ── who reads the row does not take "could not ask" for "asks nobody" ───────────────────────────

ROW = {"project": "books", "issue": "7", "state": "running", "status": "running", "action": None,
       "attention": False, "unread": True, "title": "a card"}


@pytest.fixture
def listed(monkeypatch, tmp_path):
    from beeverforge.actions import catalog
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().add(Project(name="books", repo_path=str(tmp_path), language="en",
                                  tracker=ProviderRef(kind="local", repo="books", options={})))

    async def connected():
        return object(), None

    async def rows(*_a, **_k):
        return [dict(ROW)]

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(tv, "list_jobs", rows)
    return catalog


async def test_a_diagnosis_of_a_silent_job_does_not_say_that_nothing_is_wrong(listed):
    from beeverforge import actions
    from beeverforge.actions.base import UNAVAILABLE, Actor

    outcome = await actions.perform("diagnose", by=Actor(id="t", via="test", admin=True),
                                    project="books", issue="7")
    assert (outcome.ok, outcome.code) == (False, UNAVAILABLE), outcome.message
    assert "did not answer" in outcome.message and "not waiting" not in outcome.message


async def test_which_job_waits_for_a_merge_is_not_known_while_one_is_silent(listed):
    assert await listed._waiting_on_a_human("books") is None  # noqa: SLF001
    assert await listed._waiting_on_a_human("another") == []  # noqa: SLF001


def test_whether_a_silent_card_is_parked_is_not_known(monkeypatch):
    from beeverforge.product import parked

    monkeypatch.setattr(parked, "_jobs", lambda: [dict(ROW), {**ROW, "issue": "8",
                                                              "unread": False}])
    project = SimpleNamespace(name="books")
    assert parked.read(project, only="7") is None
    assert parked.read(project, only="8") == {}


def test_the_tech_lead_is_told_that_the_job_could_not_be_asked():
    from beeverforge.techlead import conversation as conv

    said = conv.state_snapshot([dict(ROW), {**ROW, "issue": "8", "unread": False}])
    assert [("UNREADABLE" in line and "did not answer" in line)
            for line in said.splitlines() if "#7" in line or "#8" in line] == [True, False]
