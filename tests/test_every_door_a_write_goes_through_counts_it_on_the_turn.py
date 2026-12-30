"""Every door a write goes through counts it on the running turn, and a guard walks the tree's
doors so a new one cannot forget (#1016).

A write the turn makes is one count on the turn's stop (`stop.wrote`), raised by the door the write
goes through, whoever asked for it: the line a stopped turn says reads it, and says "what was
already recorded stays" whenever it is not zero. #1066 counts the product's record, the ledger,
the message store, the plans, the cases, the card door, the knowledge inbox and the confirmation's
acts. This tree writes through more doors, and each counts here:

  * the design records a card delivers, filed into the context repository
    (`activities._file_the_documents`), and `records move`: the records written into the context
    repository (`move_records.apply`) and the card for the code repository's half
    (`records_card.file`);
  * the door before the lane (`runtime/ready.py`): its verdicts, its counters, the operators it
    tells, and the cards its split makes (`activities._do_split`);
  * an impediment's card (`ops/impediment.py`), which a turn opens when one of its steps breaks;
  * the Tech Lead's account of a card (`techlead/tried.py`): the row its loop writes when a
    notice a turn raises goes through it;
  * the proofs written on a card (`criterion_kinds.written_on_the_card`), through the card door.

A door that wrote nothing NEW (a filing found there already, a card found by its title, a counter
counted already, a sentence told already) counts nothing.

THE GUARD reads the code: a function that holds the product's semaphore, writes the keyed store
(`record_if_absent`) or creates a card is a door that counts, writes only inside what it hands a
door, or is named below with the reason no product turn reaches it."""

from __future__ import annotations

import ast
import copy
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.contracts.run import DeliveredDocument
from beeverforge.product import stop
from beeverforge.runtime import ready
from tests.a_product_with_its_context import a_project
from tests.test_a_document_card_is_delivered_into_the_context_repository import (  # noqa: F401
    NEW_RECORD,
    RECORD_TEXT,
    git_bed,
    served,
)
from tests.test_beeverforge_records_move_takes_the_design_records_to_the_context import (  # noqa: F401
    _git,
    product,
)
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "beeverforge"


def _counted(write):
    """`(how many writes `write` counted on a turn's stop, what it returned)`."""
    halt = stop.TurnStop()
    with stop.holding(halt):
        out = write()
    return halt.writes, out


# ── the design records a card delivers ───────────────────────────────────────────────────────────

def test_the_documents_a_card_delivers_count_when_filed_and_not_when_already_there(
        served, tmp_path, monkeypatch):  # noqa: F811 — the bed's
    """Through the real filing and a real context repository: the first filing commits and
    counts; the same documents again commit nothing and count nothing; a project with no context
    repository files nothing."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import FileDocumentsInput

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", **_k: str(served))
    monkeypatch.setattr("beeverforge.product.documents.ingest.ingest", lambda *a, **k: None)
    inp = FileDocumentsInput(project="shop", issue="31", title="Keep a week of price history",
                             documents=[DeliveredDocument(path=NEW_RECORD, text=RECORD_TEXT)])
    project = a_project(tmp_path, docs_repo="acme/shop-context")

    first, filed = _counted(lambda: acts._file_the_documents(project, inp))
    again, refiled = _counted(lambda: acts._file_the_documents(project, inp))
    nowhere, refused = _counted(lambda: acts._file_the_documents(
        a_project(tmp_path, docs_repo=""), inp))

    assert filed.ok and not filed.existed and first == 1, filed.detail
    assert refiled.ok and refiled.existed and again == 0, "a filing that wrote nothing counted"
    assert not refused.ok and nowhere == 0


# ── records move ─────────────────────────────────────────────────────────────────────────────────

def _plan(built):
    """The plan, read from fresh clones of both remotes, and the code clone it was read from."""
    from beeverforge.onboarding import move_records
    from beeverforge.registry import ProjectRegistry

    where = Path(tempfile.mkdtemp(prefix="plan-", dir=built.db.parent))
    code, context = where / "code", where / "context"
    _git(where, "clone", "-q", str(built.remotes["acme/api"]), str(code))
    _git(where, "clone", "-q", str(built.remotes["acme/docs"]), str(context))
    try:
        return move_records.plan(ProjectRegistry().get("acme-api"), code=code, context=context,
                                 code_repo="acme/api", context_repo="acme/docs"), code
    finally:
        shutil.rmtree(context, ignore_errors=True)


def test_records_move_counts_the_records_it_wrote_into_the_context_and_not_a_rerun(
        product, monkeypatch):  # noqa: F811 — the bed's
    """The context repository's half alone: the card for the code's half is counted by its own
    door (the next test), so it is stood in for here."""
    from beeverforge.adapters.board.local import LocalBoard
    from beeverforge.onboarding import move_records, records_card
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setattr(records_card, "file", lambda project, found, **_k: records_card.Filed(
        ok=True, ref="#1", existed=True))
    built = product()
    docs = built.remotes["acme/docs"]

    def _apply():
        found, code = _plan(built)
        return move_records.apply(ProjectRegistry().get("acme-api"), found, code=code,
                                  context_url=str(docs), context_base="main",
                                  tracker=built.tracker(), board=LocalBoard(built.tracker()))

    first, moved = _counted(_apply)
    head = _git(docs, "rev-parse", "main").strip()
    again, rerun = _counted(_apply)

    assert moved.ok and moved.wrote_the_context and first == 1, moved
    assert rerun.ok and not rerun.wrote_the_context and again == 0, rerun
    assert _git(docs, "rev-parse", "main").strip() == head


def test_records_move_counts_the_card_it_files_for_the_code_and_not_one_filed_already(
        product, monkeypatch):  # noqa: F811 — the bed's
    """The card alone: its placement goes through the card door, which counts what it moves, so
    it is stood in for here."""
    from beeverforge.onboarding import records_card
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setattr(records_card, "_placed", lambda *_a, **_k: "")
    built = product()
    found, _code = _plan(built)
    project = ProjectRegistry().get("acme-api")

    def _file():
        return records_card.file(project, found, context_commit="c0ffee", tracker=built.tracker(),
                                 board=None)

    first, filed = _counted(_file)
    again, named = _counted(_file)

    assert filed.ok and not filed.existed and first == 1, filed
    assert named.ok and named.existed and named.ref == filed.ref and again == 0, named
    assert len(built.cards()) == 1


# ── the door before the lane ─────────────────────────────────────────────────────────────────────

PROJECT = SimpleNamespace(name="acme", language="en")


@pytest.fixture
def keyed(tmp_path, monkeypatch):
    """The deployment's keyed store, a file of its own; nothing this process remembers."""
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setattr(ready, "_LATEST", {})
    monkeypatch.setattr(ready, "_TOLD", {})


def test_the_door_before_the_lane_counts_a_verdict_the_store_took_and_not_one_it_refused(
        keyed, monkeypatch):
    verdict = ready.Verdict(card="#7", digest="d1", ready=False, kind=ready.CONTRACT,
                            said="what it lacks")

    took, recorded = _counted(lambda: ready.record(PROJECT, verdict))
    assert recorded and took == 1
    assert ready.latest(PROJECT, "#7") is not None, "the scene was not set: nothing recorded"

    monkeypatch.setattr(ready, "_sink", lambda: SimpleNamespace(
        record_if_absent=lambda row, **_k: False))
    refused, kept = _counted(lambda: ready.record(PROJECT, verdict))
    assert not kept and refused == 0


def test_the_door_before_the_lane_counts_each_counter_once(keyed):
    first, counted = _counted(lambda: ready.count(PROJECT, "#7", ready.HELD, once="d1",
                                                  facts={"cause": "content"}))
    again, recounted = _counted(lambda: ready.count(PROJECT, "#7", ready.HELD, once="d1",
                                                    facts={"cause": "content"}))

    assert counted and first == 1
    assert not recounted and again == 0, "a counter counted already was counted on the turn"


def test_the_door_before_the_lane_counts_the_operators_it_told_on_a_channel(keyed, monkeypatch):
    told: list = []
    monkeypatch.setattr("beeverforge.factory.notifier_for_project",
                        lambda project, *_a, **_k: SimpleNamespace(
                            notify=lambda **kw: told.append(kw)))
    sentence = "the rehearsal of #7 could not run three times"

    first, said = _counted(lambda: ready.tell_the_operators(PROJECT, "#7", sentence))
    again, resaid = _counted(lambda: ready.tell_the_operators(PROJECT, "#7", sentence))

    def _no_channel(*_a, **_k):
        raise RuntimeError("no channel is configured")

    monkeypatch.setattr("beeverforge.factory.notifier_for_project", _no_channel)
    unheard, reached = _counted(lambda: ready.tell_the_operators(PROJECT, "#8", sentence))

    assert said and first == 1 and len(told) == 1
    assert not resaid and again == 0, "a sentence told already was counted again"
    assert not reached and unheard == 0, "a channel that took nothing was counted"


@pytest.fixture
def split_board(tmp_path, monkeypatch):
    """One project on the local row, as `test_a_card_the_sizer_splits_keeps_what_its_author_
    wrote.py` sets it, with the card door stood in for: the parent's close and each child's place
    go through it, and it counts what it moves on its own."""
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.runtime.temporal import activities as acts

    tracker = LocalTracker("acme", db_path=tmp_path / "board.db")
    monkeypatch.setattr(acts, "_tracker_for", lambda project, *_a, **_k: tracker)
    monkeypatch.setattr(acts.ProjectRegistry, "get",
                        lambda self, name: SimpleNamespace(name="acme", language="en"))
    monkeypatch.setattr("beeverforge.loader.load_manifest",
                        lambda project, *_a, **_k: SimpleNamespace(split_to_todo=False))
    monkeypatch.setattr(acts, "_file_the_child", lambda *_a, **_k: True)
    monkeypatch.setattr("beeverforge.lifecycle.transition", lambda *_a, **_k: SimpleNamespace(
        refused="", outcome=lambda _effect: "closed"))
    return tracker


CHILDREN = [{"title": "the north beds", "objective": "the north beds",
             "criteria": ["the north beds are planted"]},
            {"title": "the door beds", "objective": "the door beds",
             "criteria": ["the door beds are planted"]}]


def test_the_cards_a_split_at_the_door_makes_count_and_one_it_finds_does_not(split_board):
    """The first child exists already, by its title (a split a pass stopped mid-way): it is
    found, and only the second is created."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import SplitInput

    parent = split_board.create_ticket(title="Plan 79 — The herb garden",
                                       body="## Objective\nPlant it.\n")
    split_board.create_ticket(title=acts._child_title("Plan 79 — The herb garden", 0, parent),
                              body="## Objective\nthe north beds\n")

    made, said = _counted(lambda: acts._do_split(SplitInput(
        project="acme", issue=parent.lstrip("#"), reasons="two gardens in one card",
        children=CHILDREN)))

    assert said.startswith("split into"), said
    assert made == 1, "the card the split found was counted, or the one it made was not"


# ── an impediment a turn opens ───────────────────────────────────────────────────────────────────

class _Board:
    """The tracker the impediment is filed through: titles in, refs out."""

    def __init__(self) -> None:
        self.tickets: dict[str, str] = {}

    def find_ticket(self, *, title, **_k):
        return self.tickets.get(title)

    def create_ticket(self, *, title, body, **_k):
        self.tickets[title] = str(100 + len(self.tickets))
        return self.tickets[title]

    def get_ticket(self, ref, **_k):
        return SimpleNamespace(id=ref, state="open")

    def add_label(self, *_a, **_k):
        return None

    def set_assignees(self, *_a, **_k):
        return None


def test_an_impediment_a_turn_opens_counts_its_card_and_one_open_already_does_not(monkeypatch):
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.ops import impediment

    monkeypatch.setattr(impediment, "_LAST", {})
    monkeypatch.setattr(impediment, "_FILED", {})
    monkeypatch.setattr(impediment, "_born_in_the_queue", lambda *_a, **_k: "")
    project = Project(name="reservas-web", repo_path="/tmp/reservas-web", language="en",
                      tracker=ProviderRef(kind="local", repo="reservas-web"))
    board, cause = _Board(), sorted(impediment._TITLES)[0]

    opened, ref = _counted(lambda: impediment.report(project, cause, "the observed line",
                                                     tracker=board))
    again, same = _counted(lambda: impediment.report(project, cause, "again", tracker=board,
                                                     recheck=True))

    assert ref and opened == 1
    assert same == ref and again == 0, "an impediment open already was counted again"


# ── the proofs written on a card ─────────────────────────────────────────────────────────────────

def test_the_proofs_written_on_a_card_count_through_the_card_door(tmp_path, monkeypatch):
    """Through the real start check's writer and the real card door, on the local row: the proof
    nobody named is decided and written, and the turn knows it. Written again, nothing is left to
    write, and nothing is counted."""
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product import criterion_kinds

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    tracker = LocalTracker("acme", db_path=tmp_path / "board.db")
    ref = tracker.create_ticket(title="Export the report", body=(
        "## Objective\nExport it.\n\n## Acceptance criteria\n- the report is exported as a PDF\n"))
    project = Project(name="acme", repo_path=str(tmp_path / "acme"), language="en",
                      tracker=ProviderRef(kind="local", repo="acme"))

    first, written = _counted(lambda: criterion_kinds.written_on_the_card(project, ref,
                                                                          tracker=tracker))
    again, rewritten = _counted(lambda: criterion_kinds.written_on_the_card(project, ref,
                                                                            tracker=tracker))

    assert written and "proves_with" in (tracker.get_ticket(ref).raw or ""), written
    assert first >= 1, "the proofs written on the card are not known to the turn"
    assert rewritten == [] and again == 0


# ── the Tech Lead's account of a card ────────────────────────────────────────────────────────────

def test_the_tech_leads_account_counts_a_row_the_store_took_and_not_one_it_held_already(keyed):
    from beeverforge.techlead import tried

    ledger = tried.StoreLedger()
    row = tried.Try(card="7", stop="s1", at="2026-01-05T10:00:00+00:00", play="check_delivery",
                    mode="shadow", result=tried.WOULD)

    took, kept = _counted(lambda: ledger.add("acme", row))
    assert kept and took == 1
    assert ledger.tries("acme", "7") == [row], "the scene was not set: nothing recorded"

    again, kept_again = _counted(lambda: ledger.add("acme", row))
    assert not kept_again and again == 0, "a row the store held already was counted on the turn"


# ── the guard: every write of the tree goes through a door that counts it ────────────────────────

#: EVERY DOOR A WRITE GOES THROUGH, and what it writes. Each counts it on the running turn
#: (`stop.wrote`, `<a turn's stop>.wrote`) in its own body, or through a function of its own module
#: that does (`confirm.wrote`, `notice._wrote`).
DOORS = {
    ("product/module.py", "_checked_write"): "the product's record: each write its semaphore ran",
    ("memory/store.py", "write"): "the ledger",
    ("memory/messages.py", "write"): "the message store",
    ("product/case.py", "_save"): "the cases",
    ("lifecycle/card.py", "transition"): "the card door: a move, its record, the proofs on it",
    ("knowledge/requests.py", "_write"): "the knowledge inbox",
    ("product/confirm.py", "confirm"): "an act of the confirmation's table",
    ("product/confirm.py", "_confirm_batch"): "each card a batch of decisions wrote",
    ("ops/notice.py", "_on_the_channel"): "the operators' notice, on the project's channel",
    ("ops/notice.py", "_on_the_card"): "the operators' notice, on the card",
    ("runtime/temporal/activities.py", "_file_the_documents"):
        "the documents a card delivers (its design records), filed in the context repository",
    ("onboarding/move_records.py", "apply"): "records move: the records in the context repository",
    ("onboarding/records_card.py", "file"): "records move: the card for the code repository",
    ("runtime/ready.py", "record"): "the door before the lane: its verdict",
    ("runtime/ready.py", "count"): "the door before the lane: its counters",
    ("runtime/ready.py", "tell_the_operators"): "the door before the lane: the operators told",
    ("runtime/temporal/activities.py", "_do_split"): "the door before the lane: a split's cards",
    ("ops/impediment.py", "_report"): "an impediment's card, which a turn opens when a step breaks",
    ("techlead/tried.py", "add"):
        "the Tech Lead's account of a card: a row of what its loop tried, when a turn's notice "
        "goes through the loop",
}

#: WHAT WRITES AND IS NO PRODUCT TURN'S, each with why. The list cannot outlive its code: a
#: function named here that no longer writes is reported.
NOT_A_TURNS = {
    ("testing/vendors.py", "card"): "a card of the board a test made for itself",
    ("product/module.py", "forget_the_distillates_of"):
        "the round that writes the conversations' summaries takes out those of a deleted one "
        "(`sessions.take_summaries_out`): no message started it and no person waits on it",
    ("product/semaphore.py", "check_and_write"):
        "the product record's door is its one caller, `ProductModule._checked_write`, which "
        "counts what the semaphore let run",
    ("product/semaphore.py", "stage"): "staging is not a write: a proposal is asked about",
    ("product/forget.py", "_context"): "an operator's deletion (`beeverforge forget`)",
    ("product/before_code.py", "_list_in_context"):
        "a repository registered into its product, by an operator's row",
    ("knowledge/pipeline.py", "publish_dir"):
        "derived knowledge (the module map, the system layer), published by the pipeline's run; a "
        "turn's question for the pipeline is counted at its inbox (`knowledge/requests.py::_write`)",
    ("knowledge/system/refresh.py", "refresh_system"): "the system layer, on the knowledge clock",
    ("ops/modes.py", "remember"):
        "who set how a project runs, put down by the administrator's rows alone: no role's tool "
        "and no play calls one",
    ("lifecycle/record.py", "write"):
        "the card's record, written by the card door alone, which counts the move",
    ("lifecycle/record.py", "write_outcome"):
        "an effect's outcome, written by the card door (which counts the move) and by its hourly "
        "sweep (`executor.converge`)",
    ("lifecycle/record.py", "write_event"):
        "a project-level event (`pickup_off`, `pickup_on`, `paused`, `resumed`), written by the "
        "operator's `enable` row or the poller's budget tick, neither of them a product turn",
    ("observability/job_record.py", "record_job_ending"): "a job's ending, sealed by its run",
    ("observability/job_record.py", "record_conflicts"):
        "a conflict with the base, recorded by the driver that ran the job",
    ("observability/job_record.py", "record_gate_runs"):
        "the runs of a job's checks, recorded by the driver that ran the job",
    ("runtime/unanswered.py", "_documents_on_a_branch"):
        "what a job had written when it ended with nobody's answer, put on a branch by its own run "
        "or by the hourly round",
    ("runtime/escapes.py", "count"): "an escape, counted where a job's merge is decided",
    ("runtime/forge_reds.py", "count"):
        "a red forge build, counted where the merge watch asks for its repair",
    ("actions/catalog.py", "_card_create"): "an operator's row (`card_create`)",
    ("onboarding/preview_propose.py", "_as_card"):
        "the onboarding preview's card (`beeverforge preview propose`)",
    ("product/memory_archive.py", "_write_rows"):
        "a project's memory restored by an operator (`project_memory_import`, from the command "
        "line or the deployment's import endpoint), which is refused while a turn runs on it",
    ("observability/audit.py", "emit"):
        "an action's durable record, written on the deployment's metrics store by the action call "
        "itself and never inside a product turn",
}

#: The vendors' own trackers, whose `create_ticket` IS the write the doors above make.
_VENDORS = ("adapters/tracker/",)
_SEMAPHORE = "beeverforge.product.semaphore"


def _names_of_the_semaphore(tree: ast.AST, rel: str) -> tuple[set[str], set[str]]:
    """`(names the semaphore module goes by, names its hold and its check go by)` in one file:
    `semaphore`, and any alias it is imported under."""
    module, calls = {"semaphore"}, {"check_and_write"}
    if rel == "product/semaphore.py":
        calls |= {"held"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "beeverforge.product":
            module |= {a.asname or a.name for a in node.names if a.name == "semaphore"}
        if isinstance(node, ast.ImportFrom) and node.module == _SEMAPHORE:
            calls |= {a.asname or a.name for a in node.names
                      if a.name in ("held", "check_and_write")}
        if isinstance(node, ast.Import):
            module |= {a.asname for a in node.names if a.name == _SEMAPHORE and a.asname}
    return module, calls


def _write_of(call: ast.Call, module: set[str], calls: set[str]) -> str:
    """What `call` writes, or `""`."""
    f = call.func
    attr = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
    if attr == "create_ticket" and isinstance(f, ast.Attribute):
        return "creates a card"
    if attr == "record_if_absent" and isinstance(f, ast.Attribute):
        return "writes the keyed store"
    if attr == "check_and_write" or (isinstance(f, ast.Name) and f.id in calls):
        return "holds the product's semaphore"
    if (attr == "held" and isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
            and f.value.id in module):
        return "holds the product's semaphore"
    return ""


def _outermost(tree: ast.Module):
    """`(name, node)` of every function a module defines at its top or in a class."""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield node.name, node
        elif isinstance(node, ast.ClassDef):
            for inner in node.body:
                if isinstance(inner, ast.FunctionDef | ast.AsyncFunctionDef):
                    yield inner.name, inner


def _handed_to_a_door(fn: ast.AST, doors: set[str]) -> set[int]:
    """The ids of the nodes inside what `fn` hands a door to run: a lambda given to it, or a
    function of its own given by name (`self._checked_write(write=_open)`)."""
    nested = {n.name: n for n in ast.walk(fn)
              if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n is not fn}
    handed: set[int] = set()
    for call in (n for n in ast.walk(fn) if isinstance(n, ast.Call)):
        f = call.func
        name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
        if name not in doors:
            continue
        for arg in [*call.args, *(k.value for k in call.keywords)]:
            body = arg if isinstance(arg, ast.Lambda) else nested.get(getattr(arg, "id", ""))
            if body is not None:
                handed |= {id(n) for n in ast.walk(body)}
    return handed


def _counts(fn: ast.AST, helpers: set[str]) -> bool:
    """Whether `fn` counts a write: `<x>.wrote()`, or a function of its module that does."""
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and f.attr == "wrote":
                return True
            if isinstance(f, ast.Name) and f.id in helpers:
                return True
    return False


def _unwalked(files: dict[str, ast.Module], doors=None, not_a_turns=None) -> list[str]:
    """Every write of `files` that no door counts, every door that does not count, and every
    name of `NOT_A_TURNS` that no longer writes."""
    doors = DOORS if doors is None else doors
    not_a_turns = NOT_A_TURNS if not_a_turns is None else not_a_turns
    door_names = {name for _, name in doors}
    found, writers, seen_doors = [], set(), set()
    for rel, tree in sorted(files.items()):
        module, calls = _names_of_the_semaphore(tree, rel)
        functions = dict(_outermost(tree))
        helpers = {name for name, fn in functions.items()
                   if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                          and n.func.attr == "wrote" for n in ast.walk(fn))}
        for name, fn in functions.items():
            if (rel, name) in doors:
                seen_doors.add((rel, name))
                if not _counts(fn, helpers):
                    found.append(f"{rel}::{name} is a door and counts no write ({doors[rel, name]})")
                continue
            if rel.startswith(_VENDORS):
                continue
            handed = _handed_to_a_door(fn, door_names)
            writes = [(n.lineno, what) for n in ast.walk(fn) if isinstance(n, ast.Call)
                      and id(n) not in handed and (what := _write_of(n, module, calls))]
            if not writes:
                continue
            writers.add((rel, name))
            if (rel, name) not in not_a_turns:
                line, what = writes[0]
                found.append(f"{rel}:{line} {name} {what}, and no door counts it: count it "
                             f"(`stop.wrote()`) and name it in DOORS, or say in NOT_A_TURNS why "
                             f"no product turn reaches it")
    found += [f"{rel}::{name} is named a door and is not in the tree"
              for rel, name in sorted(set(doors) - seen_doors)]
    found += [f"{rel}::{name} is named in NOT_A_TURNS and writes nothing now"
              for rel, name in sorted(set(not_a_turns) - writers)]
    return found


def _the_tree() -> dict[str, ast.Module]:
    return {path.relative_to(PACKAGE).as_posix(): parsed(path)
            for path in sorted(PACKAGE.rglob("*.py"))}


@pytest.mark.whole_tree
def test_every_write_of_the_tree_goes_through_a_door_that_counts_it():
    """A STOP HEARD AFTER A WRITE NEVER SAYS NOTHING WAS RECORDED, WHATEVER DOOR IT WENT THROUGH."""
    assert _unwalked(_the_tree()) == []


def _planted(source: str) -> dict[str, ast.Module]:
    return {"product/planted.py": ast.parse(source)}


@pytest.mark.parametrize("source", [
    "from beeverforge.product import semaphore\n"
    "def save(project):\n    with semaphore.held(project):\n        push(project)\n",
    "from beeverforge.product import semaphore as sem\n"
    "def save(project):\n    with sem.held(project):\n        push(project)\n",
    "from beeverforge.product.semaphore import held as hold\n"
    "def save(project):\n    with hold(project):\n        push(project)\n",
    "def open_one(tracker):\n    return tracker.create_ticket(title='x', body='y')\n",
    "def keep(sink, row):\n    return sink.record_if_absent(row, key='k')\n",
    "class Writer:\n    def save(self, tracker):\n"
    "        def _open():\n            return tracker.create_ticket(title='x', body='y')\n"
    "        return _open()\n",
], ids=["the-semaphore", "the-semaphore-aliased", "its-hold-imported", "a-card",
        "the-keyed-store", "a-card-in-a-function-handed-to-no-door"])
def test_the_guard_finds_a_new_write_that_no_door_counts(source):
    assert len(_unwalked(_planted(source), doors={}, not_a_turns={})) == 1


def test_the_guard_takes_a_write_handed_to_a_door_as_counted_there():
    """`file_ticket`'s shape: the card is created inside the writer it hands `_checked_write`."""
    source = ("class Module:\n    def file_ticket(self, tracker):\n"
              "        def _open():\n            return tracker.create_ticket(title='x', body='y')\n"
              "        return self._checked_write(write=_open)\n"
              "    def file_another(self, tracker):\n"
              "        return self._checked_write(write=lambda: tracker.create_ticket(title='x'))\n")
    doors = {("product/module.py", "_checked_write"): "the product's record"}
    files = {**_planted(source), "product/module.py": ast.parse(
        "def _checked_write(write):\n    stop.wrote()\n    return write()\n")}
    assert _unwalked(files, doors=doors, not_a_turns={}) == []


def test_the_guard_finds_a_write_beside_the_one_handed_to_a_door():
    """What is handed to the door is counted there; a second write of the same function is not."""
    source = ("class Module:\n    def file_twice(self, tracker):\n"
              "        def _open():\n            return tracker.create_ticket(title='x', body='y')\n"
              "        self._checked_write(write=_open)\n"
              "        return tracker.create_ticket(title='z', body='w')\n")
    doors = {("product/module.py", "_checked_write"): "the product's record"}
    files = {**_planted(source), "product/module.py": ast.parse(
        "def _checked_write(write):\n    stop.wrote()\n    return write()\n")}
    assert len(_unwalked(files, doors=doors, not_a_turns={})) == 1


@pytest.mark.parametrize("door", sorted(DOORS), ids=[f"{r}::{n}" for r, n in sorted(DOORS)])
def test_the_guard_finds_a_door_that_stopped_counting(door):
    """Each door of the table, its count taken out of a copy of its own file — the only file read,
    so the other doors are reported as not in it, and this one as counting nothing."""
    rel, name = door
    tree = copy.deepcopy(parsed(PACKAGE / rel))   # its own copy, to change
    for fn_name, fn in _outermost(tree):
        if fn_name != name:
            continue
        for node in ast.walk(fn):
            if isinstance(node, ast.Call):
                f = node.func
                if isinstance(f, ast.Attribute) and f.attr == "wrote":
                    f.attr = "not_counted"
                if isinstance(f, ast.Name) and f.id in ("wrote", "_wrote"):
                    f.id = "_not_counted"
    said = f"{rel}::{name} is a door and counts no write ({DOORS[door]})"
    assert said not in _unwalked({rel: parsed(PACKAGE / rel)}), "the scene was not set"
    assert said in _unwalked({rel: tree})


def test_the_guard_finds_a_name_it_keeps_that_no_longer_writes():
    not_a_turns = {("product/planted.py", "gone"): "it wrote once"}
    assert _unwalked(_planted("def gone():\n    return 1\n"), doors={},
                     not_a_turns=not_a_turns) == [
        "product/planted.py::gone is named in NOT_A_TURNS and writes nothing now"]


def test_the_guard_finds_a_door_it_names_that_left_the_tree():
    doors = {("product/planted.py", "moved_away"): "a door once"}
    assert _unwalked(_planted("def stayed():\n    return 1\n"), doors=doors, not_a_turns={}) == [
        "product/planted.py::moved_away is named a door and is not in the tree"]
