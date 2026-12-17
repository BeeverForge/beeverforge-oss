"""A merged card its watched deploy held is delivered by the person who saw it live, and a close never
records a card whose pull request merged as withdrawn (#979).

WHAT WAS WRONG, measured on `main` 28d7a4a before a line of it changed. A project whose watched deploy
is the card's last stage holds the card in Needs Action when that deploy fails or is never seen to
finish, and the card said "Once the deploy is green, moving this card to Done is what delivers it":

  · `card_move … column=done` answered "'done' is the factory's column … Nothing was changed";
  · `card_close` read the column alone, and Needs Action is not finished: the merged card was closed
    as withdrawn (`not_planned`) and its requester told it would not be built;
  · no act of a person emitted `delivered` — only the watch's green and a box's hand-back did.

WHAT IS PROVEN HERE, on the real local tracker and board, the real card record and ledger on SQLite,
and the real activities the job and the watch run at the merge and at the last stage
(`settle_ticket`, `tell_the_requester_it_merged`), in an activity environment. The workflows
themselves run them on an engine in `test_delivered_means_the_last_declared_stage.py`, which also
delivers such a card by the act its comment names.

  · the act the card names is the one that delivers it — run AS WRITTEN on the card, by the real
    `beeverforge` CLI — after a deploy that failed and one never seen to finish, whichever order the
    job's telling and the watch's park reached the record in: Done and closed as delivered, the
    person named on the card and in the record, the delivery announced to whoever asked for it as
    the green deploy announces it, and the job's ending journalled. The board's drag into Done is
    the same act, and so is a board that calls its Done something else;
  · it stays refused for a card whose pull request did not merge, for a merged card no deploy holds
    (still watched, waiting at a production gate, its promotion failed, queued again, taken up by a
    job again), for one a job waits on, on a deployment that keeps no record, and for a person who
    may not act on the floor — nothing moved, recorded or told; and the one settle the gate trusts,
    the job's `merged`, is parsed from the workflow and found only where the deploy is last;
  · a close of a merged card records it as delivered — the board's, on the door's path and the
    product role's, and the product view's own control — and the close control asks the same
    reading, so it says so before it is pressed, a merged card moved back to the queue or the
    backlog included; such a card is never removed; a card whose pull request did not merge is
    still closed as withdrawn, and without a record the column decides as before;
  · the record's two readings, on their own rows.
"""

from __future__ import annotations

import asyncio
import shlex

import pytest
from temporalio.testing import ActivityEnvironment

from beeverforge import after_merge
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.manifest import PostMergeDeploy
from beeverforge.memory.ledger import DELIVERY, open_loop
from beeverforge.product import events, followup
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import HoldSyncInput, MergedInput

ROOM, LANG, AGENT = "acme", "en", "Nina"
ASKER, ADMIN = "ana-asked-77", "po-admin-12"
#: The requester's own conversation, where the card was asked for and where it is announced.
KEY = f"person:{ASKER}"
TITLE = "Export the list"
PR = "https://forge.example/acme/pull/9"
DEPLOY = PostMergeDeploy(workflow="deploy.yml", env="staging", url="https://stg.acme.example",
                         timeout_minutes=30)


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    """A registered local project with a product role, its board `project init` made, and the SQLite
    store a deployment runs — the card's record and the ledger live in it."""
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    registry = ProjectRegistry()
    registry.add(Project(name=ROOM, repo_path=str(tmp_path), language=LANG,
                         tracker=ProviderRef(kind="local", repo=ROOM, options={}),
                         product=ProductConfig(docs_repo="acme/docs", admins=[ADMIN],
                                               agent_name=AGENT)))
    project = registry.get(ROOM)
    LocalBoardSetup().create(project=project, owner="", title=ROOM, token=None)
    forget_board()
    yield project
    forget_board()


@pytest.fixture
def tracker(deployment):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(deployment)


@pytest.fixture
def board(deployment):
    from beeverforge.adapters.board import build_board

    return build_board(deployment)


@pytest.fixture
def told(monkeypatch) -> list[tuple[str, str]]:
    """What the conversations were told, through the one door every telling goes through."""
    said: list[tuple[str, str]] = []
    monkeypatch.setattr(events, "_tell", lambda project, **kw: said.append(
        (kw["conversation"], kw["text"])) or True)
    monkeypatch.setattr(events, "_preview_offered", lambda project, card: False)
    return said


# ── the card, at each end of its watched deploy, as the worker writes it ──────────────────────

def _asked_for(project, tracker, board, *, body: str = "an export button on the list") -> str:
    """A card somebody asked for in their own conversation, its delivery owed to them there (the
    promise its filing carries, opened as the door opens it), at its merge: In review."""
    from beeverforge.lifecycle import loops
    from beeverforge.product.module import ProductModule

    ref = tracker.create_ticket(title=TITLE, body=body, requester=ASKER).lstrip("#")
    board.set_column(issue=ref, issue_url="", name="In review")
    loops.owe(project, ref, ProductModule(project)._track_ticket(
        ref, title=TITLE, conversation=KEY, requester=ASKER))
    return ref


def _run(activity_fn, inp):
    """One activity as the worker runs it — its own context, so its event ids are its own."""
    return asyncio.run(ActivityEnvironment().run(activity_fn, inp))


def _settle(ref: str, state: JobState, note: str) -> str:
    return _run(acts.settle_ticket, HoldSyncInput(project=ROOM, issue=ref, state=state.value,
                                                  note=note))


def _the_job_tells_it_merged(ref: str) -> None:
    _run(acts.tell_the_requester_it_merged,
         MergedInput(project=ROOM, issue=ref, pr_url=PR, stages_follow=True))


def _merged_and_held(ref: str, status: str, *, told_first: bool = True) -> str:
    """What the job and its watch write when the deploy is the card's last stage and it is NOT
    seen green: the job's settle at the merge, its telling, and the watch's park with its note —
    the telling before or after the park, as the engine may run the two workflows. Returns the
    note the watch left."""
    assert _settle(ref, JobState.MERGED, after_merge.delivered_when_deployed(DEPLOY)) == "merged"
    if told_first:
        _the_job_tells_it_merged(ref)
    note = after_merge.not_deployed(DEPLOY.env, status, DEPLOY.timeout_minutes, project=ROOM,
                                    issue=ref)
    assert _settle(ref, JobState.ON_HOLD, note) == "on_hold"
    if not told_first:
        _the_job_tells_it_merged(ref)
    return note


# ── reading it back, as a second process does ────────────────────────────────────────────────

def _where(ref: str) -> tuple[str, str, str]:
    """`(state, closed_reason, column_key)` of the card on the local board."""
    from beeverforge.adapters.board_db import connect

    with connect() as conn:
        row = conn.execute("SELECT state, closed_reason, column_key FROM cards "
                           "WHERE project = ? AND ref = ?", (ROOM, int(ref))).fetchone()
    return tuple(row)


def _history(ref: str):
    from beeverforge.lifecycle import record

    return record.read(record.keyed_sink(), ROOM, ref)


def _said_on(tracker, ref: str) -> list[str]:
    return [c.body for c in tracker.comments(f"#{ref}") or []]


def _journal(ref: str) -> list[dict]:
    """The card's journal `state` lines, oldest first."""
    import json

    from beeverforge.paths import events_file
    from beeverforge.registry import ProjectRegistry

    path = events_file(ProjectRegistry().get(ROOM), ref)
    lines = path.read_text().splitlines() if path.exists() else []
    return [e for e in map(json.loads, lines) if e.get("kind") == "state"]


def _announced(ref: str) -> str:
    """The delivery's own sentence and its "did it work?", as the door's announcement composes them
    on the green deploy's path (`loops.announce`)."""
    loop = open_loop(DELIVERY, f"cartao-{ref}", owner="product", ts="t",
                     context={"issues": ref, "ticket": "1", "title": TITLE})
    return (followup.delivered_text(loop, agent_name=AGENT, language=LANG)
            + followup.acceptance_question(loop, agent_name=AGENT, language=LANG))


def _went_in(ref: str) -> str:
    from beeverforge.product import voice

    return voice.merged_for_you(ref=ref, title=TITLE, stages_follow=True, language=LANG,
                                agent_name=AGENT)


def _act(name: str, *, who: str = "rob", product: bool = False, **params):
    """One action row, as a transport drives it: the floor's operator (an admin), or a person on
    the product view (a product-scoped credential that is no admin)."""
    from beeverforge import actions
    from beeverforge.policy.authz import PRODUCT

    if product:
        by = actions.Actor(id=who, display=who, via="panel", admin=False,
                           scopes=frozenset({PRODUCT}))
    else:
        by = actions.Actor(id=who, display="Rob", via="panel", admin=True)
    return asyncio.run(actions.perform(name, by=by, **params))


#: Who a shell is, for the command a person types (`act_cmd` records the shell's own user).
SHELL_USER = "rob"


def _as_written(note: str, monkeypatch, ref: str = ""):
    """The command the watch's note names FOR WHOEVER RUNS THE FACTORY (#979), run by the REAL
    `beeverforge` CLI as a person types it in a shell where the factory runs — so the test runs
    what the card says, not what the test believes it says. The part of the note a person reads
    names no act (T3): the platform delivers the card itself when a later green deploy contains
    it. Returns typer's result: its exit code and what the shell printed."""
    from typer.testing import CliRunner

    from beeverforge.cli import app

    said, _, operator = note.partition(after_merge.OPERATOR)
    assert "card_move" not in said, "the note asks a person to deliver the card"
    [command] = [part for part in operator.split("`") if part.startswith("beeverforge act ")]
    monkeypatch.setattr("getpass.getuser", lambda: SHELL_USER)
    return CliRunner().invoke(app, shlex.split(command)[1:])


# ── 1. the act the card names delivers it ─────────────────────────────────────────────────────

@pytest.mark.parametrize("told_first", [True, False], ids=["told, then held", "held, then told"])
@pytest.mark.parametrize("status", ["failure", "timeout"], ids=["failed", "never seen"])
def test_the_act_the_held_card_names_delivers_it_and_tells_whoever_asked(
        deployment, tracker, board, told, monkeypatch, status, told_first):
    ref = _asked_for(deployment, tracker, board)
    note = _merged_and_held(ref, status, told_first=told_first)
    assert _where(ref) == ("open", "", "needs_action")
    assert note in _said_on(tracker, ref), "the watch's park did not say why on the card"
    assert told == [(KEY, _went_in(ref))], told

    ran = _as_written(note, monkeypatch, ref)

    assert ran.exit_code == 0, ran.output
    assert f"moved {ref} to done" in ran.output and "delivered" in ran.output, ran.output
    # DONE, CLOSED AS DELIVERED — as a green deploy leaves it
    assert _where(ref) == ("closed", "completed", "done")
    # ANNOUNCED TO WHOEVER ASKED, in their conversation, as the green deploy's path announces it
    assert told == [(KEY, _went_in(ref)), (KEY, _announced(ref))], told
    # WHO SAID SO: on the card, and in the record
    who = f"{SHELL_USER} (via cli)"
    assert after_merge.deployed_by_hand(who) in _said_on(tracker, ref)
    latest = _history(ref).rows[-1]
    assert (latest.event, latest.by, latest.before, latest.after) == (
        "delivered", who, "waiting_on_a_person", "delivered"), latest
    # THE JOB'S ENDING, as `record_outcome` writes it after the green deploy's settle
    last = _journal(ref)[-1]
    assert (last["message"], last["data"]["by"]) == ("done", who), last


def test_the_answer_says_what_the_move_did(deployment, tracker, board, told):
    """The row's own answer, which the panel shows and the shell prints."""
    ref = _asked_for(deployment, tracker, board)
    _merged_and_held(ref, "failure")

    out = _act("card_move", project=ROOM, issue=ref, column="done")

    assert out.ok and out.data["event"] == "delivered" and out.data["delivered"] is True, out
    assert out.data["recorded"] is True and "pending" not in out.data, out.data


def test_the_panels_drag_into_done_is_the_same_act(deployment, tracker, board, told):
    """The board's drag sends the column by the board's own name, not the key the note names."""
    ref = _asked_for(deployment, tracker, board)
    _merged_and_held(ref, "failure")

    out = _act("card_move", project=ROOM, issue=ref, column="Done")

    assert out.ok and out.data["event"] == "delivered", out.message
    assert _where(ref) == ("closed", "completed", "done")
    assert told[-1] == (KEY, _announced(ref)), told


def test_a_board_that_calls_its_done_something_else_still_takes_the_command_on_the_card(
        deployment, tracker, board, told, monkeypatch):
    """The note names the neutral key, which no board renames: the command on the card works on a
    board whose Done is called something else, and so does a drag there by the board's own name."""
    from beeverforge.adapters.board_db import connect

    with connect(write=True) as conn:
        conn.execute("UPDATE columns SET name = 'Concluído' WHERE project = ? AND key = 'done'",
                     (ROOM,))
    by_note, by_name = _asked_for(deployment, tracker, board), _asked_for(deployment, tracker, board)
    note = _merged_and_held(by_note, "failure")
    _merged_and_held(by_name, "timeout")

    ran = _as_written(note, monkeypatch, by_note)
    dragged = _act("card_move", project=ROOM, issue=by_name, column="Concluído")

    assert ran.exit_code == 0, ran.output
    assert dragged.ok and dragged.data["event"] == "delivered", dragged.message
    assert _where(by_note) == _where(by_name) == ("closed", "completed", "done")


def test_the_card_is_delivered_once_and_a_second_move_is_refused(deployment, tracker, board,
                                                                  told):
    ref = _asked_for(deployment, tracker, board)
    _merged_and_held(ref, "failure")
    assert _act("card_move", project=ROOM, issue=ref, column="done").ok

    again = _act("card_move", project=ROOM, issue=ref, column="done")

    assert not again.ok and again.code == "conflict", again.message
    assert told.count((KEY, _announced(ref))) == 1, told


# ── 2. refused for every other card ───────────────────────────────────────────────────────────

def _nothing_moved(ref: str, *, before: tuple, rows: int, told: list, heard: int) -> None:
    assert _where(ref) == before, "the refused move moved the card"
    assert len(_history(ref).rows) == rows, "the refused move recorded a transition"
    assert len(told) == heard, told


def test_a_card_whose_pull_request_did_not_merge_is_refused(deployment, tracker, board, told):
    """Parked in Needs Action by its job before any merge — the column the watch holds a card in,
    and the record says no merge."""
    ref = _asked_for(deployment, tracker, board)
    assert _settle(ref, JobState.ON_HOLD, "the gates failed twice") == "on_hold"
    before, rows = _where(ref), len(_history(ref).rows)

    out = _act("card_move", project=ROOM, issue=ref, column="done")

    assert not out.ok and out.code == "conflict", out.message
    assert "factory's column" in out.message and "holds no merge" in out.message, out.message
    _nothing_moved(ref, before=before, rows=rows, told=told, heard=0)


def test_a_merged_card_its_deploy_is_still_watching_is_refused(deployment, tracker, board, told):
    """In review after the merge: the watch is still looking, and its outcome will settle it."""
    ref = _asked_for(deployment, tracker, board)
    _settle(ref, JobState.MERGED, after_merge.delivered_when_deployed(DEPLOY))
    _the_job_tells_it_merged(ref)
    before, rows = _where(ref), len(_history(ref).rows)

    out = _act("card_move", project=ROOM, issue=ref, column="done")

    assert not out.ok, out.message
    assert "is in 'In review', which is not where that deploy holds a card" in out.message, (
        out.message)
    _nothing_moved(ref, before=before, rows=rows, told=told, heard=1)


def test_a_held_card_a_job_took_up_again_is_refused(deployment, tracker, board, told):
    """A job started on the card after the watch held it (`start`, by hand) moves it with its
    progress marks, which the record does not hold: the column says a job has it, and that is
    asked before the record, whose latest move is still the watch's park."""
    ref = _asked_for(deployment, tracker, board)
    _merged_and_held(ref, "failure")
    assert tracker.set_state(ref, JobState.IMPLEMENTING) is True
    before, rows = _where(ref), len(_history(ref).rows)

    out = _act("card_move", project=ROOM, issue=ref, column="done")

    assert not out.ok and "which is not where that deploy holds a card" in out.message, (
        out.message)
    _nothing_moved(ref, before=before, rows=rows, told=told, heard=1)


def test_a_held_card_a_job_waits_on_is_answered_not_delivered(deployment, tracker, board, told,
                                                              monkeypatch):
    """The engine is asked, as for a parked card's queueing: a job waiting on the card is answered
    by its own verb, never left holding a delivered card."""
    from beeverforge.actions import catalog

    async def a_job_waits(project, issue):
        return catalog._JobOnTheCard(running=True, waiting_on="a person's merge",
                                     answer_it="merge")

    monkeypatch.setattr(catalog, "_job_on_the_card", a_job_waits)
    ref = _asked_for(deployment, tracker, board)
    _merged_and_held(ref, "failure")
    before, rows = _where(ref), len(_history(ref).rows)

    out = _act("card_move", project=ROOM, issue=ref, column="done")

    assert not out.ok and "answer it with `merge` first" in out.message, out.message
    _nothing_moved(ref, before=before, rows=rows, told=told, heard=1)


def test_a_merged_card_at_a_production_gate_is_refused(deployment, tracker, board, told):
    """A chain's last stage is a production gate a person releases: its merge is the job's telling
    and its park the box's `staged`, never the job's settle and the watch's park."""
    from beeverforge.contracts.run import HandedBack

    ref = _asked_for(deployment, tracker, board)
    _the_job_tells_it_merged(ref)
    acts._the_worker_applies(ROOM, ref, f"handed-back-{ref}", RunResult(
        ticket_id=ref, state=JobState.AWAITING_PROD_APPROVAL,
        handed_back=[HandedBack(state=JobState.AWAITING_PROD_APPROVAL)]))
    assert _where(ref)[2] == "needs_action"
    before, rows = _where(ref), len(_history(ref).rows)

    out = _act("card_move", project=ROOM, issue=ref, column="done")

    assert not out.ok and "is not that deploy" in out.message, out.message
    _nothing_moved(ref, before=before, rows=rows, told=told, heard=1)


def test_a_merged_card_whose_promotion_failed_is_refused(deployment, tracker, board, told):
    """A chain's stage that failed after the merge parks the card in Needs Action as the watch
    does, but its merge is the job's telling and its park the box's: production is still ahead of
    it, and a person's word does not skip it."""
    from beeverforge.contracts.run import HandedBack

    ref = _asked_for(deployment, tracker, board)
    _the_job_tells_it_merged(ref)
    acts._the_worker_applies(ROOM, ref, f"handed-back-{ref}", RunResult(
        ticket_id=ref, state=JobState.FAILED,
        handed_back=[HandedBack(state=JobState.FAILED, reason="staging smoke test failed")]))
    assert _where(ref)[2] == "needs_action"
    before, rows = _where(ref), len(_history(ref).rows)

    out = _act("card_move", project=ROOM, issue=ref, column="done")

    assert not out.ok and "is not that deploy" in out.message, out.message
    _nothing_moved(ref, before=before, rows=rows, told=told, heard=1)


def test_the_workflow_settles_a_card_merged_only_where_its_watched_deploy_is_the_last_stage():
    """THE ONE SETTLE THE GATE TRUSTS (`reading.held_by_its_deploy`): the job's `merged` settle,
    by the workflow, followed by the watch's park. Parsed from the workflow's own source, not
    searched: every `_settle` names its state as a `JobState` member, `JobState.MERGED` is settled
    once, under `if deploy_is_last:`, and `settle_ticket` runs from `_settle` and the watch's
    `_the_last_stage` alone, the second settling only Done or a hold."""
    import ast

    from beeverforge.runtime.temporal import workflow
    from tests.the_tree_read_once import parsed

    tree = parsed(workflow.__file__)
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    def member(node) -> str:
        return (node.attr if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id == "JobState" else "")

    def enclosing(node, kind):
        while node in parent:
            node = parent[node]
            if isinstance(node, kind):
                return node
        return None

    def under_deploy_is_last(node) -> bool:
        while node in parent:
            node = parent[node]
            if isinstance(node, ast.If) and isinstance(node.test, ast.Name) \
                    and node.test.id == "deploy_is_last":
                return True
        return False

    settles = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
               and isinstance(n.func, ast.Attribute) and n.func.attr == "_settle"]
    assert settles and all(len(n.args) > 1 and member(n.args[1]) for n in settles), (
        "a `_settle` names its state by something other than a `JobState` member")
    merged = [n for n in settles if member(n.args[1]) == "MERGED"]
    assert len(merged) == 1 and under_deploy_is_last(merged[0]), (
        "the workflow settles a card merged where its watched deploy is not the last stage")

    runs = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute) and n.func.attr == "execute_activity"
            and n.args and isinstance(n.args[0], ast.Name) and n.args[0].id == "settle_ticket"]
    assert sorted(enclosing(n, ast.AsyncFunctionDef).name for n in runs) == [
        "_settle", "_the_last_stage"]
    [last_stage] = [n for n in ast.walk(tree)
                    if isinstance(n, ast.AsyncFunctionDef) and n.name == "_the_last_stage"]
    [state] = [n.value for n in ast.walk(last_stage) if isinstance(n, ast.Assign)
               and [getattr(t, "id", "") for t in n.targets] == ["state"]]
    assert isinstance(state, ast.IfExp) and {member(state.body), member(state.orelse)} == {
        "DONE", "ON_HOLD"}


def test_a_held_card_moved_since_is_no_longer_the_watchs_to_deliver(deployment, tracker, board,
                                                                    told):
    """Queued again by hand after the watch held it: a new job's card, not the watch's."""
    ref = _asked_for(deployment, tracker, board)
    _merged_and_held(ref, "failure")
    assert _act("card_move", project=ROOM, issue=ref, column="TO-DO").ok

    out = _act("card_move", project=ROOM, issue=ref, column="done")

    assert not out.ok and "'TO-DO'" in out.message, out.message
    assert _where(ref)[0] == "open"


def test_a_deployment_that_keeps_no_record_says_so_and_moves_nothing(deployment, tracker, board,
                                                                     told, monkeypatch):
    ref = _asked_for(deployment, tracker, board)
    board.set_column(issue=ref, issue_url="", name="Needs Tech Intervention")
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "null")

    out = _act("card_move", project=ROOM, issue=ref, column="done")

    assert not out.ok and "keeps no record" in out.message, out.message
    assert _where(ref) == ("open", "", "needs_action") and told == []


def test_a_person_who_may_not_act_on_the_floor_is_refused(deployment, tracker, board, told):
    """`card_move`'s own authority: an admin, on the floor — a product-scoped credential is not."""
    ref = _asked_for(deployment, tracker, board)
    _merged_and_held(ref, "failure")

    out = _act("card_move", who=ASKER, product=True, project=ROOM, issue=ref, column="done")

    assert not out.ok and out.code == "denied", out.message
    assert _where(ref) == ("open", "", "needs_action")


# ── 3. a close never records merged work as withdrawn ────────────────────────────────────────

def _opened_by_product(project, tracker, board) -> str:
    """A card the product role opened from a request, asked for by ASKER — whose close goes through
    the role's own path (`_by_the_product_role`)."""
    from beeverforge.product.authoring import ticket_body

    return _asked_for(project, tracker, board, body=ticket_body(
        described="an export button on the list", reported_by=ASKER, source="chat"))


def _the_floors_close(ref: str):
    return _act("card_close", project=ROOM, issue=ref, reason="it is live, the pipeline lied")


def _the_product_views_close(ref: str):
    """The card's own control on the product view, pressed by the person who asked for it."""
    return _act("product_withdraw_card", who=ASKER, product=True, project=ROOM, number=ref,
                reason="it is live, the pipeline lied")


@pytest.mark.parametrize("opened,close", [
    (_asked_for, _the_floors_close),
    (_opened_by_product, _the_floors_close),
    (_opened_by_product, _the_product_views_close),
], ids=["the board's close, the door's path", "the board's close, the product role's path",
        "the product view's close"])
def test_a_merged_card_held_by_its_deploy_closes_as_delivered(deployment, tracker, board, told,
                                                               opened, close):
    from beeverforge.actions.catalog import card_view

    ref = opened(deployment, tracker, board)
    _merged_and_held(ref, "timeout")
    # THE CONTROL SAYS THE WORD THE CLOSE WILL RECORD (#534), before it is pressed
    view = card_view(deployment, tracker, board, ref, opened_by="")
    assert "as delivered" in view["words"]["ask_close"], view["words"]["ask_close"]

    out = close(ref)

    assert out.ok and out.data["delivered"] is True, out.message
    assert "as delivered" in out.message, out.message
    assert _where(ref)[:2] == ("closed", "completed"), "merged work was recorded as withdrawn"
    assert (KEY, _announced(ref)) in told, told
    assert not [t for t in told if "will not be built" in t[1]], told


@pytest.mark.parametrize("back_to", [("TO-DO",), ("TO-DO", "Backlog")],
                         ids=["queued again", "back in the backlog"])
def test_a_merged_card_moved_back_closes_as_its_control_said_and_is_never_removed(
        deployment, tracker, board, told, back_to):
    """The close control and the close ask ONE reading (`_closes_delivered`): a merged card a
    person moved back to the queue, or on to the backlog, is said to close as delivered and does —
    and it is never removed, which would delete shipped work or close it as not delivered."""
    from beeverforge.actions.catalog import card_view

    ref = _opened_by_product(deployment, tracker, board)
    _merged_and_held(ref, "failure")
    for column in back_to:
        assert _act("card_move", project=ROOM, issue=ref, column=column).ok
    view = card_view(deployment, tracker, board, ref, opened_by="request")
    assert "as delivered" in view["words"]["ask_close"], view["words"]["ask_close"]

    removed = _act("card_remove", project=ROOM, issue=ref, reason="not needed")
    dropped = _act("product_withdraw_card", who=ASKER, product=True, project=ROOM, number=ref,
                   reason="not needed", remove="true")

    for out in (removed, dropped):
        assert not out.ok and "pull request merged" in out.message, out.message
    assert _where(ref)[0] == "open"

    out = _act("card_close", project=ROOM, issue=ref, reason="tidying the board")

    assert out.ok and out.data["delivered"] is True, out.message
    assert _where(ref)[:2] == ("closed", "completed")


def test_a_card_whose_pull_request_did_not_merge_still_closes_as_withdrawn(
        deployment, tracker, board, told):
    """The other side, so the test above cannot pass on a close that calls everything delivered."""
    ref = _asked_for(deployment, tracker, board)
    assert _settle(ref, JobState.ON_HOLD, "the gates failed twice") == "on_hold"

    out = _act("card_close", project=ROOM, issue=ref, reason="not needed any more")

    assert out.ok and out.data["delivered"] is False, out.message
    assert _where(ref)[:2] == ("closed", "not_planned")
    assert (KEY, _announced(ref)) not in told, told


def test_without_a_record_the_column_decides_as_before(deployment, tracker, board, told,
                                                       monkeypatch):
    ref = _asked_for(deployment, tracker, board)
    _merged_and_held(ref, "failure")
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "null")

    out = _act("card_close", project=ROOM, issue=ref, reason="tidying the board")

    assert out.ok and out.data["delivered"] is False, out.message


# ── 4. the record's two readings ──────────────────────────────────────────────────────────────

def _row(event: str, *, by: str = "the workflow", **facts):
    from beeverforge.lifecycle.record import Row

    return Row(card="9", seq=0, event_id="", event=event, by=by, facts=facts)


def _history_of(*rows):
    from dataclasses import replace

    from beeverforge.lifecycle.record import History

    return History(rows=tuple(replace(r, seq=i) for i, r in enumerate(rows, 1)))


_SETTLE = _row("merged", job_state="merged", note="Merged — the job is done …")
_TELLING = _row("merged", pr_url=PR, stages_follow=True, note="")
_PARK = _row("parked", job_state="on_hold", note="The staging deploy failed …")


@pytest.mark.parametrize("rows,merged,held", [
    ((), False, False),
    ((_row("pr_opened", by="the job"),), False, False),
    ((_SETTLE, _TELLING, _PARK), True, True),
    ((_SETTLE, _PARK, _TELLING), True, True),
    ((_SETTLE, _PARK, _row("promised", by="the product role")), True, True),
    # the watch is still looking
    ((_SETTLE, _TELLING), True, False),
    # a park the job made before any merge
    ((_row("pr_opened", by="the job"), _PARK), False, False),
    # a box's merge, then a park: not the settle the job writes when the deploy is the last stage
    ((_row("merged", by="the job", job_state="merged"), _PARK), True, False),
    # the job's own failure parked it after its merge (`mark_needs_action`), not the watch
    ((_SETTLE, _row("parked", job_state="failed")), True, False),
    # held, then queued again by a person
    ((_SETTLE, _PARK, _row("promoted", by="Rob (via panel)")), True, False),
    # a later change opened, and not merged
    ((_SETTLE, _PARK, _row("pr_opened", by="the job")), False, False),
    # delivered, then reopened: its work starts again
    ((_SETTLE, _row("delivered", job_state="done"), _row("reopened", by="Rob (via panel)")),
     False, False),
], ids=["no record", "a pull request open", "told, then held", "held, then told",
        "a promise after the park", "still watched", "parked before a merge", "a box's merge",
        "a failure parked it", "queued again", "a later change open", "reopened"])
def test_the_record_says_whether_it_merged_and_whether_its_deploy_holds_it(rows, merged, held):
    from beeverforge.lifecycle import reading

    history = _history_of(*rows)

    assert reading.its_pull_request_merged(history) is merged
    assert reading.held_by_its_deploy(history) is held


def test_the_note_says_merged_and_being_looked_at_and_names_no_act_for_a_person():
    """CHANGED BY T3: the note asked a person to move the card into Done; the platform delivers it
    itself when a later green run contains the merge. A person's move into Done still delivers it
    (the rows above): the note names that act for whoever runs the factory only."""
    with_card = after_merge.not_deployed("staging", "failure", 30, project="acme", issue="12")
    without = after_merge.not_deployed("staging", "timeout", 30)
    said, _, operator = with_card.partition(after_merge.OPERATOR)

    assert said.startswith("The change is merged. The staging deploy failed")
    assert "not on staging" in said and "card_move" not in said
    assert "card_move -p acme -i 12" in operator
    assert "was not seen to finish within 30 minutes" in without
