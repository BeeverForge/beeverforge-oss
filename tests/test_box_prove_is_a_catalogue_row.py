"""`box_prove` is a catalogue row, and `beeverforge box prove` is a mapping over it (#237, ADR-0039).

A project's proof was a CLI verb only: a screen of one's own could not ask for one, and nothing but
a shell on the worker could say what the box proved. The row proves one project's box. The shell's
own `box prove` proves it in its process and answers the proof document: what passed, what failed,
and each finding by its name. Every other caller — the panel's route, `beeverforge act` — starts
the proof on the worker and answers at once with the handle of the proof that runs, or of the one
already running; the doctor's `box_proof` reads what it recorded afterwards, as it does today.

What is real: the registry, the row, `perform`'s authorization and audit, both transports, the
proof's record and the readiness check that reads it. "The shell" is `box prove`'s own context
(`box_prove.proving_here`), never a transport's name. Stood in: the box itself (`box_probes`,
`prove`), the image's resolution and the durable engine. Nothing here waits on real time: the
worker's half is driven synchronously through the activity's own body.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import inspect
import json
import logging
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from beeverforge import actions
from beeverforge import box_prove as bp
from beeverforge.actions import catalog
from beeverforge.box_prove import Finding, Proof
from beeverforge.factory import resolve_box_image as _real_resolve_box_image


@pytest.fixture
def demo(tmp_path, monkeypatch):
    """A registered project `demo`, a box that proves it in no time, and the proofs directory
    under the test's own one. `world.ok` decides the verdict; `world.boxes` is every box opened."""
    from beeverforge import factory

    reg = tmp_path / "registry.yaml"
    reg.write_text(json.dumps({"projects": {"demo": {
        "name": "demo", "repo": "acme/demo",
        "repo_path": "https://github.com/acme/demo.git"}}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(reg))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path / "proofs")
    monkeypatch.setattr(factory, "resolve_box_image", lambda *_a, **_k: "img:1")
    world = SimpleNamespace(ok=True, boxes=[])

    @contextlib.contextmanager
    def box(project, image, **kw):
        world.boxes.append({"project": project.name, "image": image, **kw})
        yield SimpleNamespace()

    def prove(key, image, _probes, *, on_stage=None):
        if on_stage is not None:
            on_stage("start", "running your gates")
            on_stage("line", "4 passed")
        return Proof(project=key, image=image, ok=world.ok, findings=[
            Finding("image", True, "img:1 resolved"),
            Finding("validate", world.ok, "4 gate(s) green" if world.ok else "test: exited 1",
                    "" if world.ok else "fix the failing test")])

    monkeypatch.setattr(bp, "box_probes", box)
    monkeypatch.setattr(bp, "prove", prove)
    return world


class _Engine:
    """The durable engine as the row meets it: a workflow started under an id, refused with the
    engine's own error while one under that id is open. No `execute_workflow`: a row that waited
    for the proof would fail here."""

    def __init__(self) -> None:
        self.started: list[dict] = []
        self.open: set[str] = set()

    async def start_workflow(self, name, arg, *, id, task_queue, **options):
        from temporalio.exceptions import WorkflowAlreadyStartedError

        if id in self.open:
            raise WorkflowAlreadyStartedError(id, name)
        self.open.add(id)
        self.started.append({"name": name, "arg": arg, "id": id, "task_queue": task_queue,
                             **options})
        return SimpleNamespace(id=id)


@pytest.fixture
def engine(monkeypatch):
    made = _Engine()

    async def _connected():
        return made, None

    monkeypatch.setattr(catalog, "_connected", _connected)
    return made


def _shell() -> actions.Actor:
    return actions.Actor(id="ops", display="ops", via="cli", admin=True)


@contextlib.contextmanager
def _in_the_shell(name: str = "demo"):
    """What `beeverforge box prove` sets around the row: its project, proven in its process."""
    from beeverforge.registry import ProjectRegistry

    with bp.proving_here(ProjectRegistry().get(name), record=bp.save):
        yield


def _panel() -> actions.Actor:
    return actions.Actor(id="ana", display="Ana", via="panel", admin=True)


# ── the row ─────────────────────────────────────────────────────────────────────────────────────

def test_box_prove_is_a_row_of_the_floor_for_one_project():
    found = actions.CATALOG["box_prove"]

    assert found.scope == actions.FLOOR and found.needs_admin
    assert found.required == ("project",)
    assert set(found.optional) == {"repo", "ref", "image", "sandbox"}
    assert not found.pending


async def test_on_the_host_it_answers_the_proof_document(demo):
    with _in_the_shell():
        out = await actions.perform("box_prove", by=_shell(), project="demo")

    assert out.ok, out.message
    proof = out.data["proof"]
    assert proof["ok"] is True and proof["project"] == "demo" and proof["image"] == "img:1"
    assert proof["passed"] == ["image", "validate"] and proof["failed"] == []
    assert [f["check"] for f in proof["findings"]] == ["image", "validate"]
    assert out.data["state"] == bp.PROVEN and out.data["key"] == "demo"
    assert out.data["recorded_at"] and bp.load("demo").ok, "the proof was not recorded"


async def test_a_proof_that_fails_is_answered_with_what_failed_and_recorded_as_failed(demo):
    demo.ok = False

    with _in_the_shell():
        out = await actions.perform("box_prove", by=_shell(), project="demo")

    assert out.ok, "the proof ran: a red box is an answer, not a refusal"
    assert out.data["state"] == bp.NOT_PROVEN
    assert out.data["proof"]["failed"] == ["validate"]
    failed = [f for f in out.data["proof"]["findings"] if f["check"] == "validate"]
    assert failed[0]["remedy"] == "fix the failing test"
    assert bp.load("demo").ok is False


async def test_a_ref_proof_is_measured_and_never_recorded(demo, monkeypatch, tmp_path):
    from beeverforge import factory, loader

    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_k: tmp_path / "checkout")
    monkeypatch.setattr(loader, "load_manifest", lambda *_a, **_k: object())

    with _in_the_shell():
        out = await actions.perform("box_prove", by=_shell(), project="demo", ref="feat/x")

    assert out.ok and out.data["ref"] == "feat/x" and out.data["recorded_at"] is None
    assert bp.load("demo") is None, "a branch proof was recorded where the poller looks"


async def test_a_proof_already_running_here_is_refused_in_its_own_sentence(demo, monkeypatch):
    @contextlib.contextmanager
    def busy(*_a, **_k):
        raise bp.ProveBusy("demo")
        yield  # a generator, so `with` can enter it

    monkeypatch.setattr(bp, "box_probes", busy)

    with _in_the_shell():
        out = await actions.perform("box_prove", by=_shell(), project="demo")

    assert not out.ok and out.code == actions.CONFLICT
    assert out.message == bp.ProveBusy("demo").sentence
    assert bp.load("demo") is None, "a proof that measured nothing was recorded"


async def test_a_ref_proof_lets_its_key_go_however_it_ends_to_any_thread(demo, monkeypatch,
                                                                        tmp_path):
    """The host proves on a thread of its own (`asyncio.to_thread`), so the key is asked of
    ANOTHER thread here: `held_here` is true only in the holder's, and would miss a leak."""
    from beeverforge import factory, loader
    from beeverforge.util.filelock import FileLock

    def free() -> bool:
        lock = FileLock(bp.proof_lock_path("demo"))
        try:
            lock.acquire(timeout=0)
        except TimeoutError:
            return False
        lock.release()
        return True

    def unreadable(*_a, **_k):
        raise ValueError("no manifest on feat")

    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_k: tmp_path / "checkout")
    monkeypatch.setattr(loader, "load_manifest", unreadable)
    with _in_the_shell():
        out = await actions.perform("box_prove", by=_shell(), project="demo", ref="feat")
    assert not out.ok and out.code == actions.INVALID, out.message
    assert free(), "a ref proof whose manifest could not be read kept its key"

    monkeypatch.setattr(loader, "load_manifest", lambda *_a, **_k: object())
    with _in_the_shell():
        out = await actions.perform("box_prove", by=_shell(), project="demo", ref="feat")
    assert out.ok, out.message
    assert free(), "a ref proof that ran kept its key after it ended"


async def test_a_ref_that_cannot_be_read_is_said_without_the_credential_in_its_url(
        demo, monkeypatch, caplog):
    """The sentence reaches whoever asked, and a failed clone's text carries its URL."""
    from beeverforge import factory

    def clone_failed(*_a, **_k):
        raise RuntimeError("git clone https://x-access-token:ghs_live@github.com/acme/demo.git "
                           "exited 128")

    monkeypatch.setattr(factory, "resolve_repo_path", clone_failed)
    with _in_the_shell():
        out = await actions.perform("box_prove", by=_shell(), project="demo", ref="feat")

    assert not out.ok and out.code == actions.INVALID
    assert "exited 128" in out.message and "ghs_live" not in out.message, out.message
    assert "exited 128" in caplog.text and "ghs_live" not in caplog.text


def test_a_project_before_its_code_is_refused_before_a_proof_starts(demo, monkeypatch, tmp_path):
    """The row waits for the code by its declaration (#992), so `perform` says it in the sentence
    every door says. A proof that started would read `repo_path` — empty — as the product."""
    reg = tmp_path / "codeless.yaml"
    reg.write_text(json.dumps({"projects": {"myapp": {
        "name": "myapp", "repo_path": "",
        "product": {"docs_repo": "acme/myapp-context"}}}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(reg))

    def started(*_a, **_k):
        raise AssertionError("a proof started for a project with no code")

    monkeypatch.setattr(bp, "prove_the_box", started)

    out = asyncio.run(actions.perform("box_prove", by=_shell(), project="myapp"))

    assert not out.ok and out.data["reason"] == actions.NO_CODE_YET, out.message
    assert "first-source myapp" in out.message and demo.boxes == []

    from beeverforge.cli import app as cli

    result = CliRunner().invoke(cli, ["box", "prove", "myapp"])

    assert result.exit_code == 1, result.output
    assert result.output.startswith("✗ ") and "first-source myapp" in result.output, result.output
    assert demo.boxes == []


@pytest.mark.parametrize("in_the_shell", [True, False], ids=["host", "worker"])
async def test_an_unknown_project_answers_a_reason_never_a_traceback(demo, engine, in_the_shell):
    with _in_the_shell() if in_the_shell else contextlib.nullcontext():
        out = await actions.perform("box_prove", by=_panel(), project="nope")

    assert not out.ok and out.code == actions.NOT_FOUND
    assert out.data["reason"] == actions.NOT_FOUND
    assert "nope" in out.message and "demo" in out.message, out.message
    assert engine.started == [] and demo.boxes == []


# ── the worker's half: answers at once, one proof per key ───────────────────────────────────────

async def test_away_from_the_host_it_starts_the_proof_on_the_worker_and_answers_its_handle(
        demo, engine):
    from beeverforge.runtime.temporal import TASK_QUEUE

    out = await actions.perform("box_prove", by=_panel(), project="demo")

    assert out.ok, out.message
    (started,) = engine.started
    assert started["name"] == "BoxProveWorkflow" and started["task_queue"] == TASK_QUEUE
    assert started["arg"].project == "demo"
    assert started["id"] == bp.workflow_id("demo", "", "", "container") == out.data["handle"]
    assert started["execution_timeout"] == bp.PROOF_FLIGHT
    assert out.data["state"] == bp.RUNNING and out.data["proof"] is None
    assert demo.boxes == [], "the request proved the box itself"


async def test_a_shell_s_act_away_from_box_prove_proves_on_the_worker_too(demo, engine):
    """WHERE IT PROVES IS NOT THE TRANSPORT'S NAME. `beeverforge act box_prove` from an operator's
    laptop is `via="cli"` too; proven there, its record would land in a PROOF_DIR no worker reads,
    and the doctor would hold the next pickup as if it never ran."""
    out = await actions.perform("box_prove", by=_shell(), project="demo")

    assert out.ok and out.data["handle"] == bp.workflow_id("demo", "", "", "container"), out.message
    assert len(engine.started) == 1 and demo.boxes == []
    assert bp.load("demo") is None, "a proof was recorded by the process that asked"


async def test_away_from_the_shell_a_ref_is_refused_before_anything_starts(demo, engine):
    """A ref is measured and never recorded, so on the worker its answer would reach nobody."""
    out = await actions.perform("box_prove", by=_panel(), project="demo", ref="feat/x")

    assert not out.ok and out.code == actions.INVALID
    assert "beeverforge box prove demo --ref feat/x" in out.message, out.message
    assert engine.started == [] and demo.boxes == []


async def test_a_second_ask_while_a_proof_runs_answers_the_same_handle(demo, engine):
    first = await actions.perform("box_prove", by=_panel(), project="demo")
    second = await actions.perform("box_prove", by=_panel(), project="demo")

    assert first.data["handle"] == second.data["handle"]
    assert (first.data["joined"], second.data["joined"]) == (False, True)
    assert len(engine.started) == 1


async def test_away_from_the_shell_an_unknown_sandbox_is_refused_before_anything_starts(demo,
                                                                                         engine):
    """The worker could not open a box it does not know: answering `running` would be a proof
    that never runs, said as one that does."""
    out = await actions.perform("box_prove", by=_panel(), project="demo", sandbox="nonsuch")

    assert not out.ok and out.code == actions.INVALID and out.data["reason"]
    assert "nonsuch" in out.message and "Nothing was started" in out.message, out.message
    assert engine.started == [] and demo.boxes == []


async def test_away_from_the_shell_an_image_the_box_cannot_honour_is_refused(demo, engine,
                                                                            monkeypatch, tmp_path):
    """A project that declares `box.image`, asked to prove in a `worktree` box, which runs none —
    refused as `_start` refuses it, before the worker is asked."""
    from beeverforge import factory

    reg = tmp_path / "imaged.yaml"
    reg.write_text(json.dumps({"projects": {"demo": {
        "name": "demo", "repo": "acme/demo", "repo_path": "https://github.com/acme/demo.git",
        "box": {"image": "acme/demo-ci:3"}}}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(reg))
    monkeypatch.setattr(factory, "resolve_box_image", _real_resolve_box_image)

    out = await actions.perform("box_prove", by=_panel(), project="demo", sandbox="worktree")

    assert not out.ok and out.code == actions.INVALID and out.data["reason"]
    assert "box.image" in out.message and "worktree" in out.message, out.message
    assert engine.started == [] and demo.boxes == []


@pytest.mark.parametrize("kind", ["fargate", "worktree"])
async def test_away_from_the_shell_a_box_the_worker_may_not_prove_in_is_refused(demo, engine,
                                                                               monkeypatch, kind):
    """`fargate` has no local box to build, so the worker's proof raises after `running` was
    answered; `worktree` bounds nothing on a worker that is not its operator's (ADR-0049 D9)."""
    monkeypatch.delenv("BEEVERFORGE_OWN_WORK", raising=False)

    out = await actions.perform("box_prove", by=_panel(), project="demo", sandbox=kind)

    assert not out.ok and out.code == actions.INVALID and kind in out.message, out.message
    assert "Nothing was started" in out.message and engine.started == [] and demo.boxes == []


async def test_a_worker_that_is_its_operator_s_own_proves_in_the_worktree_box(demo, engine,
                                                                             monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_OWN_WORK", "1")

    out = await actions.perform("box_prove", by=_panel(), project="demo", sandbox="worktree")

    assert out.ok and engine.started[0]["arg"].sandbox == "worktree", out.message


async def test_the_box_the_row_checked_is_the_box_the_worker_is_asked_to_prove(demo, engine):
    await actions.perform("box_prove", by=_panel(), project="demo", sandbox=" Container ")
    await actions.perform("box_prove", by=_panel(), project="demo", repo="acme/web")

    assert [s["arg"].sandbox for s in engine.started] == ["container", "container"]


async def test_a_repository_s_proof_on_the_worker_is_its_own_flight(demo, engine):
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.card_repo import _runner_view

    _view, key = _runner_view(ProjectRegistry().get("demo"), "acme/web#0")
    assert key != "demo", "the stand-in repository resolved to the default one"

    default = await actions.perform("box_prove", by=_panel(), project="demo")
    other = await actions.perform("box_prove", by=_panel(), project="demo", repo="acme/web")

    assert default.ok and other.ok, (default.message, other.message)
    assert other.data["key"] == key
    assert other.data["handle"] == bp.workflow_id(key, "", "", "container")
    assert other.data["handle"] != default.data["handle"] and other.data["joined"] is False
    assert [s["id"] for s in engine.started] == [bp.workflow_id("demo", "", "", "container"),
                                                 bp.workflow_id(key, "", "", "container")]
    assert engine.started[1]["arg"].repo == "acme/web"


def test_a_ref_and_a_repository_are_their_own_proofs():
    """Spelled as the row starts a flight: with the ask's image and the box it checked, which for
    a plain ask is `container`. An id built with fewer arguments is one no flight runs under."""
    ids = {bp.workflow_id("demo", "", "", "container"),
           bp.workflow_id("demo", "feat/x", "", "container"),
           bp.workflow_id("demo--org--web", "", "", "container"),
           bp.workflow_id("demo", "feat/y", "", "container")}

    assert len(ids) == 4


async def test_with_no_engine_it_is_refused_as_unavailable(demo, monkeypatch):
    from beeverforge.actions.base import refused

    async def _connected():
        return None, refused(actions.UNAVAILABLE, "the durable engine is not answering")

    monkeypatch.setattr(catalog, "_connected", _connected)
    out = await actions.perform("box_prove", by=_panel(), project="demo")

    assert not out.ok and out.code == actions.UNAVAILABLE


async def test_a_start_the_engine_refuses_for_another_reason_is_said_with_a_reference(
        demo, monkeypatch, caplog):
    class _Broken:
        async def start_workflow(self, *_a, **_k):
            raise RuntimeError("namespace not found")

    async def _connected():
        return _Broken(), None

    monkeypatch.setattr(catalog, "_connected", _connected)
    out = await actions.perform("box_prove", by=_panel(), project="demo")

    assert not out.ok and out.code == actions.FAILED
    assert out.data["reference"] and out.data["reference"] in caplog.text


def test_the_worker_proves_and_records_it_driven_synchronously(demo):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import BoxProveInput

    said = acts._do_prove_box(BoxProveInput(project="demo"))

    assert said.startswith("PROVEN"), said
    assert bp.load("demo").ok and demo.boxes[0]["key"] == "demo"


def test_a_worker_proof_that_raises_replaces_the_previous_green_proof(demo, monkeypatch):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import BoxProveInput

    bp.save(Proof(project="demo", image="img:1", ok=True, findings=[]))
    assert bp.load("demo").ok

    def _raises(*_a, **_k):
        raise RuntimeError("the daemon went away")

    monkeypatch.setattr(bp, "prove_the_box", _raises)
    with pytest.raises(RuntimeError, match="the daemon went away"):
        acts._do_prove_box(BoxProveInput(project="demo"))

    recorded = bp.load("demo")
    assert not recorded.ok
    assert any("the daemon went away" in f.message for f in recorded.failures())
    reason = bp.gate_reason(SimpleNamespace(name="demo"), sandbox="container")
    assert reason and "FAILED" in reason


def test_a_repository_proof_that_raises_replaces_the_green_proof_under_that_repository_s_key(
        demo, monkeypatch):
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.card_repo import _runner_view
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import BoxProveInput

    _view, key = _runner_view(ProjectRegistry().get("demo"), "acme/web#0")
    assert key != "demo"
    bp.save(Proof(project=key, image="img:1", ok=True, findings=[]))
    bp.save(Proof(project="demo", image="img:1", ok=True, findings=[]))

    def _raises(*_a, **_k):
        raise RuntimeError("the clone went away")

    monkeypatch.setattr(bp, "prove_the_box", _raises)
    with pytest.raises(RuntimeError, match="the clone went away"):
        acts._do_prove_box(BoxProveInput(project="demo", repo="acme/web"))

    assert not bp.load(key).ok
    assert any("the clone went away" in f.message for f in bp.load(key).failures())
    assert bp.load("demo").ok


def test_a_ref_proof_that_raises_leaves_the_recorded_proof_alone(demo, monkeypatch):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import BoxProveInput

    bp.save(Proof(project="demo", image="img:1", ok=True, findings=[]))
    monkeypatch.setattr(bp, "prove_the_box", lambda *_a, **_k: 1 / 0)

    with pytest.raises(ZeroDivisionError):
        acts._do_prove_box(BoxProveInput(project="demo", ref="feature"))

    assert bp.load("demo").ok


def test_the_worker_says_an_unknown_project_and_raises_nothing(demo):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import BoxProveInput

    said = acts._do_prove_box(BoxProveInput(project="nope"))

    assert "nope" in said and demo.boxes == []


def test_the_workflow_runs_its_one_activity_bounded_and_heartbeating():
    from beeverforge.runtime.temporal import workflow as wf

    tree = ast.parse(inspect.getsource(wf.BoxProveWorkflow))
    (call,) = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
               and getattr(n.func, "attr", "") == "execute_activity"]
    given = {k.arg: ast.unparse(k.value) for k in call.keywords}

    assert ast.unparse(call.args[0]) == "prove_box"
    assert given == {"start_to_close_timeout": "BOX_PROOF_CEILING",
                     "heartbeat_timeout": "BOX_PROOF_HEARTBEAT", "retry_policy": "_ONCE"}
    assert bp.PROOF_HEARTBEAT < bp.PROOF_CEILING < bp.PROOF_FLIGHT


async def test_the_worker_s_proof_heartbeats_while_it_runs(monkeypatch):
    """Driven by the beats, not by a clock: the proof ends only once three beats have been heard,
    so an activity that ran it without heartbeating never lets it end (bounded, and then red)."""
    import threading

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import BoxProveInput

    beats: list[str] = []
    heard = threading.Event()

    def beat(*details):
        beats.append(details[0] if details else "")
        if len(beats) >= 3:
            heard.set()

    def proving(inp, _abandoned=None):
        heard.wait(timeout=5)
        return f"PROVEN — {inp.project}"

    monkeypatch.setattr(acts.activity, "heartbeat", beat)
    monkeypatch.setattr(acts, "_TURN_PULSE", 0)
    monkeypatch.setattr(acts, "_do_prove_box", proving)

    said = await acts.prove_box(BoxProveInput(project="demo"))

    assert said == "PROVEN — demo"
    assert len(beats) >= 3 and all("demo" in b for b in beats), beats


# ── a proof the workflow gave up on stops (#576) ───────────────────────────────────────────────

def test_an_abandoned_proof_is_not_recorded(demo, monkeypatch):
    """The workflow's ceiling passed while the body still ran: the engine sets `abandoned`, and the
    proof that finishes afterwards records nothing, so it cannot replace the standing record."""
    import threading

    from beeverforge.registry import ProjectRegistry

    abandoned = threading.Event()
    bp.save(Proof(project="demo", image="img:1", ok=True, findings=[]))

    def late(key, image, _probes, *, on_stage=None):
        abandoned.set()   # the engine gave the activity up while a gate was running
        return Proof(project=key, image=image, ok=False, findings=[Finding("setup", False, "x", "y")])

    monkeypatch.setattr(bp, "prove", late)
    run = bp.prove_the_box(ProjectRegistry().get("demo"), abandoned=abandoned)

    assert run.refused and run.proof is None and run.recorded_at is None
    assert bp.load("demo").ok, "the abandoned proof replaced the record"


def test_an_abandoned_worker_proof_that_raises_records_nothing(demo, monkeypatch):
    import threading

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import BoxProveInput

    abandoned = threading.Event()
    abandoned.set()
    bp.save(Proof(project="demo", image="img:1", ok=True, findings=[]))
    monkeypatch.setattr(bp, "prove_the_box", lambda *_a, **_k: 1 / 0)

    with pytest.raises(ZeroDivisionError):
        acts._do_prove_box(BoxProveInput(project="demo"), abandoned)

    assert bp.load("demo").ok


def _busy_for_another_thread(key: str) -> bool:
    """Whether a proof of `key` started by somebody else now would be refused (the lock is
    re-entrant for the thread that holds it, so the asking is done from another one)."""
    import threading

    answer: list[bool] = []

    def ask():
        try:
            bp._let_go(bp._hold_the_proof_of(key))
            answer.append(False)
        except bp.ProveBusy:
            answer.append(True)

    t = threading.Thread(target=ask)
    t.start()
    t.join()
    return answer[0]


def test_an_abandoned_proof_runs_no_more_commands_and_lets_go_of_the_key(tmp_path, monkeypatch):
    """The real `box_probes` over a box that records what it was asked: after the abandonment the
    manifest's remaining setup and gates (whose limits add up to more than the ceiling) are not run,
    and the key's lock is free the moment the box is cleaned up."""
    import threading

    from beeverforge import factory, loader
    from beeverforge.adapters.sandbox import registry as boxes

    ran: list[str] = []
    cleaned: list[object] = []

    class _Box:
        def prepare(self, **_kw):
            return "ws"

        def run(self, *, workspace, command, timeout, on_output=None):
            ran.append(command)
            return 0, ""

        def cleanup(self, *, workspace):
            cleaned.append(workspace)

    manifest = SimpleNamespace(setup=["pip install -e ."], base_branch="main",
                               validation={"test": {"command": "pytest", "timeout_minutes": 180}})
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path / "proofs")
    monkeypatch.setattr(boxes, "build_sandbox", lambda *_a, **_k: _Box())
    monkeypatch.setattr(factory, "box_knobs", lambda _p: {})
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_k: tmp_path)
    monkeypatch.setattr(loader, "load_manifest", lambda *_a, **_k: manifest)
    abandoned = threading.Event()

    with bp.box_probes(SimpleNamespace(name="demo"), "img:1", key="demo", sandbox="container",
                       abandoned=abandoned) as probes:
        assert probes.run_in_box("pip install -e .")[0] == 0
        assert _busy_for_another_thread("demo"), "the key was not held while the proof ran"
        abandoned.set()   # the ceiling passed
        rc, said = probes.run_gate("pytest", 180 * 60, lambda _line: None)

    assert rc != 0 and "abandoned" in said
    assert ran == ["pip install -e ."], "a command started after the proof was abandoned"
    assert cleaned and set(cleaned) == {"ws"}   # the watcher may have removed it first
    assert not _busy_for_another_thread("demo"), "the abandoned proof kept the key's lock"


def test_an_abandoned_proof_ends_the_run_in_flight_and_frees_the_key(tmp_path, monkeypatch):
    """A gate is usually MID-RUN when the ceiling passes. The run blocks until its box is taken away
    (no clock: it waits on an event the cleanup sets), so the key is free only if the abandonment
    itself ended it — not after the gate's own `timeout_minutes`."""
    import threading

    from beeverforge import factory, loader
    from beeverforge.adapters.sandbox import registry as boxes

    started, removed = threading.Event(), threading.Event()

    class _Box:
        def prepare(self, **_kw):
            return "ws"

        def run(self, *, workspace, command, timeout, on_output=None):
            started.set()
            removed.wait(timeout=30)   # a failsafe only: the cleanup is what ends it
            return (1, "killed") if removed.is_set() else (0, "ran to its own timeout")

        def cleanup(self, *, workspace):
            removed.set()

    manifest = SimpleNamespace(setup=[], base_branch="main",
                               validation={"test": {"command": "pytest", "timeout_minutes": 180}})
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path / "proofs")
    monkeypatch.setattr(boxes, "build_sandbox", lambda *_a, **_k: _Box())
    monkeypatch.setattr(factory, "box_knobs", lambda _p: {})
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_k: tmp_path)
    monkeypatch.setattr(loader, "load_manifest", lambda *_a, **_k: manifest)
    abandoned = threading.Event()
    got: list[tuple[int, str]] = []

    def prove_it():
        with bp.box_probes(SimpleNamespace(name="demo"), "img:1", key="demo", sandbox="container",
                           abandoned=abandoned) as probes:
            got.append(probes.run_gate("pytest", 180 * 60, lambda _line: None))

    proving = threading.Thread(target=prove_it)
    proving.start()
    assert started.wait(timeout=30)
    assert _busy_for_another_thread("demo")
    abandoned.set()   # the ceiling passed while the gate runs
    proving.join(timeout=30)

    assert not proving.is_alive(), "the run in flight outlived the abandonment"
    assert got and got[0][0] != 0
    assert not _busy_for_another_thread("demo"), "the abandoned proof kept the key's lock"


def test_an_abandoned_proof_stops_a_box_whose_cleanup_kills_nothing(tmp_path, monkeypatch):
    """The worktree box's `cleanup` removes the tree and ends no process: the gate runs on to its
    own timeout and the key stays locked. The run here ends ONLY on the box's `Stop` (no clock), so
    the key is free only if the proof gave its box a stop and the watcher requested it."""
    import threading

    from beeverforge import factory, loader
    from beeverforge.adapters.sandbox import registry as boxes

    started = threading.Event()
    cleaned: list[str] = []

    class _Box:
        stop = None

        def prepare(self, **_kw):
            return "ws"

        def run(self, *, workspace, command, timeout, on_output=None):
            started.set()
            stop = self.stop
            if stop is None:
                return 0, "no stop was given: ran to its own timeout"
            stop._event.wait(timeout=30)   # a failsafe only: the stop is what ends it
            return (1, "killed") if stop.requested else (0, "ran to its own timeout")

        def cleanup(self, *, workspace):
            cleaned.append(workspace)   # kills nothing, like the worktree box's

    manifest = SimpleNamespace(setup=[], base_branch="main",
                               validation={"test": {"command": "pytest", "timeout_minutes": 180}})
    monkeypatch.setattr(bp, "PROOF_DIR", tmp_path / "proofs")
    monkeypatch.setattr(boxes, "build_sandbox", lambda *_a, **_k: _Box())
    monkeypatch.setattr(factory, "box_knobs", lambda _p: {})
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_k: tmp_path)
    monkeypatch.setattr(loader, "load_manifest", lambda *_a, **_k: manifest)
    abandoned = threading.Event()
    got: list[tuple[int, str]] = []

    def prove_it():
        with bp.box_probes(SimpleNamespace(name="demo"), "img:1", key="demo", sandbox="worktree",
                           abandoned=abandoned) as probes:
            got.append(probes.run_gate("pytest", 180 * 60, lambda _line: None))

    proving = threading.Thread(target=prove_it)
    proving.start()
    assert started.wait(timeout=30)
    abandoned.set()
    proving.join(timeout=30)

    assert not proving.is_alive(), "the run in flight outlived the abandonment"
    assert got and got[0][0] != 0
    assert not _busy_for_another_thread("demo"), "the abandoned proof kept the key's lock"


async def test_prove_box_hands_the_turn_s_event_to_the_body_and_sets_it_on_cancel(monkeypatch):
    """The wiring: `prove_box` gives `_do_prove_box` the event `_turning` sets when the activity is
    cancelled. Cut to `_do_prove_box(inp)` and every body test above stays green."""
    import asyncio
    import threading

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import BoxProveInput

    seen: list[threading.Event] = []
    inside = threading.Event()

    def proving(_inp, abandoned=None):
        seen.append(abandoned)
        inside.set()
        abandoned.wait(timeout=30)   # returns when the event is set; the bound is a failsafe
        return "stopped"

    monkeypatch.setattr(acts.activity, "heartbeat", lambda *_a: None)
    monkeypatch.setattr(acts, "_TURN_PULSE", 0)
    monkeypatch.setattr(acts, "_do_prove_box", proving)

    task = asyncio.ensure_future(acts.prove_box(BoxProveInput(project="demo")))
    while not inside.is_set():
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(seen) == 1 and isinstance(seen[0], threading.Event) and seen[0].is_set()


class _Worker:
    """`temporalio.worker.Worker`, recorded: what each was built with. Runs nothing."""

    built: list[dict] = []

    def __init__(self, _client, **kwargs):
        _Worker.built.append(kwargs)

    async def run(self):
        return None


def test_the_worker_serves_the_box_proof(monkeypatch):
    """`worker.main()` booted with the engine faked: every worker it builds serves the workflow,
    and the activity the workflow runs."""
    from beeverforge.runtime.temporal import worker
    from beeverforge.runtime.temporal.activities import prove_box
    from beeverforge.runtime.temporal.workflow import BoxProveWorkflow

    async def _client():
        return "the client"

    async def _nothing(*_a, **_k):
        return []

    _Worker.built = []
    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    monkeypatch.setattr(worker, "Worker", _Worker)
    monkeypatch.setattr(worker, "load_dotenv", lambda *_a, **_k: False)
    monkeypatch.setattr(worker, "connect_at_birth", _client)
    monkeypatch.setattr(worker, "start_channel_listeners", lambda _projects: [])
    monkeypatch.setattr("beeverforge.registry.seed_registry", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.runtime.toolbox.populate", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.observability.health.listen", _nothing)
    monkeypatch.setattr("beeverforge.namespace.announce_build", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.runtime.temporal.schedule.ensure_all", _nothing)

    async def _the_upgrade():
        return type("_Decided", (), {"poll_former": True, "listed": True, "to_retire": ()})()

    # the boot's decision about 0.7's install, made without dialling an engine
    monkeypatch.setattr("beeverforge.runtime.temporal.schedule.decide_former", _the_upgrade,
                        raising=False)

    asyncio.run(asyncio.wait_for(worker.main(), timeout=10))

    assert _Worker.built, "the worker built no worker"
    for built in _Worker.built:
        assert BoxProveWorkflow in built["workflows"], built["task_queue"]
        assert prove_box in built["activities"], built["task_queue"]


# ── both transports, with the catalogue's authorization ────────────────────────────────────────

def test_through_the_panel_s_route_it_answers_the_handle(demo, engine, monkeypatch, caplog):
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    caplog.set_level(logging.INFO, logger="beeverforge.actions")
    r = TestClient(app).post("/api/act/box_prove", json={"params": {"project": "demo"}})

    assert r.status_code == 200, r.text
    assert r.json()["data"]["handle"] == bp.workflow_id("demo", "", "", "container")
    assert len(engine.started) == 1
    assert "action=box_prove" in caplog.text, "the audit line was not written"


def test_through_the_panel_s_route_an_unknown_project_is_a_404_with_its_reason(demo, engine,
                                                                               monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    r = TestClient(app).post("/api/act/box_prove", json={"params": {"project": "nope"}})

    assert r.status_code == 404, r.text
    assert r.json()["data"]["reason"] == actions.NOT_FOUND and "Traceback" not in r.text
    assert engine.started == []


async def test_the_layer_refuses_a_credential_without_the_floor_by_its_reason(demo, engine):
    ba = actions.Actor(id="bia", display="Bia", via="panel", admin=True,
                       scopes=frozenset({actions.PRODUCT}))

    out = await actions.perform("box_prove", by=ba, project="demo")

    assert not out.ok and out.code == actions.DENIED and out.data["reason"] == "out_of_scope"
    assert engine.started == [] and demo.boxes == []


def test_through_the_shell_s_act_it_answers_the_handle(demo, engine, caplog):
    from beeverforge.cli import app as cli

    caplog.set_level(logging.INFO, logger="beeverforge.actions")
    result = CliRunner().invoke(cli, ["act", "box_prove", "-p", "demo", "--json"])

    assert result.exit_code == 0, result.output
    body = json.loads(result.output)
    assert body["data"]["handle"] == bp.workflow_id("demo", "", "", "container")
    assert body["data"]["proof"] is None
    assert len(engine.started) == 1 and demo.boxes == []
    assert "action=box_prove" in caplog.text, "the audit line was not written"


def test_through_the_shell_s_act_a_caller_without_the_floor_is_refused(demo, engine, monkeypatch,
                                                                       caplog):
    """The shell's actor is unscoped today (ADR-0039 §2); this is the day it is not — a shell whose
    identity holds only the product's area. `act` hands the refusal on, it does not decide it."""
    from beeverforge.cli import app as cli

    real = actions.Actor
    monkeypatch.setattr(actions, "Actor", lambda **kw: real(**kw, scopes=frozenset({
        actions.PRODUCT})))
    caplog.set_level(logging.INFO, logger="beeverforge.actions")

    result = CliRunner().invoke(cli, ["act", "box_prove", "-p", "demo", "--json"])

    assert result.exit_code == 1, result.output
    body = json.loads(result.output)
    assert body["code"] == actions.DENIED and body["data"]["reason"] == "out_of_scope"
    assert engine.started == [] and demo.boxes == [] and bp.load("demo") is None
    assert "DENIED_SCOPE box_prove" in caplog.text, "the refusal was not audited"


# ── the verb is a mapping over the row ──────────────────────────────────────────────────────────

def test_the_box_prove_verb_goes_through_the_row(demo, monkeypatch):
    from beeverforge.cli import app as cli

    seen: list[tuple[str, dict]] = []
    real = actions.perform

    async def spy(name, *, by, **params):
        seen.append((name, dict(params)))
        return await real(name, by=by, **params)

    monkeypatch.setattr(actions, "perform", spy)
    result = CliRunner().invoke(cli, ["box", "prove", "demo"])

    assert result.exit_code == 0, result.output
    assert [name for name, _ in seen] == ["box_prove"]
    assert seen[0][1]["project"] == "demo"
    assert "PROVEN — demo can build and test in this box (recorded at" in result.output
    assert "  ok    validate  4 gate(s) green" in result.output
    assert "running your gates" in result.output, "the progress no longer reaches the terminal"


# ── the doctor's read is the one it was ─────────────────────────────────────────────────────────

async def test_the_doctor_s_box_proof_reads_what_the_row_recorded(demo):
    from beeverforge.onboarding import readiness

    def check():
        found, _ = readiness._box_proof(SimpleNamespace(
            proof=lambda: bp.load("demo"), box_honours_image=lambda _s: True,
            sandbox=lambda: "container", proof_dir=lambda: str(bp._proof_dir()),
            project_name="demo"), "demo")
        return found

    assert not check().ok, "a proof was there before the row ran"
    with _in_the_shell():
        await actions.perform("box_prove", by=_shell(), project="demo")

    found = check()
    assert found.check == "box_proof" and found.ok and "img:1" in found.message
    assert asyncio.iscoroutinefunction(catalog.CATALOG["box_prove"].run)


# ── #577: the asks are checked ──────────────────────────────────────────────────────────────────

@pytest.fixture
def keyed(demo, tmp_path, monkeypatch):
    """The registry key `shop` for a project whose own name is `demo`."""
    reg = tmp_path / "keyed.yaml"
    reg.write_text(json.dumps({"projects": {"shop": {
        "name": "demo", "repo": "acme/demo",
        "repo_path": "https://github.com/acme/demo.git"}}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(reg))
    return demo


async def test_a_registry_key_that_differs_from_the_name_still_proves_in_place(keyed, engine):
    from beeverforge.registry import ProjectRegistry

    with bp.proving_here(ProjectRegistry().get("shop"), record=bp.save, name="shop"):
        out = await actions.perform("box_prove", by=_shell(), project="shop")

    assert out.ok and out.data["state"] == bp.PROVEN and out.data["handle"] is None, out.message
    assert engine.started == [] and len(keyed.boxes) == 1


def test_the_cli_refuses_a_running_answer_instead_of_rendering_a_verdict(keyed, monkeypatch):
    from beeverforge import cli
    from beeverforge.actions.base import done

    monkeypatch.setattr(cli, "_perform", lambda *_a, **_k: done(
        "the proof is running on the worker", state=bp.RUNNING, proof=None, key="demo",
        recorded_at=None, handle="h", joined=False))

    result = CliRunner().invoke(cli.app, ["box", "prove", "shop"])

    assert result.exit_code == 1, result.output
    assert "running on the worker" in result.output
    assert "NOT PROVEN" not in result.output and "PROVEN —" not in result.output


@pytest.mark.parametrize("bad", ["../x/y", "acme", "acme/web#3", "a/b/c", "acme/we b", "-a/b"])
async def test_a_malformed_repo_is_refused_on_the_worker_before_anything_starts(demo, engine, bad):
    out = await actions.perform("box_prove", by=_panel(), project="demo", repo=bad)

    assert not out.ok and out.code == actions.INVALID, out.message
    assert repr(bad) in out.message and engine.started == []


async def test_a_second_ask_with_another_image_or_box_has_its_own_flight(demo, engine):
    plain = await actions.perform("box_prove", by=_panel(), project="demo")
    other_image = await actions.perform("box_prove", by=_panel(), project="demo", image="img:2")
    again = await actions.perform("box_prove", by=_panel(), project="demo", image="img:2")

    assert plain.ok and other_image.ok and again.ok
    assert plain.data["handle"] != other_image.data["handle"]
    assert other_image.data["joined"] is False
    assert again.data["handle"] == other_image.data["handle"] and again.data["joined"] is True


async def test_a_second_ask_in_another_box_has_its_own_flight(demo, engine, monkeypatch):
    """A proof in the `worktree` box measures something the `container` one does not: joining the
    running one would answer a box nobody proved."""
    monkeypatch.setenv("BEEVERFORGE_OWN_WORK", "1")

    plain = await actions.perform("box_prove", by=_panel(), project="demo")
    other_box = await actions.perform("box_prove", by=_panel(), project="demo", sandbox="worktree")
    again = await actions.perform("box_prove", by=_panel(), project="demo", sandbox="worktree")

    assert plain.ok and other_box.ok and again.ok, (plain.message, other_box.message)
    assert plain.data["handle"] != other_box.data["handle"]
    assert other_box.data["joined"] is False
    assert again.data["handle"] == other_box.data["handle"] and again.data["joined"] is True
    assert [s["arg"].sandbox for s in engine.started] == ["container", "worktree"]


async def test_a_repository_at_its_bound_starts_and_one_past_it_is_refused(demo, engine):
    """The bound is the repository's own: a repository it lets through still makes a ticket the
    qualified form accepts once `#` and a ref are put on it, which is how the row hands it on."""
    at = "acme/" + "w" * (actions._REPO_MAX - len("acme/"))
    assert actions._clean_ref(f"{at}#1") == (f"{at}#1", ""), "the bound outgrew the ticket form"

    fits = await actions.perform("box_prove", by=_panel(), project="demo", repo=at)
    past = await actions.perform("box_prove", by=_panel(), project="demo", repo=at + "w")

    assert fits.ok and engine.started[0]["arg"].repo == at, fits.message
    assert not past.ok and past.code == actions.INVALID, past.message
    assert len(engine.started) == 1, "the repository past the bound was started"
