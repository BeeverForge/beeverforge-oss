"""#783: a front end of its own was handed none of the server's words, so it kept copies of them.

The page the core serves is handed some at render time (#164). BeeverForge/beeverforge-panel, built
on the API alone, kept two maps from a state to a station that disagreed, a list of the states past
the merge that missed four, and a reason for a rate-limited park that was not the floor's.

WHAT IS PROVEN HERE:

  · `GET /api/v1/vocabulary` answers the words and the deployment's panel name to any credential,
    floor or product, and to nobody without one;
  · every state a job is reported in has a sentence — the states of `JobState`, the ones the
    engine's row says beside them and the ones only a card's journal carries — each read from the
    code that produces it;
  · every kind of ask, deploy outcome, board stage and merge-gate answer is the factory's own list,
    and what the words claim about them (past the merge, where a person may move a card) is what the
    factory does;
  · a job's row says why it needs a person and what it can be answered with, exactly as the inbox
    does about the same job;
  · the committed `vocabulary.json` is the one the code generates, and carries no deployment's name.
"""

from __future__ import annotations

import ast
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from temporalio.client import WorkflowExecutionStatus

from beeverforge.contracts.state import PAST_THE_MERGE, JobState
from beeverforge.floor import ladder, words
from beeverforge.runtime.temporal import view as tv
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "beeverforge"
COMMITTED = ROOT / "docs" / "reference" / "vocabulary.json"


# ── the read ────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def served(monkeypatch):
    for var in ("BEEVERFORGE_PANEL_TOKENS", "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_IDENTITY",
                "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS",
                "BEEVERFORGE_PLATFORM_NAME"):
        monkeypatch.delenv(var, raising=False)
    from beeverforge.api.app import app

    return TestClient(app)


def test_the_read_answers_the_committed_words_and_the_deployments_name(served, monkeypatch):
    committed = json.loads(COMMITTED.read_text(encoding="utf-8"))

    plain = served.get("/api/v1/vocabulary").json()
    monkeypatch.setenv("BEEVERFORGE_PLATFORM_NAME", "Acme Floor")
    named = served.get("/api/v1/vocabulary").json()

    assert plain.pop("brand") == "BeeverForge" and named.pop("brand") == "Acme Floor"
    assert plain == named == committed


def test_every_credential_reads_it_and_nobody_without_one(served, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "the-operator")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKENS", "the-analyst:bia")

    for credential in ("the-operator", "the-analyst"):
        got = served.get("/api/v1/vocabulary",
                         headers={"Authorization": f"Bearer {credential}"})
        assert got.status_code == 200, (credential, got.text)
    assert served.get("/api/v1/vocabulary").status_code == 401


def test_the_committed_words_are_the_ones_the_code_generates():
    from beeverforge.api import vocabulary

    assert COMMITTED.read_text(encoding="utf-8") == vocabulary.render(), (
        f"docs/reference/vocabulary.json is stale — write it again: {vocabulary.COMMAND}")


def test_the_committed_words_carry_no_deployments_name(monkeypatch, tmp_path):
    from beeverforge.api import vocabulary

    monkeypatch.setenv("BEEVERFORGE_PLATFORM_NAME", "Acme Floor")
    assert vocabulary.main([str(tmp_path / "words.json")]) == 0

    written = (tmp_path / "words.json").read_text(encoding="utf-8")
    assert "Acme Floor" not in written and "brand" not in json.loads(written)


# ── every state a job is reported in ────────────────────────────────────────────────────────────

def test_every_state_of_a_job_has_a_sentence():
    assert {state.value for state in JobState} <= set(words.STATES)


def _written_states() -> set[str]:
    """Every state the package writes on a card's journal by its name: the third argument of
    `record_ending`, and what follows `"state"` in a call of `_pf_emit`."""
    found: set[str] = set()
    for path in sorted(PACKAGE.rglob("*.py")):
        for node in ast.walk(parsed(path)):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            args = [a.value if isinstance(a, ast.Constant) else None for a in node.args]
            if name == "record_ending" and len(args) > 2 and isinstance(args[2], str):
                found.add(args[2])
            if name == "_pf_emit" and "state" in args:
                after = args[args.index("state") + 1:][:1]
                found.update(a for a in after if isinstance(a, str))
    return found


@pytest.mark.whole_tree
def test_every_state_a_card_journal_is_written_with_has_a_sentence():
    written = _written_states()

    assert {"sizing", "splitting", "dismissed", "merged", "closed", "done"} <= written, (
        f"the walker no longer sees the writers it exists to police: {sorted(written)}")
    assert written <= set(words.STATES), sorted(written - set(words.STATES))


def _spoken(expression: ast.expr) -> set[str]:
    """The state words an expression can come to: its string constants, but for what is handed to a
    call (`act.get("state")` names a key, not a state)."""
    if isinstance(expression, ast.Constant):
        return {expression.value} if isinstance(expression.value, str) else set()
    if isinstance(expression, ast.Call):
        return set()
    return {word for child in ast.iter_child_nodes(expression) if isinstance(child, ast.expr)
            for word in _spoken(child)}


def test_every_state_the_engines_row_can_say_has_a_sentence():
    said: set[str] = set()
    [function] = [node for node in ast.walk(parsed(PACKAGE / "runtime" / "temporal" / "view.py"))
                  if isinstance(node, ast.AsyncFunctionDef) and node.name == "_domain_state"]
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "state":
            said |= _spoken(node.value)
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
            said |= _spoken(node.value.elts[0])
    # `gone` is the one word no row carries: `_enriched` drops the workflow that aged out
    said -= {"gone"}

    assert {"running", "on_hold", "merging", "awaiting_your_merge", "awaiting_prod_approval",
            "failed", "done"} <= said, f"the walker no longer sees the row's states: {sorted(said)}"
    assert said <= set(words.STATES), sorted(said - set(words.STATES))


def test_every_station_a_state_stands_at_is_on_the_line():
    stations = [key for key, *_rest in words.STATIONS]
    standing = {station for station, _now in words.STATES.values() if station}

    assert standing <= set(stations), sorted(standing - set(stations))
    assert [key for key, _label, _what, two_stage in words.STATIONS if two_stage] == ["planning"]


def test_a_state_past_the_merge_is_the_factorys_own_answer():
    published = words.published()["states"]
    past = {row["key"] for row in published if row["past_the_merge"]}

    assert past == set(PAST_THE_MERGE)
    assert {row["station"] for row in published if row["past_the_merge"]} == {"merge"}


def test_a_merge_wait_is_said_in_the_engines_own_words():
    from beeverforge.runtime.temporal.vocabulary import merge_wait_note

    assert words.STATES["merging"][1].endswith(merge_wait_note(True))
    assert words.STATES["awaiting_your_merge"][1].endswith(merge_wait_note(False))


# ── the other lists ─────────────────────────────────────────────────────────────────────────────

def test_every_kind_of_ask_has_a_label():
    [function] = [node for node in ast.walk(parsed(PACKAGE / "floor" / "ladder.py"))
                  if isinstance(node, ast.FunctionDef) and node.name == "need_kind"]
    kinds = {word for node in ast.walk(function) if isinstance(node, ast.Return)
             for word in _spoken(node.value)}

    assert kinds == set(words.NEEDS)


def test_every_deploy_outcome_a_row_can_carry_is_worded():
    assert set(words.DEPLOYS) == {"deploying", *tv._DEPLOY_LABEL.values()}


def test_the_gate_answers_are_the_ones_a_gate_offers_and_each_is_an_action():
    from beeverforge import actions

    gate = {"state": "awaiting_your_merge",
            "action": {"kind": "merge_wait", "can_review": True, "can_address": True}}
    offered = {o["key"]: o["label"] for o in ladder.answers_offered(gate)}

    assert offered == {key: label for key, (label, _doing) in words.GATE_ANSWERS.items()}
    assert set(offered) <= set(actions.names())


def test_a_person_may_move_a_card_exactly_where_the_words_say(tmp_path, monkeypatch):
    """`person_moves` against the gate `card_move` and `card_create` ask, on a real board."""
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    from beeverforge.actions.catalog import _operators_column
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board.base import stage_key
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.project import Project, ProviderRef

    project = Project(name="acme", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="local", repo="acme", options={}))
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    board = build_board(project)
    said = {row["key"]: row["person_moves"] for row in words.published()["board_stages"]}

    accepted = {stage_key(board, name): _operators_column(project, board, name)[1] is None
                for name in board.column_names()}

    assert accepted == said


# ── a job's row, and the inbox about the same job ───────────────────────────────────────────────

NOW = datetime.now(UTC)


class _Run:
    def __init__(self, issue: str, *, status=WorkflowExecutionStatus.RUNNING, queries=None,
                 result=None, hours: int = 1):
        self.id, self.run_id, self.status = f"beeverforge-books-{issue}", f"run-{issue}", status
        self.queries, self.outcome = queries or {}, result or {}
        self.start_time, self.close_time = NOW - timedelta(hours=hours), None

    async def memo(self):
        return {"title": "a card"}


class _Engine:
    def __init__(self, *runs: _Run):
        self.runs = {run.id: run for run in runs}

    def list_workflows(self, _query):
        async def listed():
            for run in self.runs.values():
                yield run

        return listed()

    def get_workflow_handle(self, wf_id, run_id=None):
        if wf_id not in self.runs:
            raise RuntimeError(f"workflow not found for ID: {wf_id}")
        run = self.runs[wf_id]

        async def describe():
            return SimpleNamespace(status=run.status, run_id=run.run_id)

        async def query(name, *_a, **_k):
            return run.queries.get(getattr(name, "__name__", str(name)))

        async def result():
            return run.outcome

        return SimpleNamespace(describe=describe, query=query, result=result)


def _park(**action):
    return {"awaiting_action": action}


#: One job of every shape that asks for a person, and two that ask for nothing.
RUNS = (
    _Run("1", queries=_park(kind="impediment", state="on_hold", note="no criteria")),
    _Run("2", queries=_park(kind="rate_limit", state="paused")),
    _Run("3", queries=_park(kind="decision", state="on_hold",
                            decision={"question": "A or B?", "options": [{"key": "A"}]})),
    _Run("4", queries={"awaiting_merge": {"auto": False, "can_review": True, "pr_url": "u"}}),
    _Run("5", queries={"awaiting_merge": {"auto": False, "adjusts_left": 0, "pr_url": "u"}}),
    _Run("6", queries={"awaiting_approval": True}),
    _Run("7", hours=30),                                         # running at no gate: wedged
    _Run("8"),                                                   # running, asking nothing
    _Run("9", status=WorkflowExecutionStatus.COMPLETED, result={"state": "merged"}),
)


@pytest.fixture
async def listed(monkeypatch):
    """`(rows, inbox items)` of `RUNS`, through the real `view.list_jobs` and the real inbox."""
    from beeverforge.api import app

    tv._answered()
    tv._state_cache.clear()
    tv.forget_jobs()
    engine = _Engine(*RUNS)

    async def connect():
        return engine

    monkeypatch.setattr(tv, "connect", connect)
    monkeypatch.setattr(app, "_temporal", lambda: (tv, "engine.example:7233", "default"))
    rows = await tv.list_jobs(engine, "default")
    items = await app.inbox()
    yield {row["issue"]: row for row in rows}, {item["issue"]: item for item in items}
    tv.forget_jobs()
    tv._state_cache.clear()
    tv._answered()


async def test_a_jobs_row_says_what_the_inbox_says_about_it(listed):
    rows, items = listed

    assert sorted(items) == ["1", "2", "3", "4", "5", "6", "7"]
    for issue, item in items.items():
        assert rows[issue]["need"] == item["kind"], issue
        assert rows[issue]["options"] == item.get("options", []), issue
    assert [rows[i]["need"] for i in sorted(items)] == [
        "impediment", "rate_limit", "decision", "merge", "merge", "approval", "wedged"]
    assert [[o["key"] for o in rows[i]["options"]] for i in sorted(items)] == [
        ["resume", "skip"], [], [], ["merge", "review", "adjust", "discard"],
        ["merge", "discard"], [], ["stop"]]


async def test_a_job_nobody_is_asked_about_says_neither(listed):
    rows, _items = listed

    for issue in ("8", "9"):
        assert (rows[issue]["need"], rows[issue]["options"]) == (None, None), issue


async def test_the_jobs_read_carries_both(listed):
    from beeverforge.api import read_models

    rows, _items = listed

    body = read_models.EngineJobsRead.model_validate({"jobs": list(rows.values())}).model_dump(
        exclude_unset=True)

    by_issue = {job["issue"]: job for job in body["jobs"]}
    assert by_issue["4"]["need"] == "merge" and by_issue["4"]["options"][0]["key"] == "merge"
    assert {"need", "options"} <= set(read_models.EngineJob.model_fields)
