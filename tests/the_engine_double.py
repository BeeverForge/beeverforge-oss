"""A double of the engine's client, as far as the reads of `runtime/temporal/view.py` use it: the
job list, what a job and a coordinator answer, and the schedules.

The rows are NOT faked: a test connects `view` to this and `list_jobs`, `intake` and the rest make
them. `test_the_engine_double_answers_as_the_engine.py` holds it to a real engine, so what it does
not answer it refuses, and a new way of asking has to be added here and proven there.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from temporalio.client import WorkflowExecutionStatus, WorkflowQueryFailedError
from temporalio.service import RPCError, RPCStatusCode

#: What a job answers to each query when nothing was seeded: it stands at nothing and holds a place.
JOB_QUERIES = {"awaiting_action": None, "awaiting_merge": None, "awaiting_approval": False,
               "verdict": None, "gate_refused": "", "place": {"place": "held", "since": ""}}
COORDINATOR_QUERIES = {"recent": []}

_TYPE = re.compile(r"""WorkflowType = (["'])(\w+)\1""")
_RUNNING = re.compile(r"""\(?ExecutionStatus = (["'])Running\1\)?""")
_STARTS = re.compile(r'''WorkflowId STARTS_WITH "([^"\\]+)"''')


def _not_found(what: str) -> RPCError:
    return RPCError(f"not found: {what}", RPCStatusCode.NOT_FOUND, b"")


class _Run:
    def __init__(self, wf_id, kind, *, answers, title, result, started):
        self.id, self.kind, self.title, self._result = wf_id, kind, title, result
        self.run_id = str(uuid.uuid4())  # `view` caches closed runs for the life of the process
        self.answers = answers
        self.status = (WorkflowExecutionStatus.RUNNING if result is None
                       else WorkflowExecutionStatus.COMPLETED)
        self.start_time = started
        self.close_time = None if result is None else started + timedelta(seconds=1)

    async def memo(self):
        return {"title": self.title} if self.title else {}


class _Handle:
    def __init__(self, run: _Run | None, wf_id: str):
        self._run, self._id = run, wf_id

    def _found(self) -> _Run:
        if self._run is None:
            raise _not_found(self._id)
        return self._run

    async def describe(self):
        run = self._found()
        return SimpleNamespace(status=run.status)

    async def query(self, asked):
        run = self._found()
        name = asked if isinstance(asked, str) else asked.__name__
        if name not in run.answers:
            raise WorkflowQueryFailedError(f"query not registered: {name}")
        return run.answers[name]

    async def result(self):
        run = self._found()
        assert run._result is not None, f"{self._id} is running: its result would never answer"
        return run._result


class Engine:
    def __init__(self) -> None:
        self.runs: list[_Run] = []
        self.schedules: dict[str, SimpleNamespace] = {}

    # ── what a test says the engine holds ───────────────────────────────────────────────────────
    def job(self, wf_id: str, *, title: str = "", result: dict | None = None, **answers) -> _Run:
        """A job, running unless `result` closes it; `answers` replaces what it says to a query."""
        assert not set(answers) - set(JOB_QUERIES), f"no job query {sorted(answers)}"
        return self._start(wf_id, "JobWorkflow", {**JOB_QUERIES, **answers}, title, result)

    def coordinator(self, wf_id: str, messages: list[dict]) -> _Run:
        return self._start(wf_id, "CoordinatorWorkflow",
                           {**COORDINATOR_QUERIES, "recent": messages}, "", None)

    def _start(self, wf_id, kind, answers, title, result) -> _Run:
        started = datetime.now(UTC) + timedelta(microseconds=len(self.runs))
        run = _Run(wf_id, kind, answers=answers, title=title, result=result, started=started)
        self.runs.append(run)
        return run

    def schedule(self, schedule_id: str, *, every: timedelta = timedelta(minutes=3),
                 paused: bool = False, note: str = "", fired_ago: timedelta | None = None) -> None:
        now = datetime.now(UTC)
        fired = [] if fired_ago is None else [SimpleNamespace(scheduled_at=now - fired_ago,
                                                              started_at=now - fired_ago)]
        self.schedules[schedule_id] = SimpleNamespace(
            schedule=SimpleNamespace(
                state=SimpleNamespace(paused=paused, note=note),
                spec=SimpleNamespace(intervals=[SimpleNamespace(every=every)])),
            info=SimpleNamespace(
                recent_actions=fired, num_actions=len(fired), running_actions=[],
                next_action_times=[now + every - (fired_ago or timedelta())], created_at=now))

    # ── the client ──────────────────────────────────────────────────────────────────────────────
    def list_workflows(self, query: str):
        kind, running, starts = None, False, ("",)
        for clause in query.split(" AND "):
            if found := _TYPE.fullmatch(clause):
                kind = found[2]
            elif _RUNNING.fullmatch(clause):
                running = True
            elif all(ids := [_STARTS.fullmatch(one)
                             for one in clause.removeprefix("(").removesuffix(")").split(" OR ")]):
                starts = tuple(one[1] for one in ids)
            else:
                raise NotImplementedError(f"this double does not filter by {clause!r}")
        listed = [run for run in reversed(self.runs) if run.kind == kind and run.id.startswith(starts)
                  and (not running or run.status == WorkflowExecutionStatus.RUNNING)]

        async def _iterate():
            for run in listed:
                yield run

        return _iterate()

    def get_workflow_handle(self, wf_id: str, *, run_id: str | None = None) -> _Handle:
        found = [run for run in self.runs
                 if run.id == wf_id and (run_id is None or run.run_id == run_id)]
        return _Handle(found[-1] if found else None, wf_id)

    def get_schedule_handle(self, schedule_id: str):
        async def describe():
            if schedule_id not in self.schedules:
                raise _not_found(schedule_id)
            return self.schedules[schedule_id]

        return SimpleNamespace(describe=describe)
