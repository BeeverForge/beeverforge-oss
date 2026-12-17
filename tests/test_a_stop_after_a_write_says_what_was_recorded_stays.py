"""Every write a turn makes is known to the line a stopped turn says, and a stopped turn's harness
writes in a temporary directory of its own (#1016, the fourth review of #1066).

"A write happened" is one count on the turn's stop (`stop.wrote`), raised where the write
succeeds: the product's record, the ledger, the plans, the cases, a person's answer to a
proposal, and every act of the confirmation's table. A lent stop's commands get a TMPDIR named by
its mark (`worktree.tmpdir_of`)."""

from __future__ import annotations

import ast
import copy
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent import live as live_mod
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.stopping import Stop
from beeverforge.adapters.sandbox.worktree import job_tmpdir, tmpdir_of
from beeverforge.product import confirm, door, engine, staging, stop, voice
from beeverforge.product.authoring import WriteResult
from beeverforge.product.engine import Message
from beeverforge.product.role import ProductAnswer
from tests.test_the_po_streams_its_answer_and_can_be_stopped import (  # noqa: F401 — the bed
    LANG,
    _Box,
    _Module,
    _project,
    _Staged,
    memory,
    metered,
)
from tests.the_tree_read_once import parsed

ADMIN = "U0ADMIN"
STAYS = voice.stopped(language=LANG, wrote=True)


# ── finding 1: a Stop after a confirmed act ──────────────────────────────────────────────────────

class _ClosesTheCard(_Module):
    """The board's close, which passes no counted writer; Stop is pressed as it is written."""

    def __init__(self, tmp_path, stopper) -> None:
        super().__init__(tmp_path, "unused", _Staged())
        self.stopper, self.closed = stopper, []

    def close_card(self, number, *, actor, in_favour_of=None, reason=""):
        self.closed.append(number)
        self.stopper.request("ana")
        return WriteResult(ok=True, ref=f"#{number}")


def _a_close_staged(project, *, then: dict | None = None) -> None:
    entry = {"kind": "close", "number": "12", "reason": "feito noutro cartão",
             **({"next": then} if then else {})}
    staging.remember(staging.key_for("C0PROD", ADMIN), entry, project=project, person=ADMIN)


def test_a_stop_after_a_confirmed_close_says_what_was_recorded_stays(tmp_path, memory, metered):  # noqa: F811
    """The Stop is heard at the second question the confirmation stages after the close."""
    project, stopper = _project(), stop.TurnStop()
    _a_close_staged(project, then={"kind": "fact", "fact": "o cartão 9 substitui o 12"})
    module = _ClosesTheCard(tmp_path, stopper)

    said = engine.turn(project, Message(project="books", conversation="C0PROD", room="C0PROD",
                                        speaker=ADMIN, text="sim", id="m2"),
                       module=module, halt=stopper)

    assert module.closed == ["12"], "the close was never carried out: the scene was not set"
    assert [r.text for r in said if r.kind != "receipt"][-1] == STAYS
    assert all("Nada foi registrado" not in r["text"] for r in memory.rows)


# ── the rule: every door a turn writes through ───────────────────────────────────────────────────

def _a_store_that_keeps_what_is_written(monkeypatch) -> list:
    """The deployment's sink, as a list that says each row landed."""
    rows: list = []
    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda *a, **k: SimpleNamespace(record=lambda r: rows.append(r) or True))
    return rows


@pytest.mark.parametrize("door_", ["plans", "cases", "ledger", "answer", "release"])
def test_each_door_a_turn_writes_through_counts_on_the_turn(monkeypatch, tmp_path, door_):
    """Each door alone: a whole turn cannot tell them apart (a request also notes its case)."""
    from beeverforge.memory import messages
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import DECISION, open_loop
    from beeverforge.product import case, plans

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "log"))
    _a_store_that_keeps_what_is_written(monkeypatch)
    project, halt = _project(), stop.TurnStop()
    write = {
        "plans": lambda: plans.record(project, "C0PROD", ["Exportar em PDF"], by=ADMIN),
        "cases": lambda: case.note_turn(project, "C0PROD", ADMIN, "exportar em PDF",
                                        ProductAnswer(ok=True, text="Em que formato?")),
        "ledger": lambda: loop_store.write("books", [open_loop(DECISION, "x", owner="po", ts="t",
                                                               about="C0PROD")]),
        "answer": lambda: messages.answer("books", token="k|f", answer="approve", by=ADMIN),
        "release": lambda: messages.release("books", token="k|f", answer="taken", by=ADMIN),
    }[door_]

    with stop.holding(halt):
        write()

    counted = halt.writes
    assert counted >= 1, f"a write through {door_} is not known to the turn"
    write()
    assert halt.writes == counted, "a write outside the turn was counted on it"


# ── every executor of the confirmation's table ───────────────────────────────────────────────────

def _the_yes_is_theirs(monkeypatch, entry: dict) -> None:
    """Everything before the act passes."""
    monkeypatch.setattr(confirm, "_may_say_yes", lambda *a, **k: "")
    monkeypatch.setattr(confirm, "not_theirs", lambda *a, **k: "")
    monkeypatch.setattr(staging, "consume", lambda *a, **k: dict(entry))
    monkeypatch.setattr("beeverforge.product.case.hook", lambda *a, **k: None)


@pytest.mark.parametrize("kind", [*sorted(confirm._EXECUTORS), "a kind nobody typed"])
@pytest.mark.parametrize("outcome, wrote", [
    (lambda: "feito.", True),
    (lambda: confirm.Refused("o quadro recusou.", refusal="denied"), False),
    (lambda: confirm.NotDone("não comecei."), False),
])
def test_every_executor_of_the_table_is_counted_where_they_all_run(monkeypatch, kind, outcome,
                                                                  wrote):
    """Each kind, and the default: a done act counts, a refused or broken one does not."""
    module = SimpleNamespace()
    _the_yes_is_theirs(monkeypatch, {"kind": kind})
    target = kind if kind in confirm._EXECUTORS else None
    planted = lambda project, entry, *, module, user, lang: outcome()  # noqa: E731
    if target is None:
        monkeypatch.setattr(confirm, "_confirm_draft", planted)
    else:
        monkeypatch.setitem(confirm._EXECUTORS, target, planted)

    confirm.confirm(_project(), key="k", entry={"kind": kind}, module=module, user=ADMIN)

    assert engine._wrote_so_far(module) is wrote


# ── finding 2: a temporary directory per turn ────────────────────────────────────────────────────

def _harness_that_keeps_its_tmpdir(where: Path, *, holds: float) -> str:
    """Writes its `TMPDIR`, holds it `holds` seconds, then says whether it is still there."""
    path = where / "fake-claude"
    path.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, time\n"
        "sys.stdin.read() if not sys.stdin.isatty() else None\n"
        f"out = {str(where / 'said')!r}\n"
        "tmp = os.environ.get('TMPDIR', '')\n"
        "open(out, 'w').write(tmp + '\\n')\n"
        f"time.sleep({holds})\n"
        "open(out, 'a').write('kept' if os.path.isdir(tmp) else 'gone')\n")
    path.chmod(0o755)
    return str(path)


def test_two_turns_on_one_view_keep_their_own_temporary_directory(tmp_path):
    view = tmp_path / "books-view"
    view.mkdir()
    ws = Workspace(path=view, branch="main", base_branch="main")
    long, short = tmp_path / "long", tmp_path / "short"
    long.mkdir()
    short.mkdir()
    first, second = stop.TurnStop(), stop.TurnStop()

    def _ask(harness: str, halt) -> None:
        with live_mod.listening(live_mod.Live(stop=halt.box)):
            ClaudeCodeAdapter().ask(sandbox=_Box(view, harness), workspace=ws, prompt="x",
                                    phase="product_draft")

    running = threading.Thread(target=_ask, args=(_harness_that_keeps_its_tmpdir(
        long, holds=1.5), first), daemon=True)
    running.start()
    deadline = time.monotonic() + 10
    while not (long / "said").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    _ask(_harness_that_keeps_its_tmpdir(short, holds=0.0), second)      # starts and ends meanwhile
    running.join(15)

    theirs, kept = (long / "said").read_text().split()
    mine = (short / "said").read_text().split()[0]
    assert theirs != mine, "two turns were given one temporary directory"
    assert kept == "kept", "the turn that ended first removed the other's temporary directory"
    assert not Path(theirs).exists() and not Path(mine).exists(), "a directory was left behind"


# ── private conversations ────────────────────────────────────────────────────────────────────────

def test_an_admin_does_not_reach_a_turn_in_somebody_elses_private_conversation(monkeypatch):
    """The Done-when line on private conversations: the row refuses the name, and the engine is
    never asked to stop anything."""
    import asyncio

    from beeverforge import actions
    from beeverforge.actions.base import Actor

    called: list = []
    monkeypatch.setattr(door, "stop", lambda *a, **k: called.append(k) or None)
    monkeypatch.setattr("beeverforge.actions.catalog._product_module",
                        lambda project, by=None: (None, _project(), None))
    ana = Actor(id=ADMIN, via="panel", conversation=f"person:{ADMIN}")

    outcome = asyncio.run(actions.perform("product_stop", by=ana, project="books",
                                          thread="person:U0BRUNO"))

    assert not outcome.ok and outcome.code == "denied" and called == []


# ── more of the rule, through the real engine ────────────────────────────────────────────────────

def _handed(module, halt):
    """`module` as `engine.turn` leaves it: handed its turn's stop."""
    engine._the_turn_of(module, halt)
    return module


@pytest.mark.parametrize("how", ["request", "cancel"])
@pytest.mark.parametrize("writes_first", [True, False])
def test_an_act_ended_part_way_is_counted_by_what_it_wrote(monkeypatch, tmp_path, how,
                                                          writes_first):
    """The act is ended at a model call of its own. One that wrote first (the ledger, here) is
    counted by that write; one that asks the model before it writes (a refine, an align) wrote
    nothing, and is not counted as if it had."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import DECISION, open_loop

    monkeypatch.setattr(loop_store, "_sink", lambda: None, raising=False)
    rows: list = []
    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda *a, **k: SimpleNamespace(record=rows.append))
    halt = stop.TurnStop()
    module = SimpleNamespace()

    def _the_act(project, entry, *, module, user, lang):
        if writes_first:
            loop_store.write("books", [open_loop(DECISION, "x", owner="po", ts="t", about="C0")])
        getattr(halt, how)("ana")
        stop.checkpoint()          # the model call the act makes next
        return "never said"

    _the_yes_is_theirs(monkeypatch, {"kind": "close", "number": "12"})
    monkeypatch.setitem(confirm._EXECUTORS, "close", _the_act)

    with stop.holding(halt), pytest.raises((stop.TurnStopped, stop.TurnCancelled)):
        confirm.confirm(_project(), key="k", entry={"kind": "close", "number": "12"},
                        module=module, user=ADMIN)
    assert engine._wrote_so_far(_handed(module, halt)) is writes_first
    assert len(rows) == int(writes_first)


def _executors_run_elsewhere(files: dict[str, ast.AST], home: ast.AST) -> list[str]:
    """Where an executor of the table (or the table) is named outside the one place it is run:
    any file but the confirmation's (an import under another name included), and inside the
    confirmation any function but `confirm` or another executor."""
    executors = {getattr(fn, "__name__", "") for fn in confirm._EXECUTORS.values()}
    executors |= {"_confirm_draft", "_EXECUTORS"}
    found = []
    for path, tree in files.items():
        for node in ast.walk(tree):
            name = node.id if isinstance(node, ast.Name) else getattr(node, "attr", None)
            if isinstance(node, (ast.Name, ast.Attribute)) and name in executors:
                found.append(f"{path}:{node.lineno} {name}")
            if isinstance(node, ast.ImportFrom):    # `import _confirm_close as close` too
                found += [f"{path}:{node.lineno} imports {a.name}"
                          for a in node.names if a.name in executors]
    for node in home.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_EXECUTORS" for t in node.targets):
            continue
        if isinstance(node, ast.FunctionDef) and (node.name in executors or node.name == "confirm"):
            continue
        found += [f"confirm.py: {getattr(node, 'name', type(node).__name__)} names {n.id}"
                  for n in ast.walk(node)
                  if isinstance(n, ast.Name) and n.id in executors - {"_EXECUTORS"}]
    readers = [fn for fn in ast.walk(home) if isinstance(fn, ast.FunctionDef)
               and any(isinstance(n, ast.Name) and n.id == "_EXECUTORS" for n in ast.walk(fn))]
    # THE TABLE IS READ WHERE ITS EXECUTORS RUN: the confirmation, and the batch of decisions,
    # which runs one executor per card itself — and each of them counts what the executors wrote
    if sorted(fn.name for fn in readers) != sorted(_RUN_THE_TABLE):
        found.append(f"confirm.py: the table is read by {sorted(fn.name for fn in readers)}")
    found += [f"confirm.py: {fn.name} runs the table and counts no write" for fn in readers
              if not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                         and n.func.id == "wrote" for n in ast.walk(fn))]
    return found


#: The functions that run the table's executors, each counting what they wrote (`confirm.wrote`).
_RUN_THE_TABLE = ("confirm", "_confirm_batch", "_confirm_together")


@pytest.mark.whole_tree
def test_no_executor_of_the_table_is_run_anywhere_but_where_it_is_counted():
    """THE ONE PLACE HOLDS ONLY WHILE IT IS THE ONLY PLACE."""
    root = Path(__file__).resolve().parent.parent
    home = root / "beeverforge" / "product" / "confirm.py"
    files = {str(path.relative_to(root)): parsed(path)
             for path in sorted((root / "beeverforge").rglob("*.py")) if path != home}
    assert _executors_run_elsewhere(files, parsed(home)) == []


@pytest.mark.parametrize("planted", [
    "from beeverforge.product.confirm import _confirm_close as close\n"
    "def go(*a, **k):\n    return close(*a, **k)\n",
    "from beeverforge.product import confirm\n"
    "def go(*a, **k):\n    return confirm._confirm_close(*a, **k)\n",
])
def test_the_guard_finds_an_executor_run_from_another_file(planted):
    home = parsed(Path(confirm.__file__))
    assert _executors_run_elsewhere({"beeverforge/x.py": ast.parse(planted)}, home)


def test_the_guard_finds_an_executor_run_from_another_function_of_the_confirmation():
    home = ast.parse(Path(confirm.__file__).read_text(encoding="utf-8") + (
        "\n\ndef _close_now(*a, **k):\n    return _confirm_close(*a, **k)\n"))
    assert _executors_run_elsewhere({}, home) == [
        "confirm.py: _close_now names _confirm_close"]


@pytest.mark.parametrize("reader", _RUN_THE_TABLE)
def test_the_guard_finds_a_place_that_runs_the_table_and_counts_nothing(reader):
    """The batch of decisions runs the table's executors itself; its count is walked as the
    confirmation's is."""
    home = copy.deepcopy(parsed(Path(confirm.__file__)))   # its own copy, to change
    for fn in ast.walk(home):
        if isinstance(fn, ast.FunctionDef) and fn.name == reader:
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id == "wrote"):
                    node.func.id = "_not_counted"
    assert _executors_run_elsewhere({}, home) == [
        f"confirm.py: {reader} runs the table and counts no write"]


def test_the_decisions_a_turn_asks_and_closes_are_writes_of_the_turn(monkeypatch):
    """Through the ledger's door: asked, answered, and a reply that closes nothing."""
    from beeverforge.memory import store as loop_store
    from beeverforge.product.module import ProductModule

    ledger: list = []
    monkeypatch.setattr(loop_store, "read", lambda name: list(ledger))
    real = loop_store.write
    monkeypatch.setattr(loop_store, "write", lambda name, rows, **k: ledger.extend(rows) or real(
        name, rows, sink=SimpleNamespace(record=lambda r: True)))
    module = ProductModule.__new__(ProductModule)
    module.project = _project()
    halt = stop.TurnStop()

    with stop.holding(halt):
        asked = module.record_decisions(["Qual o formato da página?"], channel="C0PROD",
                                        conversation="C0PROD", person=ADMIN)
        after_asking = halt.writes
        answered = module.close_decisions_answered(channel="C0PROD", conversation="C0PROD",
                                                   person=ADMIN)
        after_answering = halt.writes
        nothing = module.close_decisions_answered(channel="C0PROD", conversation="C0PROD",
                                                  person=ADMIN)

    assert (asked, answered, nothing) == (1, 1, 0)
    assert after_asking == 1 and after_answering == 2 and halt.writes == 2

def test_a_jobs_stop_keeps_the_jobs_directory_and_a_lent_one_has_its_own(tmp_path):
    ws = Workspace(path=tmp_path / "job", branch="main", base_branch="main")
    lent = stop.TurnStop().box

    assert tmpdir_of(ws, Stop()) == job_tmpdir(ws), "a job's commands moved directory"
    assert lent.lent and tmpdir_of(ws, lent) != job_tmpdir(ws)
    assert lent.mark in tmpdir_of(ws, lent).name


class _StopsAsItAnswers:
    """A model call that completes as the person presses Stop: `_ask`'s checkpoint after it
    raises, as it does for a real refine or draft."""

    name = "claude_code"

    def __init__(self, stopper) -> None:
        self.stopper, self.asked = stopper, []

    def ask(self, *, sandbox, workspace, prompt, phase):
        from beeverforge.contracts import AgentRunResult

        self.asked.append(phase)
        self.stopper.request("ana")
        return AgentRunResult(ok=True, model="m", harness="claude_code", summary="{}",
                              raw_output="")


class _LaysOutAPlanThenDrafts(_Module):
    """The role answers with a plan and a request; the draft that follows is a model call."""

    def __init__(self, tmp_path, stopper) -> None:
        self.agent = _StopsAsItAnswers(stopper)
        super().__init__(tmp_path, "unused", _Staged(), agent=self.agent)

    def answer(self, question, **_kw):
        return ProductAnswer(ok=True, text="Vou fazer em três partes.", is_request=True,
                             plan=["Exportar em PDF", "Exportar em CSV", "Enviar por e-mail"])

    def draft(self, request, *, asked_by=""):
        self.role._ask(None, None, "draft it", "product_draft")
        return ProductAnswer(ok=False, error="never")


def test_a_stop_after_the_turn_recorded_a_plan_says_what_was_recorded_stays(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    from beeverforge.product import case, plans

    # THE PLAN ALONE: the intake's case note, which a request also writes, is left out
    monkeypatch.setattr(case, "note_turn", lambda *a, **k: None)
    project, stopper = _project(), stop.TurnStop()
    module = _LaysOutAPlanThenDrafts(tmp_path, stopper)

    said = engine.turn(project, Message(project="books", conversation="C0PROD", room="C0PROD",
                                        speaker=ADMIN, text="quero exportar o relatório", id="m3"),
                       module=module, halt=stopper)

    assert module.agent.asked == ["product_draft"]
    assert len(plans.current(project, "C0PROD").items) == 3, "the plan was not recorded"
    assert [r.text for r in said if r.kind != "receipt"][-1] == STAYS


class _AnswersAfterTheNo(_Module):
    def __init__(self, tmp_path, stopper) -> None:
        self.agent = _StopsAsItAnswers(stopper)
        super().__init__(tmp_path, "unused", _Staged(), agent=self.agent)

    def answer(self, question, **_kw):
        self.role._ask(None, None, "answer", "product_answer")
        return ProductAnswer(ok=True, text="never")


def test_a_stop_after_a_no_that_recorded_the_refusal_says_what_was_recorded_stays(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    from beeverforge.product.role import RequirementDraft

    _a_store_that_keeps_what_is_written(monkeypatch)
    project, stopper = _project(), stop.TurnStop()
    draft = RequirementDraft(title="Exportar PDF", why="x", must_be_true=["exporta"])
    staging.remember(staging.key_for("C0PROD", ADMIN),
                     {"answer": ProductAnswer(ok=True, draft=draft), "asked_by": ADMIN},
                     project=project, person=ADMIN)
    module = _AnswersAfterTheNo(tmp_path, stopper)

    said = engine.turn(project, Message(project="books", conversation="C0PROD", room="C0PROD",
                                        speaker=ADMIN, text="não", id="m4"),
                       module=module, halt=stopper)

    assert module.agent.asked == ["product_answer"], "the no was not followed by the answer"
    assert [r.text for r in said if r.kind != "receipt"][-1] == STAYS


class _RefinesWithAModelFirst(_Module):
    """`ProductModule.refine`'s order: the model writes the criteria, and only then the card."""

    def __init__(self, tmp_path, stopper) -> None:
        self.agent = _StopsAsItAnswers(stopper)
        super().__init__(tmp_path, "unused", _Staged(), agent=self.agent)
        self.written: list = []

    def refine(self, number, *, actor, tracker=None):
        self.role._ask(None, None, "criteria for the card", "product_refine")
        self.written.append(number)
        return WriteResult(ok=True, ref=f"#{number}")


def test_a_stop_inside_an_act_before_its_write_counts_only_the_yes_it_recorded(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    """The act was ended before it wrote: nothing of the act is counted, and the line says what
    was recorded stays because the person's yes was — its durable answer was written when the
    yes was taken."""
    from beeverforge.memory import messages

    rows = _a_store_that_keeps_what_is_written(monkeypatch)
    project, stopper = _project(), stop.TurnStop()
    staging.remember(staging.key_for("C0PROD", ADMIN), {"kind": "refine", "number": "7"},
                     project=project, person=ADMIN)
    module = _RefinesWithAModelFirst(tmp_path, stopper)

    said = engine.turn(project, Message(project="books", conversation="C0PROD", room="C0PROD",
                                        speaker=ADMIN, text="sim", id="m2"),
                       module=module, halt=stopper)

    assert module.agent.asked == ["product_refine"] and module.written == []
    assert "approve" in [r.extra.get("answer") for r in rows if r.kind == messages.MESSAGE_KIND], (
        "the yes was taken and not recorded")
    assert [r.text for r in said if r.kind != "receipt"][-1] == STAYS


class _BusyAsStopIsPressed(_Module):
    """The product's semaphore stays busy; the person, seeing "writing" for a long time, presses
    Stop meanwhile, and the write is refused."""

    def __init__(self, tmp_path, stopper) -> None:
        super().__init__(tmp_path, "unused", _Staged())
        self.stopper = stopper

    def note_fact(self, *, term, body, said_by, where="", **_kw):
        self.__dict__.setdefault("_write_outcomes", []).append("refused")
        self.stopper.request("ana")
        return WriteResult(ok=False, detail="o produto está ocupado; tente de novo")


def test_a_yes_refused_for_contention_is_not_lost_to_a_stop_pressed_meanwhile(
        tmp_path, memory, metered):  # noqa: F811
    project, stopper = _project(), stop.TurnStop()
    staging.remember(staging.key_for("C0PROD", ADMIN), {"kind": "fact", "term": "PDF",
                                                         "body": "é o formato"},
                     project=project, person=ADMIN)
    module = _BusyAsStopIsPressed(tmp_path, stopper)

    engine.turn(project, Message(project="books", conversation="C0PROD", room="C0PROD",
                                 speaker=ADMIN, text="sim", id="m5"),
                module=module, halt=stopper)

    waiting = staging.find_waiting("C0PROD", "C0PROD", project=project, person=ADMIN)[1]
    assert waiting is not None and waiting.get("kind") == "fact", "the yes was lost"


def test_a_write_the_semaphore_refused_is_not_counted_and_one_the_writer_ran_is(monkeypatch,
                                                                               tmp_path):
    """A write the product's semaphore did not let run wrote nothing. One the writer ran is
    counted whatever it returned: `ok=False` can follow a branch pushed and a number minted."""
    from beeverforge.product import semaphore
    from beeverforge.product.module import ProductModule

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "log"))
    halt = stop.TurnStop()
    refused, ran = ProductModule.__new__(ProductModule), ProductModule.__new__(ProductModule)
    real = semaphore.check_and_write

    def _busy(*_a, **_k):
        raise semaphore.Busy("books", 0.1)

    monkeypatch.setattr(semaphore, "check_and_write", _busy)
    with stop.holding(halt):
        refused._checked_write(act="a requirement", kind="requirement", text="x", seen=None,
                               write=lambda: WriteResult(ok=True), found=lambda item: None)
    assert vars(refused)["_write_outcomes"] == ["refused"] and halt.writes == 0
    monkeypatch.setattr(semaphore, "check_and_write", real)
    with stop.holding(halt):
        ran._checked_write(act="a requirement", kind="requirement", text="y", seen=None,
                           write=lambda: WriteResult(ok=False, detail="no pull request"),
                           found=lambda item: None)
    assert halt.writes == 1 and engine._wrote_so_far(_handed(ran, halt))


def test_a_retried_turn_stopped_while_it_waits_for_its_slot_does_not_say_nothing_was_recorded(
        monkeypatch):
    """The slot wait is before the engine: the retry's word reaches the stopped line there too."""
    import contextlib
    import threading

    from beeverforge.memory import transcript
    from beeverforge.product import cap
    from beeverforge.runtime.temporal import activities as acts

    class _Full:
        @contextlib.contextmanager
        def hold(self, product, *, abandoned=None):
            until = time.monotonic() + 4
            while not abandoned.is_set():
                assert time.monotonic() < until, "the stop did not release the wait"
                time.sleep(0.01)
            raise cap.Abandoned("full")
            yield

    monkeypatch.setattr(cap, "ceiling", lambda: _Full())
    monkeypatch.setattr(transcript, "record", lambda project, **k: "ts")
    halt = stop.TurnStop()
    threading.Timer(0.2, halt.request, args=("ana",)).start()
    inp = acts.TurnInput(product="p", project="books", conversation="sala", room="sala",
                         speaker=ADMIN, text="oi", id="m1", ids=["m1"], language=LANG)

    said = acts._conversation_turn(_project(), inp, abandoned=threading.Event(), halt=halt,
                                   again=True)

    assert [r.text for r in said] == [STAYS]


def test_a_card_moved_through_the_card_door_and_a_knowledge_request_count_on_the_turn(
        monkeypatch, tmp_path):
    """Two doors outside the product's record, called for real: the card door (`lifecycle.card.
    transition`, a move applied — an impediment closed in a turn goes through it) and the
    knowledge inbox (a question for the pipeline)."""
    from beeverforge.knowledge import requests
    from beeverforge.lifecycle import card as card_door
    from beeverforge.lifecycle.ports import Seen
    from beeverforge.lifecycle.table import CardEvent, State
    from beeverforge.observability import board_publication

    class Ports:
        name = "demo"

        def publish_board(self) -> None:
            pass

        def sink(self):
            return None

        def seen(self, card):
            return Seen(state=State.BACKLOG, open=True)

        def asked_in(self, card):
            return ""

        def column(self, *a, **k):
            return "ok"

        place = forget = loops = tell = comment = close = column

    halt = stop.TurnStop()
    with stop.holding(halt):
        moved = card_door.transition(SimpleNamespace(language=None, name="demo"), "#1",
                                     CardEvent.PROMOTED, by=ADMIN, ports=Ports())
        board_publication.drain()
        after_the_move = halt.writes
        requests._write(tmp_path / "inbox.json", {"r": {"last": "t"}})

    assert not moved.refused and after_the_move == 1
    assert halt.writes == 2


class _AnswersWithAModel(_Module):
    def __init__(self, tmp_path, stopper) -> None:
        self.agent = _StopsAsItAnswers(stopper)
        super().__init__(tmp_path, "unused", _Staged(), agent=self.agent)

    def answer(self, question, **_kw):
        self.role._ask(None, None, "answer", "product_answer")
        return ProductAnswer(ok=True, text="never")


def test_a_stop_after_a_held_question_was_declined_says_what_was_recorded_stays(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    """Through the real message store: a card held on a question, a "no" that releases it, and a
    Stop at the answer that follows."""
    from beeverforge.memory import messages
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
    from beeverforge.product import cards
    from beeverforge.product.waiting import question_token

    sink = SqliteMetricsSink(str(tmp_path / "m.db"))
    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda *a, **k: sink)
    monkeypatch.setattr("beeverforge.api.metrics_view._configured_sink", lambda *a, **k: sink)
    project, stopper = _project(), stop.TurnStop()
    key = staging.key_for("C0PROD", ADMIN)
    cards.hold_question(key, cards.Composed(draft=cards.CardDraft(title="Exportar PDF"),
                                            ask="Em que tela?"),
                        "exportar em pdf", project=project, conversation="C0PROD")
    module = _AnswersWithAModel(tmp_path, stopper)

    said = engine.turn(project, Message(project="books", conversation="C0PROD", room="C0PROD",
                                        speaker=ADMIN, text="não", id="m6"),
                       module=module, halt=stopper)

    closed = [c for m, c in messages.held("books") if m.token == question_token(key)]
    assert closed[-1] is not None, "the question was not released: the scene was not set"
    assert module.agent.asked == ["product_answer"]
    assert [r.text for r in said if r.kind != "receipt"][-1] == STAYS


def test_a_row_the_store_refused_is_not_counted(monkeypatch):
    from beeverforge.memory import messages
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import DECISION, open_loop

    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda *a, **k: SimpleNamespace(record=lambda r: False))
    halt = stop.TurnStop()
    with stop.holding(halt):
        loop_store.write("books", [open_loop(DECISION, "x", owner="po", ts="t", about="C0")])
        messages.answer("books", token="k|f", answer="approve", by=ADMIN)
    assert halt.writes == 0


def test_a_retried_turn_never_says_nothing_was_recorded(tmp_path, memory, metered):  # noqa: F811
    """The attempt that died may have written, and what it wrote is not known to this one."""
    stopper = stop.TurnStop()
    module = _AnswersWithAModel(tmp_path, stopper)

    said = engine.turn(_project(), Message(project="books", conversation="C0PROD", room="C0PROD",
                                           speaker=ADMIN, text="e o PDF?", id="m7"),
                       module=module, halt=stopper, again=True)

    assert [r.text for r in said if r.kind != "receipt"][-1] == STAYS
