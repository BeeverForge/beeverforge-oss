# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations


class _FakeWorkflow:
    def __init__(self, wf_id: str) -> None:
        self.id = wf_id


class _FakeTemporalClient:
    """Just enough of the Temporal client surface for `_scan`: an async iterator of running
    workflows, and `start_workflow` recording what it was asked to launch."""

    def __init__(self, *, running: list[str] = (), fail_started: set[str] = frozenset()) -> None:
        self._running = list(running)
        self._fail_started = fail_started
        self.launched: list[tuple[str, object]] = []

    async def list_workflows(self, _query: str):
        for wf_id in self._running:
            yield _FakeWorkflow(wf_id)

    async def start_workflow(self, workflow_type, params, *, id, task_queue, **_kw):  # noqa: A002
        if params.issue in self._fail_started:
            # `_scan` matches on the EXCEPTION'S CLASS NAME (`"AlreadyStarted" in
            # type(exc).__name__`), because the real one is `temporalio.exceptions.
            # WorkflowAlreadyStartedError` and this test does not want a `temporalio` import.
            raise _WorkflowAlreadyStartedError("already started")
        self.launched.append((id, params))


class _WorkflowAlreadyStartedError(Exception):
    pass


class _AsyncReturns:
    """`await x` → the wrapped value, for stubbing a zero-arg async function without defining one
    per call site."""

    def __init__(self, value) -> None:
        self._value = value

    def __await__(self):
        async def _inner():
            return self._value
        return _inner().__await__()


def _scan_project(**tracker_opts):
    from beeverforge.contracts.project import Project, ProviderRef

    opts = {"board_owner": "o", "board_number": "1", **tracker_opts}
    # NO HOLD FOR AN OVERLAP OF AREAS (#1163): these cards declare no areas, so with a lane above
    # one each would wait behind the others; the scans here are about the floor, the lane and the
    # order (`test_a_card_waits_while_a_running_card_touches_the_same_areas.py` has the hold)
    return Project(name="demo", repo_path="/tmp/demo", hold_overlap=False,
                   tracker=ProviderRef(kind="github", repo="o/demo", options=opts))


class _CardsThatWaitOn:
    """A tracker double for the manual scan's readiness read: every card is open and waits on the
    cards `waits` names (`{ref: [prerequisites]}`); a card not named waits on nothing."""

    def __init__(self, waits: dict[str, list[str]] | None = None) -> None:
        self._waits = waits or {}

    def get_ticket(self, ref):
        from beeverforge.contracts.ticket import Ticket

        return Ticket(id=ref, title=f"Card {ref}", objective="x", repo="o/demo", state="open",
                      depends_on=list(self._waits.get(str(ref), [])))


def _start_project(**box_kw):
    from beeverforge.contracts.project import Project, ProviderRef

    return Project(name="demo", repo_path="/tmp/demo-repo",
                   tracker=ProviderRef(kind="github", repo="o/demo"),
                   **({"box": box_kw} if box_kw else {}))


def _parked_floor(monkeypatch, jobs):
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: _start_project())
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", lambda: _AsyncReturns(object()))

    async def _jobs(_client, _ns, **_kw):
        return jobs

    monkeypatch.setattr("beeverforge.runtime.temporal.view.list_jobs", _jobs)


class _FakeBoard:
    def __init__(self, todo: list[str]) -> None:
        self._todo = todo
        #: what `_scan` actually asked for — asserted directly rather than baked into a hardcoded
        #: string here, which would hide a regression on a vendor whose column is not "TO-DO"
        #: (`catalog.py`'s own `_scan` once had exactly that literal).
        self.status_checked: str | None = None

    def pickup_column(self) -> str:
        return "TO-DO"

    def items_in_status(self, status: str) -> list[str]:
        self.status_checked = status
        return list(self._todo)
