"""The job list reads the project registry once, however many jobs it lists (#975).

`list_jobs` built each row with `parse_job_id(wf.id)` and no project names, so every row ran
`ProjectRegistry().list()`: it read `registry.yaml` from disk and parsed it again. MEASURED on
`v0.3.4`, a registry of 13 projects (20,601 bytes) parses in 55 ms (`main-a855d23`: 53 ms), and the
list takes its 50 rows, so a scan spent 2.7 s of its 3.1 s parsing the same file fifty times, in the
event loop, against an engine deadline of 3.0 s. A scan over the deadline is cancelled and never
remembered (`view._scan`), so every reader after it started the same scan again: the API at 100%
CPU, `/readyz` answering 503 half of the time, and a floor that read `unknown`, with an engine that
answered every call in 10 ms.

THE REGISTRY IS READ, NOT STUBBED. Most of the job list's tests replace `view._registered_projects`
with a list, which is why none of them could see this: the cost is the parse, and a stand-in has
none. Here the registry is a real file, and the thing counted is the parse of that file
(`yaml_io.load`, the one call `ProjectRegistry._load_raw` makes), so the guard holds the property
whichever function a later change reads the names through.

What each test holds:

- the list of many jobs parses the registry once, and every row is still filed under the project
  its id names (longest registered name first, a ref that contains a hyphen kept whole);
- an unreadable registry still lists every job, parsed by its last hyphen, and says so ONCE for the
  scan, not once for each row;
- outside a scan nothing changed: a caller that gives no names still reads the registry.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest
from temporalio.client import WorkflowExecutionStatus

from beeverforge.contracts.project import Project
from beeverforge.registry import ProjectRegistry
from beeverforge.runtime.temporal import view as tv
from beeverforge.util import yaml_io

#: `acme` and `acme-web` both exist, so a job of `acme-web` filed under `acme` is the wrong answer
#: the longest-first rule is there to prevent.
PROJECTS = ["acme", "acme-web", "books", "cafe", "dock", "ember"]
JOBS = 30
NOW = datetime.now(UTC)


@pytest.fixture(autouse=True)
def _nothing_remembered_between_runs(monkeypatch):
    """A clean engine memory and a registry of the projects above, in a file of this test's own."""
    monkeypatch.setenv("BEEVERFORGE_ENGINE_DEADLINE", "10")
    registry = ProjectRegistry()
    for name in PROJECTS:
        registry.add(Project(name=name, repo_path=f"/tmp/{name}"))
    tv.reset_clients()
    _forget()
    yield
    _forget()
    tv.reset_clients()


def _forget() -> None:
    tv._state_cache.clear()
    tv._deploy_cache.clear()
    tv.forget_jobs()


class _Wf:
    """A running `JobWorkflow` as `list_workflows` yields it: no gate, so no question about it."""

    def __init__(self, wf_id: str, minutes_ago: int) -> None:
        self.id = wf_id
        self.run_id = f"run-{wf_id}"
        self.status = WorkflowExecutionStatus.RUNNING
        self.start_time = NOW - timedelta(minutes=minutes_ago)
        self.close_time = None

    async def memo(self):
        return {"title": self.id}


class _Desc:
    def __init__(self, run_id: str) -> None:
        self.status = WorkflowExecutionStatus.RUNNING
        self.run_id = run_id


class _Handle:
    def __init__(self, wf: _Wf | None) -> None:
        self._wf = wf

    async def describe(self):
        return _Desc(self._wf.run_id)

    async def query(self, *_a, **_kw):
        return None


class _Page:
    """`WorkflowExecutionAsyncIterator`'s shape: `__aiter__` and `__anext__`."""

    def __init__(self, wfs) -> None:
        self._left = iter(wfs)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self._left)
        except StopIteration:
            raise StopAsyncIteration from None


class _Engine:
    def __init__(self, wfs: list[_Wf]) -> None:
        self._wfs = wfs

    def list_workflows(self, query):
        return _Page(self._wfs)

    def get_workflow_handle(self, wf_id, run_id=None):
        return _Handle(next((w for w in self._wfs if w.id == wf_id), None))


def _jobs() -> tuple[_Engine, dict[str, tuple[str, str]]]:
    """`JOBS` running jobs spread over the projects, and which (project, ref) each id must read as.
    One ref contains a hyphen, as a Jira key does, and one project's name starts another's."""
    wfs: list[_Wf] = []
    expected: dict[str, tuple[str, str]] = {}
    for i in range(JOBS):
        project = PROJECTS[i % len(PROJECTS)]
        ref = f"CONT-{i}" if project == "books" else str(i)
        wf = _Wf(tv.job_id(project, ref), minutes_ago=i)
        wfs.append(wf)
        expected[wf.id] = (project, ref)
    return _Engine(wfs), expected


def _count_parses(monkeypatch) -> list[int]:
    """Every parse of a YAML document from here on, one entry each."""
    parsed: list[int] = []
    real = yaml_io.load

    def counting(text, **kw):
        parsed.append(1)
        return real(text, **kw)

    monkeypatch.setattr(yaml_io, "load", counting)
    return parsed


async def test_a_list_of_many_jobs_parses_the_registry_once(monkeypatch):
    """The defect: one parse per row, so `JOBS` of them. Fixed: one for the scan, and the rows are
    the same rows, each filed under the project its id names."""
    engine, expected = _jobs()
    parsed = _count_parses(monkeypatch)

    rows = await tv.list_jobs(engine, "default", limit=JOBS)

    assert len(rows) == JOBS, "the fixture lists jobs a person would see, not rows that were dropped"
    assert {r["workflow_id"]: (r["project"], r["issue"]) for r in rows} == expected
    assert len(parsed) == 1, f"{len(parsed)} parses of the registry for {JOBS} jobs"


async def test_the_registry_is_parsed_once_whatever_the_number_of_jobs(monkeypatch):
    """The cost does not grow with the list: ten jobs and thirty cost the same one parse."""
    counts = []
    for limit in (10, JOBS):
        _forget()
        engine, _ = _jobs()
        parsed = _count_parses(monkeypatch)
        await tv.list_jobs(engine, "default", limit=limit)
        counts.append(len(parsed))
    assert counts == [1, 1]


async def test_an_unreadable_registry_lists_every_job_and_says_so_once(monkeypatch, caplog):
    """`parse_job_id` DEGRADES, NEVER REFUSES: with the registry unreadable the jobs are still
    listed, parsed by their last hyphen. It said so for each row; it now says so for the scan, so
    a floor of fifty jobs is one line in the log and not fifty."""
    engine, _ = _jobs()

    def unreadable():
        raise ValueError("a registry this tree cannot read")

    monkeypatch.setattr(tv, "_registered_projects", unreadable)

    with caplog.at_level(logging.WARNING):
        rows = await tv.list_jobs(engine, "default", limit=JOBS)

    assert len(rows) == JOBS
    said = [r for r in caplog.records if "could not read the project registry" in r.getMessage()]
    assert len(said) == 1, f"{len(said)} warnings for one scan"
    assert "a registry this tree cannot read" in said[0].getMessage()
    # BY THE LAST HYPHEN, as before: the hyphenated ref is the one that reads wrongly, and the log
    # line says why.
    by_id = {r["workflow_id"]: r["project"] for r in rows}
    assert by_id[tv.job_id("books", "CONT-2")] == "books-CONT"


def test_a_caller_that_gives_no_names_still_reads_the_registry():
    """Outside a scan nothing changed: the one-at-a-time callers (the CLI, the rounds that look
    up a single job) give no names and get the registered ones, the longest first."""
    assert tv.parse_job_id(tv.job_id("acme-web", "12")) == ("acme-web", "12")
    assert tv.parse_job_id(tv.job_id("acme", "7")) == ("acme", "7")
    assert tv.parse_job_id(tv.job_id("books", "CONT-412")) == ("books", "CONT-412")
