"""THE DEPLOYMENT THE JOURNEY RUNS ON, in one folder: the engine (Temporal's own local server), the
worker as a process of its own, the board, the card record and the ledger (SQLite), the code and the
context repositories (git). Nothing is stood in for but the models (`model.py`)."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
#: where Temporal's own server is kept; named before `HOME` becomes the journey's
ENGINES = Path.home() / ".temporalio" / "bin"
PATH = os.environ.get("PATH", "")
PROJECT, ADMIN = "acme", "ana"
MANIFEST = """version: 1
setup: []
validate:
  test: "python -m pytest -q -p no:cacheprovider tests"
  security: "true"
merge_policy: auto
"""
#: the product's tests the day the factory arrives: one, and it passes
FIRST_TEST = "def test_the_product_is_there():\n    assert True\n"


def git(where, *args) -> str:
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {done.stderr[-400:]}")
    return done.stdout


def engine() -> str | None:
    """Temporal's server on this machine, or None."""
    return next((str(p) for p in sorted(ENGINES.glob("temporal*"))), shutil.which("temporal"))


def fetch_engine() -> None:
    """On a machine with no server yet: the one the SDK downloads, kept for the next run."""
    if engine():
        return
    from temporalio.testing import WorkflowEnvironment

    ENGINES.mkdir(parents=True, exist_ok=True)

    async def run():
        async with await WorkflowEnvironment.start_local(download_dest_dir=str(ENGINES)):
            pass
    asyncio.run(run())


def _free() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Bed:
    def __init__(self, home: Path, *, lead: str = "off", more: str = "") -> None:
        """`lead`: how the Tech Lead takes a technical stop, as the registry says it. `more`: what
        the product's own file for the factory says besides."""
        self.home, self.lead, self.more = home, lead, more
        self.port = _free()
        self.engine = self.worker = None
        #: where in the engine's output the leg begins and ends, as its own processes come and go
        self.engine_from = self.engine_to = None

    # ── what the deployment is ──

    def environment(self) -> dict[str, str]:
        h = self.home
        return {
            "JOURNEY_HOME": str(h), "HOME": str(h / "home"),
            "BEEVERFORGE_REGISTRY": str(h / "registry.yaml"),
            "BEEVERFORGE_BOARD_DB": str(h / "board.db"),
            "BEEVERFORGE_METRICS_SINK": "sqlite", "BEEVERFORGE_METRICS_DB": str(h / "metrics.db"),
            "BEEVERFORGE_LOG_DIR": str(h / "logs"), "BEEVERFORGE_STATE_DIR": str(h / "state"),
            "BEEVERFORGE_REPOS_DIR": str(h / "repos"), "BEEVERFORGE_REPO_CACHE": str(h / "cache"),
            "BEEVERFORGE_WORK_DIR": str(h / "work"), "BEEVERFORGE_RESUME_DIR": str(h / "resume"),
            # the box is a worktree and the builder is a script of this folder: the platform's own
            # word for a factory that runs on the machine of whoever started it
            "BEEVERFORGE_SANDBOX": "worktree", "BEEVERFORGE_OWN_WORK": "1",
            "BEEVERFORGE_LOG_LEVEL": "INFO", "BEEVERFORGE_LOG_FORMAT": "text",
            "BEEVERFORGE_PRODUCT_DEBOUNCE_SECONDS": "0",
            **{f"BEEVERFORGE_HARNESS_{role}": "scripted"
               for role in ("EXECUTOR", "REVIEWER", "TECHLEAD", "PRODUCT")},
            "TEMPORAL_ADDRESS": f"127.0.0.1:{self.port}",
            "GIT_AUTHOR_NAME": "journey", "GIT_AUTHOR_EMAIL": "journey@example.invalid",
            "GIT_COMMITTER_NAME": "journey", "GIT_COMMITTER_EMAIL": "journey@example.invalid",
            "PATH": f"{h / 'bin'}:{Path(sys.executable).parent}:{PATH}", "PYTHONPATH": str(ROOT)}

    def stand_up(self) -> None:
        """The machine, empty; the product, onboarded: its code, its context, its board."""
        for name in ("home", "logs", "state", "repos", "cache", "work", "resume"):
            (self.home / name).mkdir(parents=True, exist_ok=True)
        # the harness as a person installs it: a command that answers its version
        (self.home / "bin").mkdir(exist_ok=True)
        (self.home / "bin" / "scripted").write_text("#!/bin/sh\necho scripted 1.0\n")
        (self.home / "bin" / "scripted").chmod(0o755)
        for name in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "GH_TOKEN", "GITHUB_TOKEN"):
            os.environ.pop(name, None)
        os.environ.update(self.environment())
        from tests.journey import model

        model.HOME = self.home
        model.register()
        code = self.home / "code"
        (code / ".beeverforge").mkdir(parents=True)
        (code / ".beeverforge" / "project.yaml").write_text(MANIFEST + self.more)
        (code / "tests").mkdir()
        (code / "tests" / "test_first.py").write_text(FIRST_TEST)
        (code / "conftest.py").write_text("")
        (code / ".gitignore").write_text("__pycache__/\n")
        git(code, "init", "-q", "-b", "main"), git(code, "add", "-A")
        git(code, "commit", "-qm", "the product, empty")
        # the code lives on the forge; the factory works from a clone of it, as with a hosted one
        self.code = self.home / "hosted" / "acme.git"
        self.code.parent.mkdir()
        git(self.home, "clone", "-q", "--bare", str(code), str(self.code))
        shutil.rmtree(code)
        git(self.home, "clone", "-q", str(self.code), str(code))
        from beeverforge import namespace
        from beeverforge.adapters.board_setup.local import LocalBoardSetup
        from beeverforge.contracts.product import ProductConfig
        from beeverforge.contracts.project import Project, ProviderRef
        from beeverforge.registry import ProjectRegistry

        context = self.home / "context-files"
        (context / "requirements").mkdir(parents=True), (context / ".beeverforge").mkdir()
        (context / ".beeverforge" / "product.yaml").write_text(
            f"product: {PROJECT}\nsources:\n  - {PROJECT}\n")
        (context / "requirements" / ".gitkeep").write_text("")
        git(context, "init", "-q", "-b", "main"), git(context, "add", "-A")
        git(context, "commit", "-qm", "the context, empty")
        kept = Path(namespace.operator_path("context/acme/docs.git"))
        kept.parent.mkdir(parents=True, exist_ok=True)
        git(self.home, "clone", "-q", "--bare", str(context), str(kept))
        self.context = kept
        registry = ProjectRegistry()
        registry.add(Project(
            name=PROJECT, repo_path=str(code), language="pt", lane=1,
            tech_lead={"mode": self.lead},
            tracker=ProviderRef(kind="local", repo=PROJECT, options={}),
            forge=ProviderRef(kind="local", repo=PROJECT, options={}),
            product=ProductConfig(docs_repo="acme/docs", admins=[ADMIN], conversation="session")))
        LocalBoardSetup().create(project=registry.get(PROJECT), owner="", title=PROJECT, token=None)

    def command(self, *words: str) -> str:
        """One command of the operator's, through the real CLI."""
        from typer.testing import CliRunner

        from beeverforge.cli import app

        done = CliRunner().invoke(app, list(words))
        if done.exit_code:
            raise RuntimeError(f"beeverforge {' '.join(words)}: {done.output[-1500:]}")
        return done.output

    # ── its two processes ──

    def start_engine(self) -> None:
        """The server picks further ports of its own, and with every leg starting at once one of
        them may be taken: a server that ends while starting is started again, on a new port. Up is
        what it says of itself: a port that answers may be another leg's server, holding the port
        this one could not take. One that could not listen on one of them says its name all the same
        and dies a moment later, so it is read as ended."""
        log = self.home / "engine.log"
        for attempt in (1, 2, 3):
            self.engine = subprocess.Popen(
                [engine() or "temporal", "server", "start-dev", "--ip", "127.0.0.1", "--port",
                 str(self.port), "--headless", "--log-level", "error"],
                stdout=log.open("w"), stderr=subprocess.STDOUT)

            def answers():
                said = log.read_text(errors="replace")
                if self.engine.poll() is not None or "Failed to start gRPC listener" in said:
                    return "ended"
                return ("Temporal Server:" in said
                        and socket.create_connection(("127.0.0.1", self.port), 1))

            if self.wait("the engine", answers, 30) != "ended":
                return
            self.engine.kill(), self.engine.wait()
            if attempt < 3:
                log.replace(self.home / f"engine-{attempt}.log")
                self.port = _free()
                os.environ.update(self.environment())
        raise RuntimeError(f"the engine did not start in three attempts: {log.read_text()[-600:]}")

    def start_worker(self) -> None:
        said = self.home / "worker.log"
        before = said.read_text().count("worker up") if said.exists() else 0
        self.worker = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("worker.py"))], cwd=self.home,
            env={**os.environ, **self.environment()}, stdout=said.open("a"),
            stderr=subprocess.STDOUT)
        self.wait("the worker", lambda: said.read_text().count("worker up") > before, 60)
        if self.engine_from is None:
            self.engine_from = (self.home / "engine.log").stat().st_size

    def cut_the_worker(self) -> None:
        """The machine loses power under the worker: no warning, nothing drained."""
        self.worker.send_signal(signal.SIGKILL)
        self.worker.wait()

    def stop(self) -> None:
        log = self.home / "engine.log"
        self.engine_to = log.stat().st_size if log.exists() else None
        for p in (self.worker, self.engine):
            if p is not None and p.poll() is None:
                p.terminate()
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    p.kill()

    def said_while_it_ran(self) -> dict[str, str]:
        """The worker's output, whole; the engine's from the worker being up to the leg's end. A
        dev server says errors of its own while it comes up, with nothing of the platform's yet
        connected, and while it is taken down."""
        engine = (self.home / "engine.log").read_bytes()[self.engine_from or 0:self.engine_to]
        return {"worker": (self.home / "worker.log").read_text(errors="replace"),
                "engine": engine.decode(errors="replace")}

    def wait(self, what: str, look, seconds: float = 60):
        """What `look` answers once it answers something; what it was waiting for, in the error."""
        end, last = time.time() + seconds, ""
        while time.time() < end:
            if lost := self.kept("unscripted.jsonl"):
                raise LookupError(f"while waiting for {what}, a model was asked something nobody "
                                  f"scripted: {lost[0]['what']} {lost[0].get('tools') or ''}\n"
                                  f"{lost[0]['message'][-1500:]}")
            try:
                if found := look():
                    return found
            except Exception as exc:  # noqa: BLE001 — not there yet; said if it never comes
                last = repr(exc)
            time.sleep(0.25)
        raise TimeoutError(f"{what} did not come in {seconds:.0f} s {last}")

    # ── what a person and the clock do ──

    def says(self, text: str, *, who: str = ADMIN):
        """A person writes to the product owner, through the door the panel calls."""
        from beeverforge.actions import perform
        from beeverforge.actions.base import Actor

        actor = Actor(id=who, display=who, via="journey", admin=who == ADMIN,
                      conversation=f"person:{who}")
        return asyncio.run(perform("product_say", by=actor, project=PROJECT, message=text,
                                   wait=True, thread=f"person:{who}"))

    def does(self, act: str, *, who: str = ADMIN, **given):
        """A person presses a button of the panel."""
        from beeverforge.actions import perform
        from beeverforge.actions.base import Actor

        said = asyncio.run(perform(act, by=Actor(id=who, display=who, via="journey",
                                                 admin=who == ADMIN), project=PROJECT, **given))
        if not getattr(said, "ok", False):
            raise RuntimeError(f"{act}: {said}")
        return said

    def the_clock(self, name: str) -> None:
        """The schedule whose id holds `name`, run now: the platform's own clock, not waited for."""
        async def run():
            from beeverforge.runtime.temporal import view

            client = await view.connect()
            found = [s.id async for s in await client.list_schedules() if name in s.id]
            for one in found:
                await client.get_schedule_handle(one).trigger()
            return found
        if not asyncio.run(run()):
            raise LookupError(f"no schedule is called {name}")

    def engine_says(self, tell, *, steps_of=()) -> None:
        """Every run the engine holds: its kind, its state and what it answered."""
        async def run():
            from beeverforge.runtime.temporal import view

            client = await view.connect()
            async for w in client.list_workflows(""):
                answer = ""
                if w.status is not None and w.status.name == "COMPLETED":
                    answer = str(await client.get_workflow_handle(w.id, run_id=w.run_id).result())
                tell(w.workflow_type, w.id[-40:], w.status.name if w.status else "", answer[:300])
                if w.workflow_type in steps_of:
                    asked = {}
                    async for e in client.get_workflow_handle(w.id, run_id=w.run_id).fetch_history_events():
                        a, done = (e.activity_task_scheduled_event_attributes,
                                   e.activity_task_completed_event_attributes)
                        if a.activity_type.name:
                            asked[e.event_id] = a.activity_type.name
                        elif done.scheduled_event_id:
                            tell("   ", asked.get(done.scheduled_event_id), "->", " ".join(
                                p.data.decode(errors="replace") for p in done.result.payloads)[:200])
        asyncio.run(run())

    def minutes_pass(self) -> None:
        """The three minutes a place in the lane stays given for (`lane_places.GIVEN_FOR`): a real
        job outlives them, one of this journey ends in seconds."""
        p = self.home / "state" / "lane-places.json"
        if p.exists():
            p.write_text(json.dumps({k: {**v, "at": v["at"] - 600}
                                     for k, v in json.loads(p.read_text()).items()}))

    def until(self, what: str, look, *, clock: str = "poll", seconds: float = 45):
        """The clock turns until `look` answers something."""
        end = time.time() + seconds
        while True:
            self.minutes_pass()
            for one in clock.split():
                self.the_clock(one)
            try:
                return self.wait(what, look, min(6, max(1, end - time.time())))
            except TimeoutError:
                if time.time() > end:
                    raise

    # ── what is on record ──

    def rows(self, sql: str, *given, db: str = "board.db") -> list[dict]:
        c = sqlite3.connect(f"file:{self.home / db}?mode=ro", uri=True, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in c.execute(sql, given)]
        finally:
            c.close()

    def cards(self) -> dict[str, dict]:
        return {str(r["ref"]): r for r in self.rows("select * from cards order by ref")}

    def requirements(self) -> dict[str, str]:
        names = git(self.context, "ls-tree", "-r", "--name-only", "main", "requirements/").split()
        return {n: git(self.context, "show", f"main:{n}") for n in names if n.endswith(".md")}

    def events(self, ref: str) -> list[str]:
        """What the card's own record says happened to it, in order."""
        found = []
        for r in self.rows("select sk, data from metrics where kind='card_transition' and pk=? "
                           "order by sk", PROJECT, db="metrics.db"):
            d = json.loads(r["data"])
            if "#effect#" not in r["sk"] and str(d.get("ticket")).lstrip("#") == ref:
                found.append((d.get("extra") or {}).get("event") or "?")
        return found

    def told(self) -> list[str]:
        """What the product owner said to people, in order."""
        from beeverforge.memory import transcript

        kept = [json.loads(r["data"]) for r in self.rows(
            "select data from metrics where kind='message' order by ts", db="metrics.db")]
        # the text rests sealed (ADR-0070), and a line that does not open is left out by the
        # reader: said here, or every check of what people were told would pass on nothing
        opened = transcript.opened(kept, "")
        if len(opened) != len(kept):
            raise LookupError(f"{len(kept) - len(opened)} of {len(kept)} messages do not open")
        said = [row["extra"] for row in opened]
        return [str(m.get("text") or "") for m in said if not str(m.get("text")).startswith("JOURNEY")]

    def shown(self) -> list[str]:
        """Everything a person can read of what was said to them: the product owner's answers, the
        conversations' messages and the comments on the cards."""
        from beeverforge.memory import messages

        # read as the product reads them: what of a row rests sealed is opened there, and one that
        # does not open says nothing, which no check may take for nothing wrong
        read = messages.read(PROJECT)
        shut = [m for m in read if m.scope and m.kind != messages.ANSWERED and not m.text]
        if shut:
            raise LookupError(f"{len(shut)} of {len(read)} messages of the channel do not open")
        return (self.told() + [m.text for m in read]
                + [r["body"] for r in self.rows("select body from comments order by ref, seq")])

    def handed(self) -> list[str]:
        """How each change handed to the Tech Lead stands."""
        from beeverforge.registry import ProjectRegistry
        from beeverforge.roles import outbox

        return [r["state"] for r in outbox.rows(ProjectRegistry().get(PROJECT))
                if r["kind"] == outbox.HANDED]

    def changes(self) -> dict[str, str]:
        return {r["head"]: r["state"] for r in self.rows("select * from pull_requests")}

    def heads(self) -> list[str]:
        """The branches of the pull requests, in the order they were opened."""
        return [r["head"] for r in self.rows("select * from pull_requests order by rowid")]

    def built(self) -> int:
        return len([r for r in self.kept("built.jsonl") if r["how"] == "execute"])

    def at_work(self) -> list[str]:
        """The cards the engine holds a job for now."""
        async def run():
            from beeverforge.runtime.temporal import view

            client = await view.connect()
            return sorted([w.id async for w in client.list_workflows(
                "ExecutionStatus='Running' AND WorkflowType='JobWorkflow'")])
        return asyncio.run(run())

    def waits_for(self) -> dict[str, dict]:
        """What each job at work says it waits for, as the panel reads it."""
        async def run():
            from beeverforge.runtime.temporal import view

            client = await view.connect()
            return {w.id: await view.job_detail(client, PROJECT, w.id.rsplit("-", 1)[-1], "default")
                    async for w in client.list_workflows(
                        "ExecutionStatus='Running' AND WorkflowType='JobWorkflow'")}
        return asyncio.run(run())

    def on_main(self) -> list[str]:
        return git(self.code, "ls-tree", "-r", "--name-only", "main").split()

    def somebody_writes(self, name: str, text: str, why: str) -> None:
        """A person of the project commits to the main branch, outside the factory."""
        aside = self.home / "aside"
        if not aside.exists():
            git(self.home, "clone", "-q", str(self.code), str(aside))
        git(aside, "fetch", "-q", "origin"), git(aside, "reset", "-q", "--hard", "origin/main")
        (aside / name).write_text(text)
        git(aside, "add", "-A"), git(aside, "commit", "-qm", why)
        git(aside, "push", "-q", "origin", "HEAD:main")

    def kept(self, name: str) -> list[dict]:
        p = self.home / name
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []
