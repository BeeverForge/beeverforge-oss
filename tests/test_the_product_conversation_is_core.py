"""The product conversation is core: it is reached from the panel's own entry point, and no
channel package does its work (ADR-0038 D3).

  - no function in a channel package constructs a `ProductModule` or calls one of its methods,
    and the product package imports no channel package;
  - what a person answers in the panel's product box (a staged proposal, a release) is performed
    by the conversation's session through the gates every other surface goes through;
  - the transport is read back at every hop it lands on: the catalog rows into the workflow
    input, the input into the module and the gates on the worker, the panel's own route into the
    gates, and the token route's gates. Each hop is driven with a value no surface mints.
"""

# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name
from __future__ import annotations

import ast
import inspect
import pathlib
import re
from datetime import UTC, datetime, timedelta

import pytest

from tests.a_product_session import ADMIN, OUTSIDER, ROOM, Session, git_bed, session  # noqa: F401
from tests.a_scripted_session import Scripted
from tests.the_card_at_its_last_gate import at_its_last_gate
from tests.the_sink_door import SINK_DOOR
from tests.the_tree_read_once import parsed

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "beeverforge"


# ── ADR-0038 D3, at last with a guard ───────────────────────────────────────────────────────────

def _channel_kinds() -> tuple[str, ...]:
    """Every channel kind this tree implements: the registry's own rows plus the rows the
    platform's own packages under `addons/` declare (`channel.<kind>`) — the chat channel is one
    of those since 2026-08-26, its code still in this tree until the export. In the public tree
    the packages are absent and so is their code, and the registry's rows are the whole list."""
    from vendor_addons import declared

    from beeverforge.adapters.channel.registry import CHANNELS

    declared_kinds = [name.partition(".")[2] for name in declared() if name.startswith("channel.")]
    return tuple(sorted({*CHANNELS, *declared_kinds}))


def _channel_packages() -> list[pathlib.Path]:
    """`beeverforge/runtime/<kind>/` for every kind the tree implements — derived from the
    registry and the packages' declarations, so a second channel add-on is walked the day its
    row lands rather than the day somebody remembers to list it."""
    return [p for p in (PACKAGE / "runtime" / kind for kind in _channel_kinds()) if p.is_dir()]


def _product_module_names() -> set[str]:
    from beeverforge.product.module import ProductModule

    return {n for n, _f in inspect.getmembers(ProductModule, inspect.isfunction)
            if not n.startswith("_")} | {"ProductModule"}


def _work_done_in(packages) -> list[str]:
    """`file:line — name` for every call inside a function under `packages` that constructs the
    product module or calls one of its methods. AST, so a comment naming a verb cannot trip it and
    a call split over two lines cannot escape it.

    FUNCTION BODIES ONLY, and that is a stated blind spot: a module-scope `MOD = ProductModule(p)`
    or a lambda bound at import in a channel package returns `[]` here (probed 2026-08-25). No
    channel package has ever built the module at import — it needs a project — so the walk reads
    where the work is done; the twin below is what would catch this walker going blind, and a
    module-scope construction is the shape to add to it the day one appears."""
    names = _product_module_names()
    hits = []
    for package in packages:
        for path in sorted(pathlib.Path(package).rglob("*.py")):
            for fn in ast.walk(parsed(path)):
                if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                    continue
                for node in ast.walk(fn):
                    if not isinstance(node, ast.Call):
                        continue
                    called = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                    if called in names:
                        rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path.name
                        hits.append(f"{rel}:{node.lineno} — {called}")
    return hits


@pytest.mark.whole_tree
def test_the_walk_covers_every_channel_package_the_tree_ships():
    """A guard that walks nothing passes for ever — so what the tree SHIPS decides what must be
    walked, not a name written here. A channel add-on is a `runtime/<kind>/` package whose
    adapter twin `adapters/channel/<kind>.py` exists; every such pair must come out of the
    registry-derived list, and hold real functions. On a tree that ships none (the core-only
    distribution) there is nothing to cover, and the planted-file twin below is what still proves
    the walker can see."""
    shipped = sorted(p for p in (PACKAGE / "runtime").iterdir()
                     if p.is_dir() and (PACKAGE / "adapters" / "channel" / f"{p.name}.py").exists())
    packages = _channel_packages()
    missing = [p.name for p in shipped if p not in packages]
    assert not missing, (
        f"{missing} ship a channel package the channel registry does not know, so the D3 walk "
        f"skips them")
    for package in shipped:
        defined = sum(1 for f in package.rglob("*.py")
                      for n in ast.walk(parsed(f))
                      if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef))
        assert defined >= 20, f"only {defined} functions under {package.name} — the walk is blind"


def test_the_walk_can_SEE_a_channel_doing_the_work(tmp_path):
    """The positive twin: a channel function that builds the module and calls the acceptance
    closer — the exact shape the move undid — is reported by both names, and a pure renderer
    beside it is not."""
    planted = tmp_path / "bot.py"
    planted.write_text(
        "def on_message(project, text):\n"
        "    from beeverforge.product.module import ProductModule\n"
        "    return ProductModule(project).settle_acceptance(text)\n"
        "def render(text):\n"
        "    return text.upper()\n")
    hits = _work_done_in([tmp_path])
    assert {h.rsplit(" — ", 1)[1] for h in hits} == {"ProductModule", "settle_acceptance"}, hits
    assert all("render" not in h for h in hits), hits


@pytest.mark.whole_tree
def test_no_channel_package_does_the_product_role_s_work():
    """ADR-0038 D3 as code. Measured at zero on 2026-08-25, the day the conversation left the
    Slack package; a hit here is a capability growing back inside a transport."""
    hits = _work_done_in(_channel_packages())
    assert not hits, (
        "a channel package constructs the product module or calls its verbs — that is a "
        "capability living in a transport, and a deployment without that channel loses it:\n  "
        + "\n  ".join(hits))


@pytest.mark.whole_tree
def test_the_product_package_imports_no_channel_package():
    """The other direction of the same line: core may not reach INTO a channel add-on, at module
    scope or inside a function. The Slack package is one import away from being unremovable."""
    offenders = _channel_imports_in(PACKAGE / "product", kinds=_channel_kinds())
    assert not offenders, "\n  ".join(offenders)


def _core_runtime() -> set[str]:
    """The modules and packages `beeverforge/runtime/` carries in THIS tree."""
    return {p.stem if p.is_file() else p.name for p in (PACKAGE / "runtime").iterdir()
            if not p.name.startswith(("_", "."))}


def _channel_imports_in(package: pathlib.Path, *, kinds: tuple[str, ...]) -> list[str]:
    """Imports under `package` that name `beeverforge.runtime.<kind>` for any of `kinds`, or a
    `beeverforge.runtime.<name>` this tree's core does not carry, or the Slack SDK itself. `kinds`
    is a parameter so the twins below test the WALKER with a kind it names, whatever the registry
    of the tree it runs on happens to know.

    WHAT THE CORE DOES NOT CARRY IS AN ADD-ON'S, BY CONSTRUCTION. The kinds come from the channel
    registry and the add-on packages' declarations, and in the public tree neither names Slack — so
    for a year this banned nothing but the SDK there, and `from beeverforge.runtime.slack import …`
    planted in the product package passed. A mutation run found it (#266 slice 3, the row "the
    core reaches into the Slack package" of `public_product_conversation_is_core`)."""
    banned = tuple(f"beeverforge.runtime.{k}" for k in kinds) + ("slack_sdk",)
    core = _core_runtime()

    def _reaches(module: str) -> bool:
        parts = module.split(".")
        foreign = parts[:2] == ["beeverforge", "runtime"] and len(parts) > 2 \
            and parts[2] not in core
        return module.startswith(banned) or foreign

    out = []
    for path in sorted(package.rglob("*.py")):
        for node in ast.walk(parsed(path)):
            if isinstance(node, ast.ImportFrom) and node.module and _reaches(node.module):
                out.append(f"{path.name}:{node.lineno} — from {node.module} import …")
            elif isinstance(node, ast.Import) and any(_reaches(a.name) for a in node.names):
                out.append(f"{path.name}:{node.lineno} — import "
                           f"{', '.join(a.name for a in node.names)}")
    return out


def test_the_import_walk_can_SEE_a_reach_into_a_channel(tmp_path):
    planted = tmp_path / "planted.py"
    planted.write_text("def f():\n    from beeverforge.runtime.slack import mrkdwn\n"
                       "    return mrkdwn\nimport json\n")
    assert _channel_imports_in(tmp_path, kinds=("slack",)) == [
        "planted.py:2 — from beeverforge.runtime.slack import …"]


def test_the_import_walk_sees_a_reach_into_a_package_the_core_does_not_CARRY(tmp_path):
    """The twin for a tree whose registry names no channel kind: an import of a runtime package
    that is not the core's is caught with no kind named at all — and the core's own runtime
    modules, which the product package does import, are not."""
    planted = tmp_path / "planted.py"
    planted.write_text("def f():\n    from beeverforge.runtime.matrix import rooms\n"
                       "    return rooms\n"
                       "def g():\n    from beeverforge.runtime.repo_cache import RepoCache\n"
                       "    return RepoCache\n")
    assert "matrix" not in _core_runtime() and "repo_cache" in _core_runtime()
    assert _channel_imports_in(tmp_path, kinds=()) == [
        "planted.py:2 — from beeverforge.runtime.matrix import …"]


# ── the rescued capabilities, by running the panel's turn ──────────────────────────────────────

def _project(admins=("U0APPROVER",)):
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project

    # the approver answers what the client staged: since #266 slice 4 that is the product letting
    # an admin accept on the requester's behalf — these tests pin which verb a turn reaches and
    # what each gate is told, not whose yes it is
    return Project(name="acme", repo_path="/t", language="pt-BR", channel_id="COPS",
                   product=ProductConfig(docs_repo="a/b", slack_channel="CPROD",
                                         agent_name="Nina", slack_admins=list(admins),
                                         accept_on_behalf=True))


#: A transport no surface mints. Every default on the way — `""` on the input, `api` on the
#: worker, `slack` on the gate, `panel` on the route — is itself a valid transport, so a hop that
#: keeps the keyword and replaces the value with one of them is invisible to a run that hands it
#: that same value. The first version of the transport section read the keyword's NAME off the
#: source and passed while `via="slack"` sat hardcoded at two hops (2026-08-25); the second
#: drove the stage's inner gates with `panel` and passed while `via="panel"` sat hardcoded at
#: both (2026-08-26). Now each hop is driven with a value nobody else could have produced, and
#: read where it lands.
SENTINEL_VIA = "hop-sentinel"


class _Module:
    """The product module replaced where only the token's gates are under test."""

    def __init__(self):
        self.noted: dict = {}

    def note_fact(self, **kw):
        from beeverforge.product.authoring import WriteResult

        self.noted = kw
        return WriteResult(ok=True, ref="learned", url="")


# ── the worker's turn, through the conversation's session ─────────────────────────────────────

@pytest.fixture()
def panel_turn(session, monkeypatch):
    """Run `_conversation_turn`, the worker side of every conversation's turn, the panel's
    `product_say` included, with a harness that does what the test wrote. `run.built` is the
    `via` of every product module the turn built."""
    from beeverforge.product.module import ProductModule

    built: list[str] = []
    real = ProductModule.__init__

    def _init(self, project, *args, **kw):
        real(self, project, *args, **kw)
        built.append(self._via)

    monkeypatch.setattr(ProductModule, "__init__", _init)
    ids = iter(range(1, 50))

    def run(message, plan, *, user=ADMIN, via="panel"):
        from beeverforge.product.key import product_key
        from beeverforge.runtime.temporal.activities import _conversation_turn
        from beeverforge.runtime.temporal.io import TurnInput

        harness = Scripted(plan)
        monkeypatch.setattr("beeverforge.adapters.agent.build_product", lambda project: harness)
        session.wrote(message, person=user)
        proj = session.project
        _conversation_turn(proj, TurnInput(
            product=product_key(proj), project=proj.name, conversation=ROOM, speaker=user,
            text=message, id=f"m{next(ids)}", via=via))
        assert len(harness.runs) == 1, harness.runs

    run.built = built
    run.session = session
    return run


def _answers(answer: str, seen: list):
    """The role's plan: answer the one question the platform says is open, by its id."""
    def plan(turn, call):
        found = re.findall(r"Q-[0-9a-f]{8}", turn.message)
        if found:
            seen.append(call("answer_open_question", id=found[0], answer=answer))
        return "Done."

    return plan


def _asked_to_release(session: Session) -> None:
    """The platform asked, in this conversation, whether card 12 may go to everyone."""
    from beeverforge.memory import store
    from beeverforge.memory.ledger import ACCEPTANCE, open_loop
    from beeverforge.product.followup import OWNER

    row = open_loop(ACCEPTANCE, "release-12", owner=OWNER, ts=session.tick().isoformat(),
                    about=ROOM, context={"asked_by": ADMIN, "conversation": ROOM,
                                         "release_issue": "12", "run": "r1"})
    assert store.write(session.project.name, [row])
    session.clock = datetime.now(UTC) + timedelta(minutes=1)


def _stages(session: Session, *, by: str) -> str:
    """A proposal waiting for a yes, staged BY HAND in this conversation: its key."""
    from beeverforge.product import staging

    key = staging.key_for(ROOM, by)
    staging.remember(key, {"kind": "fact", "term": "closing", "body": "it runs on day 5",
                           "said_by": f"<@{by}>", "source": "", "channel": ROOM,
                           "asked_by": by}, lang="en", project=session.project, person=by)
    session.clock = datetime.now(UTC) + timedelta(minutes=1)
    return key


@pytest.fixture()
def noted(monkeypatch):
    """Every fact written, as the module was asked to write it."""
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.module import ProductModule

    seen: list[dict] = []
    monkeypatch.setattr(ProductModule, "note_fact", lambda self, **kw: seen.append(kw) or
                        WriteResult(ok=True, ref="learned", url=""))
    return seen


def test_the_chat_handler_hands_the_door_the_CHANNEL_s_own_transport(monkeypatch):
    """`channel.handle` builds the message the door enqueues, and the turn runs on the worker: the
    transport the handler names is what every gate behind a chat message is told."""
    from beeverforge.product import channel, door
    from tests.the_chat_turn import AS_NAMED

    crossed: list = []
    monkeypatch.setattr(door, "say",
                        lambda project, message, **_kw: crossed.append(message) or [])

    channel.handle(_project(), text="sim", user="U0APPROVER", conversation="t1",
                   people=AS_NAMED, via="a-chat-add-on")

    assert [(m.via, m.conversation, m.speaker) for m in crossed] == [
        ("a-chat-add-on", "t1", "U0APPROVER")], crossed


# ── the gate, on the new surface ───────────────────────────────────────────────────────────────


@pytest.fixture()
def released(monkeypatch):
    """Every `release()` call, so the tests assert on the ACT and never on the sentence."""
    calls: list[tuple[str, str]] = []

    def _fake(project, issue, *, approver, comment=""):
        calls.append((str(issue), approver))
        return True, ""

    monkeypatch.setattr("beeverforge.product.release.release", _fake)
    # a release goes through the card's door, which reads the card first (#448 slice 6): this
    # suite's project names no tracker, and its card is parked at its last gate
    at_its_last_gate(monkeypatch)
    return calls


@pytest.fixture()
def gate_saw(monkeypatch):
    """Every transport the policy was told, in order — read at `authz.is_admin`, which is what
    `may_act` builds its `Subject` for. A `via` that stops at the module's constructor and never
    reaches the gate shows up here as `slack`."""
    from beeverforge.policy import authz

    seen: list[str] = []
    real = authz.is_admin

    def _recording(subject, project, *, scope):
        seen.append(subject.via)
        return real(subject, project, scope=scope)

    monkeypatch.setattr(authz, "is_admin", _recording)
    return seen


def test_a_yes_to_a_release_in_the_panel_is_REFUSED_to_who_may_not_act(panel_turn, released):
    """The product box is not a second, softer approver."""
    _asked_to_release(panel_turn.session)
    seen: list = []

    panel_turn("it works", _answers("yes", seen), user=OUTSIDER)

    assert released == [], "somebody off the list released production from the panel"
    assert seen[0][1], seen


def test_a_yes_to_a_release_in_the_panel_RELEASES_and_the_gate_is_told_the_PANEL(
        panel_turn, released, gate_saw):
    _asked_to_release(panel_turn.session)
    seen: list = []

    panel_turn("it works", _answers("yes", seen))

    assert released == [("12", ADMIN)], seen
    assert set(gate_saw) == {"panel"}, gate_saw


def test_a_row_that_did_not_say_where_it_came_from_reads_as_api_never_as_slack(
        panel_turn, released, gate_saw):
    """An empty `via` reads as `api`, the worker's own name for itself, never as the channel."""
    _asked_to_release(panel_turn.session)

    panel_turn("it works", _answers("yes", []), via="")

    assert released == [("12", ADMIN)] and set(gate_saw) == {"api"}, gate_saw


def test_a_yes_answered_by_TOKEN_tells_both_its_gates_the_transport_too(monkeypatch, gate_saw):
    """The token route (`answer_staged`) is the panel's other way to a yes, and it had the same
    defect one layer down: the worker built the module with the panel's `via` and the two gates
    on the way to the write — the route's own and `confirm`'s — kept saying `slack`."""
    from beeverforge.memory import transcript
    from beeverforge.product import staging
    from beeverforge.product.confirm import answer_staged

    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    project = _project()
    staging._PENDING.clear()
    try:
        staging.remember("t9", {"kind": "fact", "term": "x", "body": "y", "said_by": "",
                                "source": "", "channel": ""}, lang="pt-BR", project=project)
        token = staging.proposal_token("t9", staging.pending_for("t9", project=project))
        outcome, _ = answer_staged(project, token=token, approved=True, user="U0APPROVER",
                                   module=_Module(), via="panel")
    finally:
        staging._PENDING.clear()
    assert outcome == "done", outcome
    assert gate_saw == ["panel", "panel"], gate_saw


# ── the transport, read back at every hop it lands on ─────────────────────────────────────────
# Every run below hands `SENTINEL_VIA` (defined above the panel's runs, which hand it too) and
# reads it where the hop lands: the workflow input, the module, the gate.


@pytest.fixture()
def dispatched(monkeypatch):
    """The workflow input a catalog row hands the engine — the row's hop, captured where it
    lands. The engine is a fake that records the input and answers `ok`; for the conversation's
    row it is what crossed the DOOR (#266 slice 3): the workflow it signals and the message it
    enqueued, answered at once."""
    from beeverforge.actions import catalog

    seen: dict = {}

    class _Engine:
        async def execute_workflow(self, name, inp, **_kw):
            seen["workflow"], seen["input"] = name, inp
            return {"ok": True, "outcome": "done", "message": "feito",
                    "answer": {"ok": True, "text": "resposta"}}

        async def start_workflow(self, name, inp, *, start_signal_args=(), **_kw):
            seen["workflow"], seen["input"] = name, start_signal_args[0]

        def get_workflow_handle(self, _wid):
            class _Handle:
                async def query(self, _name, message_id, **_kw):
                    return {"state": "answered", "replies": [
                        {"text": "resposta", "kind": "answer", "in_reply_to": message_id}]}
            return _Handle()

    async def _connected():
        return _Engine(), None

    monkeypatch.setattr(catalog, "_connected", _connected)
    monkeypatch.setattr(catalog, "_product_module",
                        lambda _name, **_k: (object(), _project(), None))
    return seen


@pytest.mark.asyncio
async def test_the_say_row_carries_its_actor_s_transport_into_the_workflow_input(dispatched):
    """Hop one of the conversation: the actor who came through the door into the input the
    worker reads. Through `perform`, so the row is the one a surface reaches."""
    from beeverforge import actions
    from beeverforge.actions.base import Actor

    outcome = await actions.perform("product_say", by=Actor(id="alice", via=SENTINEL_VIA),
                                    project="acme", message="quero um relatório mensal")

    assert outcome.ok, outcome.message
    assert dispatched["workflow"] == "ConversationWorkflow"
    assert dispatched["input"].via == SENTINEL_VIA, dispatched["input"]


@pytest.mark.asyncio
async def test_the_answer_row_carries_its_actor_s_transport_into_the_workflow_input(dispatched):
    """Hop one of the token answer: the same reading on the other row that dispatches a `via`."""
    from beeverforge import actions
    from beeverforge.actions.base import Actor

    outcome = await actions.perform("product_answer",
                                    by=Actor(id="alice", via=SENTINEL_VIA, admin=True),
                                    project="acme", token="t1|abc", answer="approve", yes="yes")

    assert outcome.ok, outcome.message
    assert dispatched["workflow"] == "ProductAnswerWorkflow"
    assert dispatched["input"].via == SENTINEL_VIA, dispatched["input"]


def test_the_worker_s_turn_hands_the_input_s_transport_to_the_module_AND_the_gate(
        panel_turn, released, gate_saw):
    _asked_to_release(panel_turn.session)

    panel_turn("it works", _answers("yes", []), via=SENTINEL_VIA)

    assert released == [("12", ADMIN)]
    assert set(panel_turn.built) == {SENTINEL_VIA}, panel_turn.built
    assert set(gate_saw) == {SENTINEL_VIA}, gate_saw


@pytest.fixture()
def staged_token():
    """A proposal staged BY HAND under a key of its own, and its token — with the stage clean at
    both ends. The gate is what is under test, not the producer (there is none on the panel)."""
    from beeverforge.product import staging

    project = _project()
    staging._PENDING.clear()
    try:
        staging.remember("t9", {"kind": "fact", "term": "x", "body": "y", "said_by": "",
                                "source": "", "channel": ""}, lang="pt-BR", project=project)
        yield staging.proposal_token("t9", staging.pending_for("t9", project=project))
    finally:
        staging._PENDING.clear()


@pytest.fixture()
def module_built(monkeypatch):
    """Every `via` a `ProductModule` is built with, in order — and the stand-in it becomes, so
    a yes is performed against no docs repository."""
    from beeverforge.product import module as module_mod

    built: list[str] = []
    stand_in = _Module()

    def _build(project, *, via="slack"):
        built.append(via)
        return stand_in

    monkeypatch.setattr(module_mod, "ProductModule", _build)
    return built


@pytest.mark.asyncio
async def test_the_worker_s_answer_row_hands_the_input_s_transport_to_both_gates(
        monkeypatch, staged_token, module_built, gate_saw):
    """Hop two of the token answer: `product_role_answer` — the activity itself, run — builds
    the module with the input's transport and tells the route's gate and `confirm`'s."""
    from beeverforge.memory import transcript
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal.activities import product_role_answer
    from beeverforge.runtime.temporal.io import ProductAnswerInput

    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: _project())

    result = await product_role_answer(ProductAnswerInput(
        project="acme", token=staged_token, approved=True, actor="U0APPROVER", via=SENTINEL_VIA))

    assert result["outcome"] == "done", result
    assert module_built == [SENTINEL_VIA], module_built
    assert gate_saw == [SENTINEL_VIA, SENTINEL_VIA], gate_saw


@pytest.mark.asyncio
async def test_a_token_answer_that_did_not_say_where_it_came_from_reads_as_api_never_as_slack(
        monkeypatch, staged_token, module_built, gate_saw):
    """The answer row's fold, the twin the conversation's already had: an empty `via` — a
    caller that did not say — reads as `api`, the worker's own name for itself, at the module
    and at both gates; never as the channel. `or "slack"` here survived the whole suite while
    only the conversation's fold was read (the third review, 2026-08-26)."""
    from beeverforge.memory import transcript
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal.activities import product_role_answer
    from beeverforge.runtime.temporal.io import ProductAnswerInput

    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: _project())

    result = await product_role_answer(ProductAnswerInput(
        project="acme", token=staged_token, approved=True, actor="U0APPROVER", via=""))

    assert result["outcome"] == "done", result
    assert module_built == ["api"], module_built
    assert gate_saw == ["api", "api"], gate_saw


def test_a_no_answered_by_TOKEN_tells_the_route_s_reject_gate_the_transport(monkeypatch,
                                                                            staged_token,
                                                                            gate_saw):
    """The token route's OTHER gate — the one a refusal by click passes — read back. Every driven
    run and every plan row on this route approved, so `via=via` dropped on the reject gate
    survived the whole suite while the docstring said `via` was handed to each gate below."""
    from beeverforge.product import staging
    from beeverforge.product.confirm import answer_staged

    outcome, _ = answer_staged(_project(), token=staged_token, approved=False,
                               user="U0APPROVER", via=SENTINEL_VIA)

    assert outcome == "rejected", outcome
    assert staging.pending_for("t9") is None, "the admin's no left the proposal staged"
    assert gate_saw == [SENTINEL_VIA], gate_saw


def test_the_token_gate_builds_the_module_it_was_handed_NONE_of_with_the_transport_it_was_told(
        monkeypatch, staged_token, module_built, gate_saw):
    """`answer_staged` with no module — the shape of the panel's route and of the Slack click —
    builds one with the transport it was told, so the write it performs is recorded where the
    two gates that authorised it were. The route test reads `panel` here, which a `panel`
    hardcode also satisfies; the sentinel does not."""
    from beeverforge.memory import transcript
    from beeverforge.product.confirm import answer_staged

    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")

    outcome, _ = answer_staged(_project(), token=staged_token, approved=True,
                               user="U0APPROVER", via=SENTINEL_VIA)

    assert outcome == "done", outcome
    assert module_built == [SENTINEL_VIA], module_built
    assert gate_saw == [SENTINEL_VIA, SENTINEL_VIA], gate_saw


def test_the_token_gate_handed_NO_transport_builds_the_module_as_the_channel_s(monkeypatch,
                                                                            staged_token,
                                                                            module_built,
                                                                            gate_saw):
    """The positive twin: a caller that hands neither a module nor a transport has its write
    recorded as the CORE's own caller, `api` — at the module and at both gates. It was the chat
    vendor's name until #266 slice 6 (ADR-0051 D16): a default that named a vendor was a core with
    a default vendor, and the add-on says its own name now (`channel.confirm_by_click(via=…)`)."""
    from beeverforge.memory import transcript
    from beeverforge.product.confirm import answer_staged

    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")

    outcome, _ = answer_staged(_project(), token=staged_token, approved=True,
                               user="U0APPROVER")

    assert outcome == "done", outcome
    assert module_built == ["api"], module_built
    assert gate_saw == ["api", "api"], gate_saw


@pytest.fixture()
def durable_store(monkeypatch, tmp_path):
    """The store the panel's route reads its pending list from and `remember` mirrors into — in
    memory, patched at the two seams `messages` itself resolves (the panel test's own fixture).

    ONE KEYS FOLDER FOR THE WHOLE TEST: a staged proposal rests sealed with its conversation's
    key, the folder of keys is beside the registry unless it is named, and the route's test names
    another registry after the proposal is staged."""
    from tests.test_the_panel_is_a_channel import _Sink

    monkeypatch.setenv("BEEVERFORGE_KEYS_DIR", str(tmp_path / "keys"))
    store = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: store)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: store.of_kind(project, kind,
                                                                             limit))
    return store


def test_the_panel_s_own_route_tells_both_gates_and_the_module_the_PANEL(monkeypatch, tmp_path,
                                                                          durable_store,
                                                                          staged_token,
                                                                          module_built, gate_saw):
    """The route's hop, DRIVEN: a POST on the panel's answer route with a personal credential, the
    identity resolved by the server, the staged proposal found in the durable store, and the
    transport read back at the two gates and at the module the gate builds — `panel`, because
    the route IS the panel. The reviewer hardcoded `via="slack"` on this call and the whole suite
    stayed green (2026-08-25): the only test of the behaviour called `answer_staged` directly.
    And the module: the route hands none, the gate built one with its default, so the write the
    two `panel` gates authorised was recorded as `slack` one line down."""
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app
    from beeverforge.memory import transcript
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    monkeypatch.delenv("BEEVERFORGE_IDENTITY", raising=False)
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", "mine:alice")
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: _project(admins=("alice",)))

    r = TestClient(app).post("/api/messages/acme/answer",
                             json={"token": staged_token, "answer": "approve"},
                             headers={"Authorization": "Bearer mine"})

    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "done" and r.json()["by"] == "alice", r.json()
    assert gate_saw == ["panel", "panel"], gate_saw
    assert module_built == ["panel"], module_built
