"""#247 — a harness that cannot run is said as that, once, and before a card needs it.

The sizer runs the WORKER's own `claude`, not the copy the box is given. Measured 2026-10-23: the
worker's was 2.1.219, the project's model needs 2.1.280, and 23 of 23 cards were sized by nothing,
each with "unparseable verdict" on it, while `box prove` passed.

WHAT IS PROVEN HERE, through the shipped adapter, the host worktree the judging passes run in, a real
git repository and a real `claude` on `PATH` (a script that prints the CLI's own measured stream,
`tests/fixtures/claude_cli/`): only the tracker and the model are doubles.

  · a failed sizing degrades as `harness failed: <first line>`, never as an unparseable verdict;
  · a harness that cannot run files one impediment for N cards, naming the role, the binary that ran,
    its version and the error, and the next sizing that succeeds closes it on the board;
  · a card its harness could not finish (the turn cap) files none: the harness is asked one word, and
    it answers;
  · `box prove` asks the same harness the same word, before any card, as an advisory finding.
"""

from __future__ import annotations

import os
import subprocess
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge import namespace
from beeverforge.contracts.project import FactoryBoard, Project, ProviderRef
from beeverforge.ops import impediment
from beeverforge.runtime import judging_harness
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import PreflightInput
from beeverforge.testing.local_flow import InMemoryTracker
from tests import claude_cli_output as cli

#: The error of the issue, as the worker's CLI printed it, and a second line of its own.
_TOO_OLD = ("API Error: 400 Claude Code 2.1.219 does not support this model; version 2.1.280 or "
            "newer is required.\nRun 'claude update', then try again.")
_FIT = ('```json\n{"verdict": "fit", "plan": [{"criterion": 1, "creates": ["test_c.py"], '
        '"check": "new test: test_c.py"}], "missing": []}\n```')


def _fails(words: str) -> tuple[int, str]:
    """The pinned CLI's stream for a call the API refused (measured), saying `words`."""
    init, said, result = cli.measured("stream-json-verbose.stdout.jsonl")
    said = {**said, "message": {**said["message"], "content": [{"type": "text", "text": words}]}}
    return 1, cli.stdout(init, said, {**result, "result": words})


def _says(words: str) -> tuple[int, str]:
    return 0, cli.stdout(cli.init_event(), cli.assistant_event(words, tokens=(12, 1)),
                         cli.result_event(words, cost=0.01, tokens=(12, 1)))


def _out_of_turns() -> tuple[int, str]:
    """The end of a pass that reached its turn cap: no result text, and the subtype that says it."""
    last = cli.result_event("", cost=0.4, turns=40, tokens=(900, 700))
    return 1, cli.stdout(cli.init_event(), cli.assistant_event("reading", tokens=(900, 700)),
                         {**last, "is_error": True, "subtype": "error_max_turns"})


class _WorkerCli:
    """A `claude` on this worker's `PATH`: it prints its version, and answers the proof's one word
    and any other prompt with the stream a test gave it. Every call it served is in `calls()`."""

    def __init__(self, folder: Path, monkeypatch) -> None:
        self.folder = folder
        folder.mkdir()
        self.path = folder / "claude"
        self.path.write_text(
            "#!/bin/sh\n"
            f"here={folder}\n"
            'if [ "$1" = "--version" ]; then cat "$here/version"; exit 0; fi\n'
            "kind=size\n"
            'if cat | grep -q "the single word READY"; then kind=word; fi\n'
            'echo "$kind $*" >> "$here/calls"\n'
            'sleep "$(cat "$here/$kind.sleep")"\n'
            'cat "$here/$kind.out"\n'
            'exit "$(cat "$here/$kind.rc")"\n')
        self.path.chmod(0o755)
        monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")

    def now(self, *, size=None, word=None, version="2.1.219 (Claude Code)", hangs=0) -> None:
        (self.folder / "version").write_text(version + "\n")
        for kind, (rc, out) in (("size", size or _fails(_TOO_OLD)),
                                ("word", word or _fails(_TOO_OLD))):
            (self.folder / f"{kind}.rc").write_text(str(rc))
            (self.folder / f"{kind}.out").write_text(out)
            (self.folder / f"{kind}.sleep").write_text(str(hangs))

    def calls(self, kind: str) -> list[str]:
        log = self.folder / "calls"
        lines = log.read_text().splitlines() if log.exists() else []
        return [line for line in lines if line.startswith(kind + " ")]


@pytest.fixture
def worker_cli(tmp_path, monkeypatch) -> _WorkerCli:
    made = _WorkerCli(tmp_path / "bin", monkeypatch)
    made.now()
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    return made


def _origin(tmp_path: Path) -> Path:
    origin = tmp_path / "origin"
    (origin / namespace.DIR).mkdir(parents=True)
    (origin / namespace.MANIFEST).write_text(
        "version: 1\nbase_branch: main\npreflight:\n  enabled: true\n  code_check: false\n")
    (origin / "app.py").write_text("x = 1\n")
    for args in (["init", "-b", "main"], ["config", "user.email", "t@t"],
                 ["config", "user.name", "t"], ["add", "-A"], ["commit", "-m", "init"]):
        subprocess.run(["git", *args], cwd=origin, check=True, capture_output=True)
    return origin


@pytest.fixture
def books(tmp_path, monkeypatch, worker_cli) -> InMemoryTracker:
    """The project `books`, its board and the factory's on one tracker, and four cards (#101-#104)."""
    import beeverforge.adapters.forge.registry as forge_registry
    import beeverforge.credentials as bot_mod
    import beeverforge.factory as factory_mod

    origin = _origin(tmp_path)
    tracker = InMemoryTracker()
    for n in range(4):
        tracker.create(f"card {n}", "a small change", column="TO-DO")
    project = Project(
        name="books", repo_path="/work/books", door="gate",
        tracker=ProviderRef(kind="github", repo="o/app"),
        forge=ProviderRef(kind="github", repo="o/app"),
        factory_board=FactoryBoard(
            tracker=ProviderRef(kind="github", repo="AcmeCorp/beeverforge"), supervisor=""))
    monkeypatch.setattr(acts, "_tracker_for", lambda project: tracker)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(forge_registry, "clone_url_for",
                        lambda project, repo="", *, token=None: str(origin))
    monkeypatch.setattr(bot_mod, "forge_token", lambda: None)
    monkeypatch.setattr(factory_mod, "github_app_token_from_env", lambda: None)
    monkeypatch.setattr(impediment, "_tracker_for", lambda *a, **k: tracker)
    impediment._LAST.clear()
    impediment._FILED.clear()
    return tracker


def _sized(issue: int):
    return acts._do_preflight(PreflightInput(project="books", issue=str(issue)))


def _impediments(tracker: InMemoryTracker) -> list[str]:
    """Every problem card ever filed, open or closed."""
    return [f"#{n}" for n, t in tracker._tickets.items() if t["title"].startswith("[beeverforge]")]


# ── the pre-flight ──────────────────────────────────────────────────────────────────────────────

def test_a_harness_failure_degrades_as_harness_failed_not_unparseable(books):
    result = _sized(101)

    assert result.degraded is not None
    assert result.degraded.startswith("harness failed: API Error: 400 Claude Code 2.1.219")
    assert "unparseable" not in result.degraded
    assert "claude update" not in result.degraded, "more than the error's first line"


def test_one_impediment_for_many_cards_and_the_next_sizing_closes_it_on_the_board(
        books, worker_cli):
    for issue in (101, 102, 103):
        assert _sized(issue).degraded.startswith("harness failed:")

    [ref] = _impediments(books)
    card = books.get_ticket(ref)
    assert card.state == "open" and "pre-flight harness" in card.title
    assert "role sizer" in card.raw
    assert f"claude_code at {worker_cli.path} (2.1.219 (Claude Code))" in card.raw, (
        "the binary named is not the one the sizer ran")
    assert "API Error: 400 Claude Code 2.1.219 does not support this model" in card.raw
    assert len(worker_cli.calls("word")) == 1, "a filed impediment was paid for again"

    worker_cli.now(size=_says(_FIT), version="2.1.328 (Claude Code)")  # the worker's CLI is updated
    result = _sized(104)

    assert result.degraded is None and result.verdict == "fit"
    card = books.get_ticket(ref)
    assert (card.state, card.state_reason) == ("closed", "completed"), "it is still on the board"
    said = [body for at, body in books.comments if at.lstrip("#") == ref.lstrip("#")]
    assert len(said) == 1 and "the sizer harness answered" in said[0], said


def test_a_card_its_harness_could_not_finish_files_no_impediment(books, worker_cli):
    """One oversized card and one that sizes, again and again: filed on the first and closed on the
    second, the impediment would open and close for ever and say the harness cannot run."""
    for _round in range(2):
        worker_cli.now(size=_out_of_turns(), word=_says("READY"))
        assert "40-turn" in _sized(101).degraded
        worker_cli.now(size=_says(_FIT), word=_says("READY"))
        assert _sized(102).degraded is None

    assert _impediments(books) == []


def test_a_harness_at_its_limit_when_asked_files_no_impediment(books, worker_cli):
    """It lifts by itself, as the pause of a sizing that met the same limit does."""
    worker_cli.now(size=_fails("API Error: 500 internal error"),
                   word=_fails("You've hit your session limit · resets 10:30pm (UTC)"))

    assert _sized(101).degraded == "harness failed: API Error: 500 internal error"
    assert _impediments(books) == []


def test_a_crashed_cli_is_filed_with_what_it_printed(books, worker_cli):
    """It writes no event, so the adapter's own sentence describes a stream and names no cause."""
    crash = (127, "claude: error while loading shared libraries: libc.musl-x86_64.so.1\n")
    worker_cli.now(size=crash, word=crash)

    assert _sized(101).degraded.startswith("harness failed: no result event")

    [ref] = _impediments(books)
    assert "error while loading shared libraries" in books.get_ticket(ref).raw


def test_the_impediment_carries_what_the_card_said_and_what_the_harness_said_when_asked(
        books, worker_cli):
    """The two can differ: the card's sizing met an error of its own, and the harness, asked the
    one word, cannot even start. A person needs both."""
    crash = (127, "claude: error while loading shared libraries: libc.musl-x86_64.so.1\n")
    worker_cli.now(size=_fails("API Error: 500 internal error"), word=crash)

    assert _sized(101).degraded == "harness failed: API Error: 500 internal error"

    [ref] = _impediments(books)
    filed = books.get_ticket(ref).raw
    assert "API Error: 500 internal error" in filed and "error while loading shared libraries" in filed


# ── the one question ────────────────────────────────────────────────────────────────────────────

def _project(**over) -> Project:
    return Project(name="books", repo_path="/work/books", **over)


def test_it_runs_the_sizers_model_and_its_cost_is_recorded(worker_cli):
    from beeverforge.observability.registry import deployment_metrics_sink

    worker_cli.now(word=_says("READY"))
    answer = judging_harness.ask(_project(model={"techlead": "the-judges-model"}))

    assert (answer.answered, answer.detail, answer.roles) == (True, "READY", ("techlead",))
    [call] = worker_cli.calls("word")
    assert "--model=the-judges-model" in call.split()
    [row] = deployment_metrics_sink().records_of_kind("books", "agent_run")
    assert (row["role"], row["ticket"], row["cost_usd"]) == ("prove", "prove:books", 0.01)


def test_a_worker_with_no_such_cli_is_an_answer_and_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")

    answer = judging_harness.ask(_project())

    assert not answer.answered
    assert answer.where == "claude_code: no `claude` on this worker's PATH"


def test_a_harness_that_cannot_be_built_is_an_answer_and_not_a_crash():
    answer = judging_harness.ask(_project(harness="a-harness-nobody-ships"))

    assert not answer.answered and "a-harness-nobody-ships" in answer.detail


def test_a_harness_that_hangs_is_stopped_and_said_to_have_hung(worker_cli, monkeypatch):
    from beeverforge import box_prove

    monkeypatch.setattr(box_prove, "ONE_WORD_SECONDS", 1)
    worker_cli.now(word=_says("READY"), hangs=20)

    answer = judging_harness.ask(_project())

    assert (answer.answered, answer.detail) == (
        False, "it did not answer within 1s and was stopped")


def test_one_question_answers_for_every_role_on_one_harness_and_model():
    product = {"docs_repo": "o/docs"}

    assert judging_harness.roles_on_this_worker(_project()) == [("techlead",)]
    assert judging_harness.roles_on_this_worker(_project(product=product)) == [
        ("techlead", "product", "reviewer")]
    assert judging_harness.roles_on_this_worker(
        _project(product=product, model={"product": "another"})) == [
        ("techlead", "reviewer"), ("product",)]


# ── the proof, before any card ──────────────────────────────────────────────────────────────────

class _Box:
    """The project's own box, whose copy of the harness was updated and answers."""

    def __init__(self, folder: Path) -> None:
        self.workspace = SimpleNamespace(path=str(folder))

    def prepare(self, **_kw):
        return self.workspace

    def cleanup(self, **_kw):
        pass

    def harness_path(self, name):
        return f"/opt/beeverforge-toolbox/bin/{name}"

    def run(self, *, workspace, command, timeout, on_output=None):
        return _says("READY") if "the single word READY" in command else (0, "")


@contextmanager
def _probes(tmp_path, monkeypatch, project, **more):
    """`box_probes` itself over `_Box`, with the image's own stations answered as green."""
    from beeverforge import box_prove
    from beeverforge.adapters.sandbox import registry as sandboxes

    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path / "proofs")  # its lock, never /var/lib
    monkeypatch.setattr(sandboxes, "installed_box_traits",
                        lambda _kind: SimpleNamespace(honours_image=True))
    monkeypatch.setattr(sandboxes, "build_sandbox", lambda *_a, **_kw: _Box(tmp_path))
    manifest = SimpleNamespace(base_branch="main", setup=[], validation={})
    with box_prove.box_probes(project, "an-image", repo_path=tmp_path, manifest=manifest,
                              key="books", sandbox="container", **more) as probes:
        yield replace(
            probes, resolve_digest=lambda _img: "sha256:" + "a" * 64, contract=lambda _img: {},
            image_platform=lambda _img: ("linux", "arm64", "glibc"),
            toolbox_stamp=lambda: {"variant": "linux-arm64-glibc", "harnesses": ["claude"]},
            env_in_box=lambda names: {n: "x" for n in names}, trust_files=lambda: None,
            harness_reachable=lambda: (True, "200"), inlined_documents=None)


def _judging(proof) -> list:
    return [f for f in proof.findings if f.check == "judging harness"]


def test_the_proof_says_the_workers_cli_cannot_run_the_model_though_the_box_answers(
        tmp_path, monkeypatch, worker_cli):
    """The measured deployment: the box's copy answers, the worker's is too old for the model."""
    from beeverforge.box_prove import prove

    with _probes(tmp_path, monkeypatch, _project()) as probes:
        proof = prove("books", "an-image", probes)

    assert next(f for f in proof.findings if f.check == "harness answer").ok
    [said] = _judging(proof)
    assert said.mark == "warn" and said in proof.advisories()
    assert f"claude_code at {worker_cli.path} (2.1.219 (Claude Code))" in said.message
    assert "techlead" in said.message and "API Error: 400 Claude Code 2.1.219" in said.message
    assert "on the worker" in said.remedy and "set-model" in said.remedy
    assert proof.ok, "a pass no job makes held the pickup"


def test_the_proof_says_the_workers_cli_answered_and_names_it(tmp_path, monkeypatch, worker_cli):
    from beeverforge.box_prove import prove

    worker_cli.now(word=_says("READY"), version="2.1.328 (Claude Code)")
    with _probes(tmp_path, monkeypatch, _project()) as probes:
        proof = prove("books", "an-image", probes)

    [said] = _judging(proof)
    assert said.ok and f"{worker_cli.path} (2.1.328 (Claude Code))" in said.message


def test_a_proof_the_worker_gave_up_on_asks_nothing(tmp_path, monkeypatch, worker_cli):
    import threading

    abandoned = threading.Event()
    with _probes(tmp_path, monkeypatch, _project(), abandoned=abandoned) as probes:
        abandoned.set()
        assert probes.judging_harnesses() == []

    assert worker_cli.calls("word") == []


def test_a_sign_in_the_harness_refuses_is_filed_and_a_usage_limit_is_not(books, worker_cli):
    """A usage limit lifts by itself; a refused sign-in does not, and every card met it unsaid."""
    limit = _fails("You've hit your session limit · resets 10:30pm (UTC)")
    worker_cli.now(size=limit, word=limit)
    assert _sized(101).degraded == "agent paused: rate_limit"
    assert _impediments(books) == []

    refused = _fails("API Error: 401 authentication_error: Invalid bearer token")
    worker_cli.now(size=refused, word=refused)
    assert _sized(102).degraded == "agent paused: auth"

    assert len(_impediments(books)) == 1
