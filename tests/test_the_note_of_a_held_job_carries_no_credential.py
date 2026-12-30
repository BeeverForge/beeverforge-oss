"""THE NOTE OF A HELD JOB CARRIES NO CREDENTIAL, WHEREVER IT IS READ.

A job that fails past its retries is held with a note that quotes the front of the error, and a tool
that failed quotes its own command line. The workflow writes that note and cannot take a credential
out: that reads the process's secrets, which a replay must not. So whoever reads it first does. Only
a job's detail did. What is pinned, each with a password in an address and with a secret this process
holds, both inside the 150 characters the note quotes:

  1. the list of jobs, the inbox, the decisions and the event stream, through their real routes, for
     a job that is held and for one that ended;
  2. what the worker says of the stop: the card's comment, its record and its journal, the message to
     the channel, the hourly round;
  3. a quote cut inside a credential shows no half of it;
  4. a note told once is not cleaned again, and nothing is cleaned on the event loop;
  5. the detail says whether it holds the whole reason, and says so of every job.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from beeverforge.adapters.sandbox import container
from beeverforge.contracts import HandOff, JobState, RunResult
from beeverforge.contracts.run import FAILURE_MAX
from beeverforge.runtime import told_note
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import (
    CoordinatorItem,
    CoordinatorSayInput,
    HoldSyncInput,
    JobParams,
    StopEndsInput,
    WhoActsInput,
)
from beeverforge.runtime.temporal.workflow import (
    _the_park_of_a_failed_run_job,
    _the_park_of_a_job_that_keeps_losing_its_worker,
)
from tests.test_causes import _activity_error

PASSWORD = "Sw0rdfish-for-the-forge"
HELD_HERE = "correct-horse-battery-staple"
WITHHELD = "[credential withheld]"

#: The two credentials a note is tried with: one known by its shape, one only by its value.
SAID = {
    "an address": (f"git push https://deploy:{PASSWORD}@forge.example/acme/shop.git failed (128)",
                   PASSWORD),
    "a secret of the process": (f"login to the registry as acme with {HELD_HERE} was refused",
                                HELD_HERE),
}
EACH_CREDENTIAL = pytest.mark.parametrize("which", list(SAID))


@pytest.fixture(autouse=True)
def _a_deployment_with_a_secret(monkeypatch, tmp_path):
    monkeypatch.setenv("ACME_REGISTRY_PASSWORD", HELD_HERE)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))


def _failed(text: str, *, coded: bool = True) -> RunResult:
    """The park the workflow itself writes of a `run_job` that failed with `text`."""
    return _the_park_of_a_failed_run_job(
        _activity_error(ApplicationError(text, type="RuntimeError")),
        JobParams(project="acme", issue="12", stops_have_codes=coded))


def _park(result: RunResult, **more) -> dict:
    """What `JobWorkflow.awaiting_action` answers of `result`."""
    return {"kind": "impediment", "state": result.state.value, "note": result.note,
            "failure": result.failure, "parked_at": "2026-12-29T10:00:00+00:00", **more}


# ── 1. what a front end reads ──────────────────────────────────────────────────────────────────

class _Job:
    """One job as the engine holds it: held on `park`, or closed with the result `ended`."""

    def __init__(self, issue: str, *, park=None, ended=None, status=None) -> None:
        said = tv.WorkflowExecutionStatus
        self.id, self.run_id = f"beeverforge-acme-{issue}", f"run-{issue}"
        self.status = status or (said.COMPLETED if ended is not None else said.RUNNING)
        self.start_time = self.close_time = None
        self._park, self._ended = park, ended

    async def memo(self) -> dict:
        return {}

    async def describe(self):
        return self

    async def query(self, which, *_a, **_k):
        return self._park if getattr(which, "__name__", str(which)) == "awaiting_action" else None

    async def result(self):
        return self._ended


class _Engine:
    def __init__(self, *jobs: _Job) -> None:
        self._jobs = {j.id: j for j in jobs}

    def list_workflows(self, *_a, **_k):
        async def listed():
            for job in self._jobs.values():
                yield job
        return listed()

    def get_workflow_handle(self, wf_id, **_k):
        return self._jobs[wf_id]


@pytest.fixture
def routes(monkeypatch):
    """`ask(path, *jobs)`: what the real route answers over an engine that holds `jobs`."""
    from fastapi.testclient import TestClient

    from beeverforge.api import app as api

    def over(*jobs: _Job) -> None:
        engine = _Engine(*jobs)

        async def connect():
            return engine

        monkeypatch.setattr(tv, "connect", connect)
        monkeypatch.setattr(api, "_temporal", lambda: (tv, "", "default"))
        # `/attention` asks the engine only where a job may exist that this disk has no journal of
        monkeypatch.setattr(api, "_boxes_are_remote", lambda: True)

    def ask(path: str, *jobs: _Job) -> str:
        over(*jobs)
        answered = TestClient(api.app).get(path)
        assert answered.status_code == 200, answered.text
        return answered.text

    ask.over = over
    return ask


def _both(text: str, **more) -> tuple[_Job, _Job]:
    """The same failure held on one card, and on another a job that ended with it."""
    parked = _failed(text)
    return (_Job("12", park=_park(parked, **more)),
            _Job("13", ended=parked.model_copy(update={"state": JobState.SKIPPED}
                                               ).model_dump(mode="json")))


DECISION = {"stage": "plan", "question": "which way?", "options": [{"key": "a", "label": "this"}]}


@EACH_CREDENTIAL
@pytest.mark.parametrize("path", ["/api/v1/temporal/jobs", "/api/v1/inbox", "/api/v1/attention",
                                  "/api/v1/jobs/acme/12/detail", "/api/v1/jobs/acme/13/detail"])
def test_no_read_of_a_job_shows_the_credential_its_note_quotes(routes, path, which):
    text, secret = SAID[which]
    held, ended = _both(text)
    assert secret in held._park["note"], "the note under test quotes no credential"

    said = routes(path, held, ended)
    assert secret not in said, said
    if not path.endswith("13/detail"):      # held: the list names an ended job and quotes nothing
        assert "job errored after retries: " in said, said
    assert WITHHELD in said, said


@EACH_CREDENTIAL
@pytest.mark.parametrize("path", ["/api/v1/decisions", "/api/v1/inbox", "/api/v1/temporal/jobs",
                                  "/api/v1/jobs/acme/12/detail"])
def test_a_decision_shows_no_credential_either(routes, path, which):
    """The question of a merge that stopped says what the factory tried, in the error's words, and
    the stop beside it repeats the question."""
    text, secret = SAID[which]
    asks = {**DECISION, "context": f"What the factory tried: {text}"}
    stop = {"code": "decision-needed", "data": {"question": f"which way? {text}"}}
    said = routes(path, *_both(text, decision=asks, stop=stop))
    assert secret not in said, said
    assert "which way?" in said and "What the factory tried: " in said and WITHHELD in said, said


@EACH_CREDENTIAL
def test_what_a_coordinator_was_told_before_is_shown_without_it(routes, which):
    text, secret = SAID[which]

    class _Coordinator(_Job):
        async def query(self, asked, *_a, **_k):
            assert asked == "recent"
            return [{"id": 1, "kind": "needs_action", "text": f"#12 needs you: {text}"}]

    job = _Coordinator("12")
    job.id = "beeverforge-coordinator-acme"
    said = routes("/api/v1/coordinator/messages", job)
    assert "#12 needs you: " in said and secret not in said and WITHHELD in said, said


@EACH_CREDENTIAL
@pytest.mark.parametrize("stream", ["/api/temporal/stream", "/api/v1/events"])
async def test_the_event_streams_show_no_credential(routes, monkeypatch, stream, which):
    from beeverforge.api import app as api
    from beeverforge.api import event_feed, event_follow
    from tests.the_stream_driver import Stream

    async def nothing(*_a, **_k):
        return []

    async def not_read(_client):
        return {"known": False}

    event_feed.feed().reset()
    for source in ("read_floor", "read_lines", "conversations_of"):
        monkeypatch.setattr(event_follow, source, nothing)
    monkeypatch.setattr(api._floor_reading, "intake_cached", not_read)
    text, secret = SAID[which]
    routes.over(*_both(text))

    async with Stream(api.app, stream) as following:
        for _ in range(20):
            chunk = str(await following.chunk())
            if "job errored after retries" in chunk:
                break
    event_feed.feed().reset()
    assert "job errored after retries: " in chunk, "no frame carried the note"
    assert secret not in chunk and WITHHELD in chunk, chunk


@pytest.mark.parametrize("status", ["CANCELED", "TERMINATED", "TIMED_OUT"])
def test_a_job_the_engine_ended_says_that_it_failed_on_nothing(routes, status):
    job = _Job("12", status=getattr(tv.WorkflowExecutionStatus, status))
    said = routes("/api/v1/jobs/acme/12/detail", job)
    assert '"failure":null,"failure_cut":false' in said, said


# ── 2. what the worker says of the stop ────────────────────────────────────────────────────────

@pytest.fixture
def deployment(monkeypatch, tmp_path):
    """A project with its real local board, record and journal, one card that is held, and what its
    channel and its coordinator heard. `written()` is all of it."""
    from beeverforge import factory
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    ProjectRegistry().add(Project(name="acme", repo_path=str(tmp_path), language="en",
                                  tracker=ProviderRef(kind="local", repo="acme", options={})))
    project = ProjectRegistry().get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    tracker = build_tracker(project)
    card = tracker.create_ticket(title="Export", body="## Objective\n\nExport it\n").lstrip("#")
    tracker.set_state(card, JobState.IMPLEMENTING)
    heard: list[str] = []

    class _Coordinator:
        async def start_workflow(self, *_a, start_signal_args=(), **_k):
            heard.extend(str(a) for a in start_signal_args)

    async def no_former(*_a, **_k):
        return None

    monkeypatch.setattr(acts, "engine_client", lambda: _Coordinator())
    monkeypatch.setattr(acts, "_former_coordinator", no_former)
    monkeypatch.setattr(factory, "notifier_for_project", lambda _p: SimpleNamespace(
        notify=lambda *, message, **_k: heard.append(message)))
    monkeypatch.setattr("beeverforge.techlead.diagnosis.diagnose",
                        lambda *_a, **_k: HandOff(headline="it stopped", what_happened="a push"))

    def written() -> str:
        try:
            kept = [p.read_bytes().decode("utf-8", "replace") for p in tmp_path.rglob("*")
                    if p.is_file()]
        except FileNotFoundError:
            # SQLite folded a side file into its database, which may have been read before it did
            return written()
        return "\n".join([*heard, *(c.body for c in tracker.comments(card) or []), *kept])

    return SimpleNamespace(card=card, written=written, heard=heard)


def _held(card, note, **more) -> HoldSyncInput:
    return HoldSyncInput(project="acme", issue=card, note=note, **more)


#: Each activity that puts the words of a stop where somebody reads them, with what the workflow
#: hands it.
SAID_BY = {
    acts.mark_needs_action: _held,
    acts.settle_ticket: lambda card, note: _held(card, note, state="skipped"),
    acts.record_outcome: _held,
    acts.end_for_refinement: lambda card, note: _held(
        card, note, state="needs_refinement", cause="card-content"),
    acts.diagnose_impediment: _held,
    acts.tell_a_stop_ends: lambda card, note: StopEndsInput(
        project="acme", issue=card, run="r", ended=True, note=note),
    acts.say_who_acts: lambda card, note: WhoActsInput(
        project="acme", issue=card, said="lead.has-it", why=note),
    acts.notify_coordinator_say: lambda _card, note: CoordinatorSayInput(
        project="acme", text=f"#12 needs you: {note}", kind="needs_action"),
    acts.notify_coordinator: lambda card, note: CoordinatorItem(
        project="acme", issue=card, job_id="j", note=note, question=f"which way? {note}",
        context=note),
}


@EACH_CREDENTIAL
@pytest.mark.parametrize("says", list(SAID_BY), ids=lambda a: a.__name__)
async def test_nothing_the_worker_says_of_the_stop_holds_the_credential(
        deployment, caplog, says, which):
    """On the card, in its record and its journal, in the channel, to the coordinator, in the
    worker's log: read back from where each was written."""
    text, secret = SAID[which]
    # the stop whose note a card quotes as it is: `why_it_stopped` says the other in other words
    note = _the_park_of_a_job_that_keeps_losing_its_worker(
        _activity_error(ApplicationError(text, type="RuntimeError")),
        JobParams(project="acme", issue="12", stops_have_codes=True)).note
    assert secret in note, "the note under test quotes no credential"
    caplog.set_level("INFO")

    await ActivityEnvironment().run(says, SAID_BY[says](deployment.card, note))

    said = deployment.written()
    assert secret not in said, said[max(0, said.find(secret) - 300):][:600]
    assert secret not in caplog.text
    assert WITHHELD in said, "the note was not said at all"


@EACH_CREDENTIAL
async def test_a_job_the_engine_ended_at_its_ceiling_is_told_without_it(
        deployment, monkeypatch, which):
    """The hourly round asks the closed job what it stopped on, and says it for it."""
    text, secret = SAID[which]
    note = f"validations failed: {text}"

    class _Closed(_Job):
        async def query(self, which, *_a, **_k):
            assert which == "what_it_did"
            return {"note": note}

    job = _Closed(deployment.card, status=tv.WorkflowExecutionStatus.TIMED_OUT)
    job.start_time = datetime.now(UTC) - timedelta(days=21)
    monkeypatch.setattr(tv, "chain_of", lambda _described: "run-1")
    from beeverforge.registry import ProjectRegistry

    await ActivityEnvironment().run(
        acts._say_the_engine_ends, ProjectRegistry().get("acme"), _Engine(job), deployment.card,
        job, ended=True)
    said = deployment.written()
    assert deployment.heard and WITHHELD in said and secret not in said, said[:600]


def test_every_activity_told_of_a_stop_is_tried_here():
    """An activity that takes the note of a stop is one more place it can be read."""
    import inspect
    import typing

    takes = {f for _n, f in inspect.getmembers(acts, inspect.iscoroutinefunction)
             if hasattr(f, "__temporal_activity_definition")
             and typing.get_type_hints(f).get(next(iter(inspect.signature(f).parameters), ""))
             in (HoldSyncInput, StopEndsInput, WhoActsInput, CoordinatorSayInput, CoordinatorItem)}
    # the first says what became of the documents and not why the job stopped; the other is handed
    # what `notify_coordinator` told the coordinator
    assert takes - {acts.keep_what_a_skip_leaves, acts.coordinator_advise} == set(SAID_BY)


# ── 3. a credential the quote was cut in ───────────────────────────────────────────────────────

#: a credential, and the text that says it
CUT = {
    "a password in an address": ("Zx9LongPasswordOfTheForge77", "push https://deploy:{} @forge/a"),
    "a user that is a token": ("Zx9LongTokenOfTheForge77", "push https://{}@forge.example/a.git"),
    "a secret of the process": (HELD_HERE, "sign in with {} was refused"),
    "a token by its prefix": ("ghp_" + "Zx9Q" * 10, "sign in with {} was refused"),
    "a value under a name": ("Zx9LongValueOfAName77", "DB_PASSWORD={} was refused"),
    "a quoted value": ("Zx9 long value with words 77", 'DB_PASSWORD="{}" was refused'),
    "a header": ("Zx9LongValueOfAHeader77", "Authorization: Bearer {} was refused"),
}


def _half_of(secret: str, said: str) -> list[str]:
    return [secret[:n] for n in range(told_note._A_FRONT, len(secret) + 1) if secret[:n] in said]


@pytest.mark.parametrize("beside", [True, False], ids=["the failure beside it", "the note alone"])
@pytest.mark.parametrize("what", list(CUT))
def test_a_quote_cut_inside_a_credential_shows_no_half_of_it(what, beside):
    """EVERY cut, from before the credential to past it, in a job begun before a cut ended at a
    word: that note is cut at the character. The card's comment is handed the note alone."""
    secret, says = CUT[what]
    says = says.format(secret).replace(" @", "@")
    cut_in = 0
    for pad in range(20, 150):
        parked = _failed("x" * pad + " " + says, coded=False)
        cut_in += any(parked.note.endswith(secret[:n] + "…") for n in range(4, len(secret)))
        said, whole = told_note.the_reason_told(parked.note, parked.failure if beside else "")
        assert not _half_of(secret, said + whole), (pad, said)
    assert cut_in > 10, "no note was cut inside the credential"


@pytest.mark.parametrize("note", [
    "job errored after retries: RuntimeError: Unable to find image…",
    "job errored after retries: RuntimeError: /var/lib/project/a-long-name-of-a-fil…",
    "waiting for its turn … the changes merge one at a time",
    "see https://forge.example/acme/shop/pull/1…",
])
def test_a_cut_that_no_credential_can_be_behind_is_left_as_it_is(note):
    assert told_note.the_reason_told(note)[0] == note


def test_a_host_is_shown_where_the_failure_says_that_it_is_one():
    """The note alone cannot tell a host from a user. The failure beside it can."""
    parked = _failed("x" * 60 + " cannot reach https://registry.example " + "after three tries " * 9)
    note = parked.note[:parked.note.index(".example") + len(".example")] + "…"
    assert told_note.the_reason_told(note, parked.failure)[0] == note
    assert told_note.the_reason_told(note)[0].endswith(f"https://{WITHHELD}…")


def test_a_cut_that_a_sentence_marks_is_one_too():
    """The journal's and the metrics' cut of a long note (`cut.line_of`)."""
    from beeverforge.util.cut import line_of

    secret, says = CUT["a token by its prefix"]
    said = "x" * 370 + " " + says.format(secret)
    note = told_note.the_reason_told(line_of(said, 400, "this note"))[0]
    assert not _half_of(secret, note) and note.endswith("the first 400 shown.]"), note


def test_the_quote_is_made_again_at_its_length_and_what_follows_it_stays():
    text = f"push https://deploy:{PASSWORD}@forge.example/acme.git " + "and more words " * 20
    parked = _the_park_of_a_job_that_keeps_losing_its_worker(
        _activity_error(ApplicationError(text, type="RuntimeError")),
        JobParams(project="acme", issue="12", stops_have_codes=True))
    said, whole = told_note.the_reason_told(parked.note, parked.failure)
    assert f"https://{WITHHELD}@forge.example/acme.git and more words" in said, said
    assert said.endswith("…. Resume it when the worker stays up"), said
    assert len(said) <= len(parked.note) and PASSWORD not in whole


def test_a_failure_whose_start_was_dropped_still_says_so_once_it_is_clean():
    whole = told_note.the_reason_told("", f"…deploy:{PASSWORD}@forge.example/acme.git was refused")[1]
    assert whole.startswith("…") and PASSWORD not in whole


def test_the_box_quotes_the_forges_refusal_after_the_credentials_are_out(monkeypatch):
    """The other note that quotes an error writes it on the card from the box itself, and quoted 300
    characters of it before it took the credentials out."""
    from beeverforge.orchestrator import machine

    [owner] = [c for c in vars(machine).values() if "_could_not_open" in getattr(c, "__dict__", {})]
    box = SimpleNamespace(_hold=lambda _ticket, _owner, note, _state, **_k: note,
                          _as_finished=lambda *_a, **_k: None)
    secret = "Zx9LongPasswordOfTheForge77" * 3
    for pad in range(150, 300, 7):
        refused = RuntimeError("x" * pad + f" https://deploy:{secret}@forge.example/acme.git")
        note = owner._could_not_open(box, None, None, None, "b", RunResult(
            ticket_id="12", state=JobState.PR_OPEN), "", refused)
        assert not _half_of(secret, note), (pad, note)


# ── 4. once for each text, and never on the event loop ─────────────────────────────────────────

@pytest.fixture
def scrubs(monkeypatch):
    """Each text the platform's scrub is asked to clean, and whether an event loop waited for it."""
    from beeverforge.product import model

    asked: list[tuple[str, bool]] = []
    real = model.scrub_credentials

    def spying(text, **kw):
        try:
            asyncio.get_running_loop()
            on_a_loop = True
        except RuntimeError:
            on_a_loop = False
        asked.append((text, on_a_loop))
        return real(text, **kw)

    monkeypatch.setattr(model, "scrub_credentials", spying)
    return asked


async def test_a_second_read_of_the_list_cleans_nothing(scrubs):
    engine = _Engine(*_both(SAID["an address"][0]))
    first = await tv.list_jobs(engine, "default")
    assert scrubs and not any(on_a_loop for _text, on_a_loop in scrubs), scrubs
    scrubs.clear()

    tv.forget_jobs()        # the engine is asked again, as it is every two seconds
    assert await tv.list_jobs(engine, "default") == first
    assert scrubs == [], "a note told before was cleaned again"


async def test_a_job_that_says_nothing_costs_no_thread(monkeypatch):
    monkeypatch.setattr(asyncio, "to_thread", None)
    assert await told_note.told(None, None) == ("", "")
    assert await told_note.park_told({"kind": "merge", "note": ""}) == {"kind": "merge", "note": ""}


async def test_a_note_that_changed_is_cleaned(scrubs):
    for text, secret in SAID.values():
        tv.forget_jobs()
        [row, _ended] = await tv.list_jobs(_Engine(*_both(text)), "default")
        assert secret not in str(row) and WITHHELD in row["action"]["note"]


def test_what_is_kept_is_bounded():
    for n in range(2100):
        told_note.the_reason_told(f"the note {n}")
    assert len(told_note._told) == 2000


def test_a_note_that_could_not_be_scrubbed_is_withheld_whole_and_asked_again(monkeypatch):
    from beeverforge.product import model

    def unreadable():
        raise OSError("the store is away")

    note = f"push https://deploy:{PASSWORD}@forge.example/a.git"
    with monkeypatch.context() as away:
        away.setattr(model, "_secrets_of_this_process", unreadable)
        assert told_note.the_reason_told(note) == ("[withheld]", "")
    assert told_note.the_reason_told(note)[0] == f"push https://{WITHHELD}@forge.example/a.git"


# ── 5. whether the detail holds the whole reason ───────────────────────────────────────────────

def _a_clone_that_failed(_monkeypatch, said: str) -> Exception:
    return container._unread(said, (), "clone failed")


def _a_pull_that_failed(monkeypatch, said: str) -> Exception:
    monkeypatch.setattr(container, "_host", lambda *_a, **_k: (1, said))
    with pytest.raises(RuntimeError) as stopped:
        container.ContainerSandbox(image="registry.example/sandbox:9")._pull_if_absent()
    return stopped.value


@pytest.mark.parametrize("failed", [_a_clone_that_failed, _a_pull_that_failed])
def test_the_start_of_a_tools_words_that_was_dropped_is_a_cut(monkeypatch, failed):
    long = _failed(str(failed(monkeypatch, "a line it said\n" * 900 + "fatal: the reason")))
    assert container.SAID_MAX - 200 < len(long.failure) < FAILURE_MAX
    assert "fatal: the reason" in long.failure
    assert tv._the_reason(told_note.the_reason_told("", long.failure)[1])["failure_cut"] is True


def test_a_mark_the_tool_wrote_itself_is_not_a_cut():
    own = _failed("reading …/a/path: Compiling… failed")
    assert tv._the_reason(told_note.the_reason_told("", own.failure)[1])["failure_cut"] is False
