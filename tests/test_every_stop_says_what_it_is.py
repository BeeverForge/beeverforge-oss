"""A job that stops says what its stop IS, as data, and whoever acts on it reads that and no sentence.

A stop was a sentence. Whoever had to act on one read it back with a table of expressions, so what a
stop was taken for hung on the words a team had given a check or a vendor had put in an error: a
gate called "rate-limit tests" that failed was tried again as a service out of breath. The place
that stops a job knows what happened, and now it says it: a code of the one registry
(`contracts/stop.py`), the cause as data, and what was tried.

    the registry   each kind is whole, and its ways are words the factory has
    the whole tree every place that stops a job gives a code; none is made up, none is unused
    the readers    the code decides, and a misleading word decides nothing
    the sentences  what people read of each kind, in both languages, is what it was
    the job        its park publishes the entry; one begun before this publishes none, and replays
"""

from __future__ import annotations

import ast
import functools
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Replayer, Worker

import tests.test_a_failing_check_is_read_for_what_it_is as ci
import tests.test_walking_skeleton as skeleton
from beeverforge.contracts import JobState, Manifest, RunResult, ValidationResult
from beeverforge.contracts import stop as stops
from beeverforge.runtime.temporal.workflow import JobParams, JobWorkflow
from beeverforge.techlead import voice
from beeverforge.techlead.classify import (
    CLASSES,
    TRANSIENT,
    UNKNOWN,
    classify,
    one_try,
    remedy_for,
    typed,
    unanswered,
)
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "beeverforge"

# ═══ the registry ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize("kind", stops.KINDS.values(), ids=lambda k: k.code)
def test_a_kind_is_whole(kind):
    assert kind.what and kind.what[0].islower() and not kind.what.endswith(".")
    assert kind.first in stops.WHO
    assert kind.goes_on in stops.WAYS_ON
    assert kind.may_try in stops.TRIES
    assert kind.cause in (*CLASSES, stops.AS_SAID)
    assert kind.stage in ("", "agent", "setup")
    assert not kind.detail or kind.detail in voice.DETAIL or kind.cause == "requirement"
    assert not kind.why or kind.why in voice.REMEDY


@pytest.mark.parametrize("kind", stops.KINDS.values(), ids=lambda k: k.code)
def test_what_is_tried_and_the_place_follow_from_the_kind(kind):
    # what a tool said decides what may be tried, and only then
    assert (kind.may_try == stops.BY_ITS_CAUSE) == (kind.cause == stops.AS_SAID)
    if kind.ends:
        assert kind.may_try == stops.NOTHING and kind.lane == stops.ENDED
    elif kind.may_try == stops.NOTHING:
        assert kind.lane == stops.GIVEN_UP
    elif kind.may_try == stops.UNTIL_IT_PASSES:
        assert kind.lane == stops.KEPT and kind.first == stops.FACTORY
    else:
        assert kind.lane == stops.KEPT_UNTIL_SOMEBODY_IS_ASKED
    if kind.goes_on == stops.BY_ITSELF:
        assert kind.first in (stops.FACTORY, stops.TECH_LEAD)


def test_an_entry_leaves_out_what_is_empty_and_cuts_what_is_long():
    made = stops.of(stops.GATES_RED, tried={"repair": 2, "pass": 0}, check=["lint", "test"],
                    file=None, value="x" * 999, exit=0)
    assert made.tried == {"repair": 2}
    assert made.data == {"check": "lint, test", "value": "x" * (stops.CHARS - 1) + "…",
                         "exit": "0"}


def test_the_entry_is_handed_over_whole_and_read_back():
    made = stops.of(stops.CHECKS_RED, tried={"repair": 2}, check="build")
    told = stops.told(made, tried={"run_again": 1, "repair": 1, "pass": 0})
    assert told == {
        "code": "checks-red", "what": "the pull request's checks are red after the repairs",
        "acts_first": "tech_lead", "may_try": "once_from_the_work",
        "lane": "kept_until_somebody_is_asked", "goes_on": "resume", "data": {"check": "build"},
        "tried": {"repair": 3, "run_again": 1}}
    assert stops.heard(told) == made.model_copy(update={"tried": {"repair": 3, "run_again": 1}})
    assert stops.told(None) is None
    for nothing in (None, {}, "text", {"code": 7}, {"code": "gates-red", "tried": "x"}):
        assert stops.heard(nothing) is None


# ═══ the whole tree ═════════════════════════════════════════════════════════════════════════════

#: The states a job is in while it works, or when it ended well. Any other is a stop.
NO_STOP = {JobState.PR_OPEN, JobState.MERGED, JobState.DONE, JobState.SPLIT,
           JobState.CLAIMED_ELSEWHERE, JobState.DOCUMENTS_READY, JobState.TODO, JobState.READY,
           JobState.CI_WAITING, JobState.STAGING_DEPLOYING,
           JobState.SPEC_VALIDATION, JobState.PREPARING, JobState.PLANNING, JobState.IMPLEMENTING,
           JobState.VALIDATING, JobState.REPAIRING, JobState.REVIEWING,
           JobState.STAGING_VERIFYING, JobState.PROD_RELEASING, JobState.PROD_VERIFYING,
           JobState.ROLLING_BACK}
#: Where the package makes jobs up: its doubles, and its tests of an adapter.
ASIDE = ("testing/", "conformance/")
#: The one door whose state and stop are its callers': each call of it is read instead.
THE_DOOR = "_hold"


def _name(node) -> str:
    return getattr(node, "attr", "") or getattr(node, "id", "")


def _stops_in(tree: ast.Module) -> list[tuple[int, str, ast.expr | None, ast.Call | None]]:
    """`(line, function, what says which stop it is or None, the call)` for each place of a module
    that stops a job: a `_hold`, a result built in a state that is a stop (or in one it was handed),
    and a result whose state is set to one."""
    states = {s.name for s in NO_STOP}
    found = []

    def a_stop(value: ast.expr) -> bool:
        named = [n.attr for n in ast.walk(value)
                 if isinstance(n, ast.Attribute) and _name(n.value) == "JobState"]
        return not named or any(n not in states for n in named)

    def visit(node, inside: str, block: list[ast.stmt] | None) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            inside = node.name
        if isinstance(node, ast.Call):
            given = {k.arg: k.value for k in node.keywords if k.arg}
            if (isinstance(node.func, ast.Attribute) and node.func.attr == THE_DOOR) or (
                    _name(node.func) == "RunResult" and inside != THE_DOOR
                    and "state" in given and a_stop(given["state"])):
                found.append((node.lineno, inside, given.get("stop"), node))
        if isinstance(node, ast.Assign):
            pairs = [(t, node.value) for t in node.targets]
            for target, value in list(pairs):
                if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple):
                    pairs += list(zip(target.elts, value.elts, strict=True))
            if any(isinstance(t, ast.Attribute) and t.attr == "state" and "JobState." in
                   ast.unparse(v) and a_stop(v) for t, v in pairs):
                said = next((s.value for s in block or () if isinstance(s, ast.Assign) and any(
                    isinstance(t, ast.Attribute) and t.attr == "stop" for t in s.targets)), None)
                found.append((node.lineno, inside, said, None))
        for field, value in ast.iter_fields(node):
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    visit(child, inside, value if field in ("body", "orelse", "finalbody")
                          and isinstance(value, list) else block)

    visit(tree, "<module>", None)
    return found


def _codes_of(expr: ast.expr | None, tree: ast.Module, inside: str,
              seen: frozenset = frozenset()) -> tuple[set[str], bool]:
    """The registry's names `expr` can give, through the module's own helpers, tables and fields,
    and whether it hands on the stop of another result."""
    names: set[str] = set()
    passed = False
    for node in ast.walk(expr) if expr is not None else ():
        if isinstance(node, ast.Attribute) and _name(node.value) == "stops" and node.attr.isupper():
            names.add(node.attr)
        elif isinstance(node, ast.Attribute) and node.attr == "stop":
            passed = True
        elif isinstance(node, ast.Name | ast.Attribute) and (key := _name(node)) not in seen:
            behind = []
            for other in ast.walk(tree):
                if isinstance(other, ast.FunctionDef) and other.name == key and key != THE_DOOR:
                    behind.append(other)
                elif isinstance(other, ast.Assign) and any(_name(t) == key for t in other.targets):
                    behind.append(other.value)
            # a name is followed where it can be a stop's: a helper, a table, a field, a local
            if key.lstrip("_").startswith(("stop", "what_stopped", "HOLDS")) or "_stop" in key:
                for value in behind:
                    got, on = _codes_of(value, tree, inside, seen | {key})
                    names |= got
                    passed = passed or (on and not got)
    return names, passed


@functools.cache
def _the_package() -> tuple:
    """`(file, line, function, codes, passed on, the call)` for every stop of the package."""
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        rel = path.relative_to(PACKAGE).as_posix()
        if rel.startswith(ASIDE):
            continue
        text = path.read_text(encoding="utf-8")
        if "JobState" not in text and THE_DOOR not in text:
            continue
        tree = parsed(path)
        for line, inside, expr, call in _stops_in(tree):
            codes, passed = _codes_of(expr, tree, inside)
            found.append((rel, line, inside, frozenset(codes), passed, call))
    return tuple(found)


def _by_code(name: str) -> stops.Kind | None:
    return stops.KINDS.get(getattr(stops, name, ""))


def test_a_state_is_a_stop_or_it_is_said_not_to_be():
    """A state added to the enum is a stop until somebody writes it down as none."""
    assert {s.value for s in JobState} - {s.value for s in NO_STOP} == {
        "on_hold", "needs_refinement", "blocked", "failed", "paused", "skipped",
        "needs_workflow_change", "awaiting_prod_approval"}


@pytest.mark.whole_tree
def test_every_place_that_stops_a_job_gives_a_code():
    found = _the_package()
    assert len(found) > 95, f"only {len(found)} places were found: the walk does not see them"
    mute = [f"{rel}:{line} in {inside}" for rel, line, inside, codes, passed, _ in found
            if not codes and not passed]
    assert not mute, ("these places stop a job and do not say what kind of stop it is "
                      "(`stop=stops.of(stops.…)`, contracts/stop.py):\n  " + "\n  ".join(mute))


@pytest.mark.whole_tree
def test_no_place_gives_a_code_the_registry_does_not_have():
    made_up = [f"{rel}:{line} stops.{name}" for rel, line, _, codes, _, _ in _the_package()
               for name in codes if _by_code(name) is None]
    assert not made_up, "\n  ".join(made_up)


@pytest.mark.whole_tree
def test_no_kind_of_stop_is_one_nothing_stops_on():
    given = {_by_code(name).code for *_, codes, _, _ in _the_package() for name in codes
             if _by_code(name)}
    unused = set(stops.KINDS) - given
    assert not unused, f"no place stops a job on {sorted(unused)}: the registry has them for nothing"


@pytest.mark.whole_tree
def test_what_a_stop_carries_has_a_name_the_registry_knows():
    """`data` and `tried` are read by name, so a name is one of a short list, and each is used."""
    data, tried = set(), set()
    for path in sorted(PACKAGE.rglob("*.py")):
        if "stops.of(" not in (text := path.read_text(encoding="utf-8")) and "_a_stop(" not in text:
            continue
        for node in ast.walk(parsed(path)):
            if isinstance(node, ast.Call) and (
                    _name(node.func) == "_a_stop" or ast.unparse(node.func) == "stops.of"):
                data |= {k.arg for k in node.keywords if k.arg} - {"tried", "note"}
                for k in node.keywords:
                    if k.arg == "tried" and isinstance(k.value, ast.Dict):
                        tried |= {key.value for key in k.value.keys}
            if isinstance(node, ast.FunctionDef) and node.name == "_what_it_tried":
                tried |= {key.value for d in ast.walk(node) if isinstance(d, ast.Dict)
                          for key in d.keys}
    assert data == stops.DATA
    assert tried == stops.TRIED


@pytest.mark.whole_tree
def test_a_cause_declared_beside_a_code_is_the_kinds_own():
    """Two answers to one question, on one line: a hold that declares its class and gives a code
    whose class is another would be read as one thing by the box and another by an older worker."""
    words = {"TREE": "tree", "ENVIRONMENT": "environment", "UNKNOWN": UNKNOWN, "GATE": "gate",
             "REQUIREMENT": "requirement", "CAUSE_CODE": "code",
             "CAUSE_ENVIRONMENT": "environment", "CAUSE_REQUIREMENT": "requirement"}
    looked = 0
    for rel, line, _, codes, _, call in _the_package():
        declared = next((words[_name(k.value)] for k in (call.keywords if call else ())
                         if k.arg == "hold_cause" and _name(k.value) in words), None)
        for name in codes if declared else ():
            looked += 1
            assert _by_code(name).cause == declared, (
                f"{rel}:{line} declares {declared!r} beside {name}, which is "
                f"{_by_code(name).cause!r}")
    assert looked > 15, f"only {looked} declarations were compared"


def test_the_walk_sees_a_stop_that_says_nothing():
    """The guard, on a module of its own: each shape of a stop with no code, and with one."""
    tree = ast.parse(
        "HOLDS = {'a': stops.CONFLICT}\n"
        "class R:\n"
        "    _push_stop = stops.BRANCH_MOVED\n"
        "    def _stop_of(self):\n"
        "        return stops.of(stops.GATES_RED)\n"
        "    def run(self, result, state):\n"
        "        self._hold(t, o, 'why', JobState.ON_HOLD)\n"                           # 7
        "        RunResult(state=JobState.FAILED)\n"                                    # 8
        "        RunResult(state=state)\n"                                              # 9
        "        result.state, result.note = JobState.ON_HOLD, 'x'\n"                   # 10
        "        RunResult(state=JobState.MERGED)\n"
        "        self._hold(t, o, 'why', JobState.ON_HOLD, stop=self._stop_of())\n"     # 12
        "        self._hold(t, o, 'why', s, stop=stops.of(self._push_stop))\n"          # 13
        "        RunResult(state=JobState.BLOCKED, stop=_a_stop(p, HOLDS[k]))\n"        # 14
        "        RunResult(state=JobState.SKIPPED, stop=result.stop)\n"                 # 15
        "        RunResult(state=JobState.SKIPPED, stop=stops.of(stops.NO_SUCH))\n"     # 16
        "    def other(self, result):\n"
        "        result.state = JobState.ON_HOLD\n"                                     # 18
        "        result.stop = stops.of(stops.CHECKS_RED)\n")
    said = {line: _codes_of(expr, tree, inside) for line, inside, expr, _ in _stops_in(tree)}
    assert {n for n, (codes, passed) in said.items() if not codes and not passed} == {7, 8, 9, 10}
    assert {n: codes for n, (codes, _) in said.items() if codes} == {
        12: {"GATES_RED"}, 13: {"BRANCH_MOVED"}, 14: {"CONFLICT"}, 16: {"NO_SUCH"},
        18: {"CHECKS_RED"}}
    assert said[15] == (set(), True)
    assert _by_code("NO_SUCH") is None


def test_the_reference_lists_the_registry_as_it_is():
    text = (ROOT / "docs" / "reference" / "stops.md").read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.startswith("| `")]
    assert rows == [f"| `{k.code}` | {k.what} | `{k.first}` | `{k.may_try}` | `{k.lane}` | "
                    f"`{k.goes_on}` |" for k in stops.KINDS.values()]


# ═══ the sentences ══════════════════════════════════════════════════════════════════════════════

ON_HOLD, REFINE, BLOCKED = "on_hold", "needs_refinement", "blocked"
PR = "https://forge.example/pr/1"
#: The sentence each kind stops on, as its place writes it: `(code, state, note, the class the place
#: declares beside it)`. What a person is told after it is what the words of it gave.
SENTENCES: list[tuple[str, str, str, str]] = [
    (stops.REQUIRED_GATE_MISSING, ON_HOLD, "this project declares no `test` validation, and the "
     "platform's floor requires it. Nothing was run. The next tick picks it up.", ""),
    (stops.PROFILE_UNREAD, ON_HOLD, "the manifest declares `profile: regulated` and no such "
     "profile exists. Looked in: a. Available here: none", ""),
    (stops.PROFILE_GATE_MISSING, ON_HOLD, "this project's profile (`regulated`) names a gate role "
     "no layer defines — `high`: `dast`.", ""),
    (stops.PROMPT_BUDGET_UNREAD, ON_HOLD, "BEEVERFORGE_PROMPT_BUDGET is 'lots', which is neither a "
     "number of bytes nor `off`", ""),
    (stops.OPEN_CHANGE_UNREAD, ON_HOLD, "could not read from GitHub whether `beeverforge/12` "
     "already has an open pull request (HTTP 502), so nothing was run", ""),
    (stops.OPEN_CHANGE_UNREAD, ON_HOLD, "could not read from GitHub whether `beeverforge/12` "
     "already has an open pull request (403 Forbidden), so nothing was run", ""),
    (stops.NOT_A_SPEC, REFINE, "the card has no objective", ""),
    (stops.BRANCH_HELD, ON_HOLD, "`b` is checked out in another working tree, at `/x`: free it "
     "with `git worktree remove /x`", "tree"),
    (stops.BOX_HOST_SILENT, ON_HOLD, "the Docker daemon did not remove the leftover box 'x' within "
     "120 s, twice, so no work began.", ""),
    (stops.WORKSPACE_UNPREPARED, "failed", "setup: `npm ci` exited 1", "project"),
    (stops.WORKSPACE_UNPREPARED, "failed", "setup: `npm ci` exited 1\nconnection reset by peer",
     ""),
    (stops.DELIVERY_UNDECIDED, ON_HOLD, "what this card delivers cannot be decided", "environment"),
    (stops.WORKSPACE_UNREAD, ON_HOLD, "the job's workspace could not be asked", "environment"),
    (stops.PLANNER_BROKE_THE_WORKSPACE, ON_HOLD, "the job's workspace became unreadable", UNKNOWN),
    (stops.PLANNER_WROTE, ON_HOLD, "the planner wrote to the workspace (src/rate_limit.py)",
     UNKNOWN),
    (stops.PLANNER_OVER_TIME, ON_HOLD, "the planner hit the box's wall-clock wall", UNKNOWN),
    (stops.PLANNER_GAVE_NO_OPTION, REFINE, "the planner blocked but proposed no options — refine "
     "the ticket or split it", ""),
    (stops.TOO_LARGE, REFINE, "ticket too large — SPLIT NEEDED: two things", ""),
    (stops.DECISION_NEEDED, BLOCKED, "decision needed — which of the two?", ""),
    (stops.USAGE_LIMIT, "paused", "rate limited — resumes after 3pm", ""),
    (stops.LIMIT_OUTLASTED, ON_HOLD, "still rate-limited after 48 auto-resumes", ""),
    (stops.LIMIT_OUTLASTED, ON_HOLD, "still rate-limited during CI repair after 48 resumes", ""),
    (stops.AGENT_REFUSED, ON_HOLD, "agent auth failed", ""),
    (stops.AGENT_STOPPED, ON_HOLD, "agent stopped: the harness exited 1", ""),
    (stops.AGENT_STOPPED, ON_HOLD, "agent stopped: turn cap reached", ""),
    (stops.AGENT_STOPPED, ON_HOLD, "agent stopped: connection reset by peer", ""),
    (stops.AGENT_STOPPED, ON_HOLD, "ci-repair agent stopped: API Error: 529 overloaded", ""),
    (stops.EFFORT_SPENT, ON_HOLD, "effort budget exhausted (90/80 turns) — the pre-flight gate "
     "under-sized this ticket.", ""),
    (stops.COST_CEILING, ON_HOLD, "cost ceiling reached ($9.00 > $5.00) — held for review; split "
     "the ticket or raise max_cost_usd", ""),
    (stops.NOTHING_CHANGED, REFINE, "the run changed nothing", "requirement"),
    (stops.MATERIAL_MISSING, REFINE, "the builder needs the export", "requirement"),
    (stops.PRODUCT_DOCUMENTS_UNREAD, ON_HOLD, "the product's documents could not be read",
     "environment"),
    (stops.SCOPE_TOO_WIDE, REFINE, "the diff changes 9000 lines — past this project's limit of 400."
     " That is more than one changeset a person can review; split it.", ""),
    (stops.GATES_RED, ON_HOLD, "validations failed after 2 repair attempt(s)\n\n`test` exit 1",
     "code"),
    (stops.GATE_OUT_OF_TIME, ON_HOLD, "`test` was stopped after 30 minutes "
     "(`timeouts.gate_minutes` in `.beeverforge/project.yaml` gives it more). It did not say what "
     "it found, so it names no failure of this change to repair", "project"),
    (stops.GATE_DID_NOT_RUN, ON_HOLD, "a gate could not run, so nothing was proven about this "
     "diff: `test` (command not found).", ""),
    (stops.GATE_DID_NOT_RUN, ON_HOLD, "a gate could not run, so nothing was proven about this "
     "diff: `test` (exit 126).", ""),
    (stops.SECRET_ON_THE_FORGE, ON_HOLD, "the secret scan `secrets` finds a secret in commits that "
     "are already on the forge.", "gate"),
    (stops.SECRET_IN_THE_COMMITS, ON_HOLD, "the secret scan `secrets` finds a secret in the "
     "commits of `b`, and a secret that reaches the forge has to be rotated.", ""),
    (stops.PASS_BROKE_A_GATE, ON_HOLD, "suppression-repair 1 broke a gate (coverage?) — needs a "
     "human", ""),
    (stops.PASS_BROKE_A_GATE, ON_HOLD, "review-repair 1 broke a gate", ""),
    (stops.PASS_BROKE_A_GATE, ON_HOLD, "the proof repair broke a gate", ""),
    (stops.NEEDS_A_WORKFLOW_CHANGE, "needs_workflow_change", "this card needs a workflow change "
     "only a person can apply", "requirement"),
    (stops.REVIEW_UNFINISHED, ON_HOLD, "the review did not complete, so no pull request was opened "
     "— the reviewer gave no reason.", ""),
    (stops.AREA_UNKNOWN, ON_HOLD, "knowledge gate — what does `src/pay` do?", ""),
    (stops.DOCUMENTS_NOT_CARRIED, ON_HOLD, "the documents cannot be carried: too many", UNKNOWN),
    (stops.DOCUMENT_NOT_WRITTEN, ON_HOLD, "the run wrote none under `.out/`", UNKNOWN),
    (stops.DOCUMENT_OUT_OF_PLACE, ON_HOLD, "`.out/x.py` may not be filed", UNKNOWN),
    (stops.DOCUMENTS_UNPROVEN, ON_HOLD, "nothing found that they meet every criterion", UNKNOWN),
    (stops.DOCUMENTS_UNFILED, ON_HOLD, "the documents of #12 were not filed: 403", "environment"),
    (stops.BRANCH_MOVED, ON_HOLD, "`b` on the forge has commits this run did not start from — a "
     "person's fix — so this run's push was refused rather than replace them.", ""),
    (stops.MERGE_SET_BY_SOMEBODY, ON_HOLD, f"ana set {PR} to merge by itself once its checks pass, "
     f"so nothing was pushed to it: what this pass wrote would go in under their name.", ""),
    (stops.PUSH_HELD_BACK, ON_HOLD, f"the forge did not say whether a merge is armed on {PR}, so "
     f"nothing was pushed to it.", ""),
    (stops.PUSH_HELD_BACK, ON_HOLD, f"the merge this platform armed on {PR} could not be withdrawn "
     f"(503 Service Unavailable), so nothing was pushed to it.", ""),
    (stops.REBASE_FAILED, ON_HOLD, "could not rebase: couldn't find remote ref main", ""),
    (stops.REBASE_FAILED, ON_HOLD, "could not rebase: could not resolve host: forge.example", ""),
    (stops.CONFLICT, ON_HOLD, f"PR {PR} conflicts with main and cannot be auto-rebased — needs a "
     f"human rebase\n\nWhat was tried: nothing", ""),
    (stops.CONFLICT_WHILE_IT_WAITED, ON_HOLD, f"PR {PR} conflicts with main: a builder pass was "
     f"made and did not resolve it (a.py)", ""),
    (stops.CONFLICT_WHILE_IT_WAITED, ON_HOLD, f"PR {PR} conflicts with main, and the latest `main` "
     f"could not be read (connection refused)", ""),
    (stops.RED_ON_THE_NEW_BASE, ON_HOLD, f"PR {PR} rebased onto main but validations then failed — "
     f"needs a human", ""),
    (stops.MERGE_REFUSED, ON_HOLD, f"PR {PR} could not be merged — needs a human:\nbase branch was "
     f"modified", ""),
    (stops.MERGE_REFUSED, ON_HOLD, "ana approved the merge and the forge refused it:\nprotected "
     "branch hook declined\nClear what is in the way and answer again.", ""),
    (stops.CHECKS_UNREAD, ON_HOLD, "the checks on this pull request could not be read (API rate "
     "limit exceeded), so no repair pass was launched", ""),
    (stops.CHECKS_RED, ON_HOLD, "CI still failing after 2 repair attempt(s) — needs a human",
     "code"),
    (stops.CHECK_NO_PASS_SETTLES, ON_HOLD, "'Linking' must pass before this can merge", "gate"),
    (stops.NO_LOG_TO_ACT_ON, ON_HOLD, "a repair pass was asked for with no failure to act on", ""),
    (stops.NO_COMMENT_TO_ACT_ON, ON_HOLD, "no review comment was sent to an agent — nothing people "
     "wrote on it still stands", ""),
    (stops.SUPPRESSION_ADDED, ON_HOLD, "ci-repair added gate-suppression(s) [noqa] — needs human "
     "review", ""),
    (stops.CHECKS_WEAKENED, ON_HOLD, "ci-repair added a loosening of the project's own checks [x] "
     "— needs human review", ""),
    (stops.CORRECTION_RED, ON_HOLD, "the adjusted change fails the project's gates (`lint` exit 1) "
     "after 2 repair attempt(s). Nothing was pushed", ""),
    (stops.NOT_MERGED_IN_TIME, ON_HOLD, "PR not merged within 14d (CI watch)", ""),
    (stops.AGENT_STILL_RUNNING, ON_HOLD, "what the agent's pass started did not end. The job "
     "stopped there, so that no validation or review ran beside it.", "environment"),
    (stops.WORKER_LOST, ON_HOLD, "the worker running this job went away twice in a row, so it was "
     "not run a third time", "environment"),
    (stops.JOB_FAILED, ON_HOLD, "job errored after retries: activity Heartbeat timed out", ""),
    (stops.JOB_FAILED, ON_HOLD, "job errored after retries: git clone exited 128: could not "
     "resolve host: forge.example", ""),
    (stops.JOB_FAILED, ON_HOLD, "job errored after retries: 'NoneType' has no attribute 'x'", ""),
    (stops.BOX_FAILED, "failed", "box failed: no space left on device", ""),
    (stops.END_TO_END_NOT_STARTED, ON_HOLD, "couldn't dispatch e2e `e2e.yml`: HTTP 503", ""),
    (stops.END_TO_END_UNREAD, ON_HOLD, "couldn't read the e2e run after 5 tries (bad credentials) "
     "— check the bot's Actions access", ""),
    (stops.END_TO_END_LATE, ON_HOLD, "e2e run didn't finish in the watch window — None", ""),
    (stops.END_TO_END_RED, ON_HOLD, "e2e suite is RED — https://forge.example/run/1", ""),
    (stops.NOT_SIZED, REFINE, "pre-flight: can't size this ticket — what is it for?", ""),
    (stops.SPLIT_FAILED, REFINE, "pre-flight judged this too large (x) but the auto-split failed — "
     "split it manually", ""),
]

#: The kinds no remedy is ever said of: the job is over, or it asks its own question and says its
#: own sentence.
SAYS_NO_REMEDY = {
    stops.NOT_CHECKED, stops.NOT_READY, stops.WAITS_FOR_A_CARD, stops.WAITS_UNDECIDED,
    stops.ASKED_FIRST, stops.MERGE_UNANSWERED, stops.NO_PLACE_IN_TIME, stops.CLOSED_OUTSIDE,
    stops.SET_ASIDE, stops.STAGE_UNVERIFIED, stops.RELEASE_NEEDS_APPROVAL,
    stops.RELEASE_UNANSWERED, stops.RELEASE_TAKEN_BACK}
#: The kinds that ask a question at the merge: what the hourly round says of one is what it said of
#: its words, and nothing is tried by itself while it is asked.
ASKS_AT_THE_MERGE = {
    stops.MERGE_HELD_BY_A_CHECK: "'Linking' must pass before this can merge",
    stops.BEHIND_ITS_BASE: "PR can't auto-merge — it keeps falling behind a busy base",
    stops.FORGE_WILL_NOT_MERGE: "the forge will not merge this pull request as it stands",
    stops.PASS_OVER_TIME: "the agent pass ran past its 6 h limit and was ended"}


#: The kinds a second run meets again, whatever their words would have given: each has always had a
#: code, so there is no older behaviour to keep.
NEVER_RUN_AGAIN = {stops.AGENT_STILL_RUNNING, stops.WORKER_LOST}


def test_every_kind_has_its_sentence_here():
    assert {code for code, *_ in SENTENCES} | SAYS_NO_REMEDY | set(ASKS_AT_THE_MERGE) == set(
        stops.KINDS)


@pytest.mark.parametrize("language", ["en", "pt-BR"])
@pytest.mark.parametrize(("code", "state", "note", "cause"), SENTENCES)
def test_what_people_are_told_of_a_stop_is_what_it_was(code, state, note, cause, language):
    """The code decides and the words are the same ones, in both languages, before any try and
    after one; and the factory tries by itself what it tried."""
    by_its_words = classify(note, state=state, cause=cause)
    entry = typed(stops.of(code), note, cause=cause)
    by_its_code = classify(note, state=state, cause=cause, stop=entry)
    assert by_its_code.code == code
    assert by_its_code.cause == by_its_words.cause
    assert by_its_code.costly == by_its_words.costly
    for tried in (0, 1, 3):
        assert remedy_for(by_its_code, already_tried=tried, language=language) == remedy_for(
            by_its_words, already_tried=tried, language=language)
    for carries_on in (False, True):
        assert one_try(by_its_code, state=state, carries_on=carries_on) == (
            0 if code in NEVER_RUN_AGAIN else
            one_try(by_its_words, state=state, carries_on=carries_on))
    was, now = unanswered(note, cause=cause), unanswered(note, cause=cause, stop=entry)
    assert (was is None, was and was.detail) == (now is None, now and now.detail)


@pytest.mark.parametrize("language", ["en", "pt-BR"])
@pytest.mark.parametrize(("code", "note"), ASKS_AT_THE_MERGE.items())
def test_what_the_round_says_of_a_question_at_the_merge_is_what_it_was(code, note, language):
    asked = classify(note, stop=stops.of(code))
    assert remedy_for(asked, language=language) == remedy_for(classify(note), language=language)
    assert one_try(asked, state=ON_HOLD) == 0
    # …and it is counted under the class the state it stands in gave it
    assert classify(note, state=BLOCKED, stop=stops.of(code)).cause == classify(
        note, state=BLOCKED).cause == "requirement"


# ═══ the readers go by the code ═════════════════════════════════════════════════════════════════

#: Words a team or a person may put in what a stop quotes, each of them one the rules act on.
MISLEADING = ["rate-limit tests", "connection reset regression", "still running e2e",
              "401 unauthorized page", "ticket too large banner"]


@pytest.mark.parametrize("word", MISLEADING)
@pytest.mark.parametrize(("code", "sentence"), [
    (stops.CORRECTION_RED, "the adjusted change fails the project's gates (`{}` exit 1) after 2 "
                           "repair attempt(s)"),
    (stops.AREA_UNKNOWN, "knowledge gate — what does `{}` do?"),
    (stops.CHECKS_WEAKENED, "ci-repair added a loosening of the project's own checks [{}]"),
    (stops.CHECK_NO_PASS_SETTLES, "'{}' must pass before this pull request can merge")])
def test_a_word_a_team_chose_no_longer_decides_what_a_stop_is(code, sentence, word):
    note = sentence.format(word)
    assert classify(note).cause != UNKNOWN, "the word misleads nobody: pick another"
    read = classify(note, stop=stops.of(code))
    assert read.cause == stops.KINDS[code].cause
    assert remedy_for(read).action == "escalate"
    assert unanswered(note, stop=stops.of(code)) is None


def test_what_a_tool_said_is_read_once_where_the_stop_is_made():
    """…and the sentence around it decides nothing after that."""
    entry = typed(stops.of(stops.REBASE_FAILED), "could not rebase: connection reset by peer")
    assert (entry.cause, entry.detail) == (TRANSIENT, "network")
    assert classify("any sentence at all", stop=entry).cause == TRANSIENT
    assert classify("rate limit exceeded", stop=stops.of(stops.REBASE_FAILED)).cause == TRANSIENT, (
        "a tool's words nobody typed are read as they were")
    # a kind with a class of its own takes none from the words
    assert typed(stops.of(stops.GATES_RED), "connection reset").cause == ""
    # …what the place declares of it wins over the words it quotes
    assert typed(stops.of(stops.WORKSPACE_UNPREPARED), "rate limit exceeded",
                 cause="project").cause == "project"
    # …and what was typed is not typed again
    assert typed(entry, "403 forbidden") == entry


def test_a_tool_whose_own_tries_are_spent_is_not_tried_for_hours():
    note = "could not rebase: connection reset, after 3 retries"
    entry = typed(stops.of(stops.REBASE_FAILED), note)
    assert entry.spent
    assert unanswered(note, stop=entry) is None
    assert remedy_for(classify(note, stop=entry)).action == "escalate"
    assert unanswered("could not rebase: connection reset", stop=entry.model_copy(
        update={"spent": False})) is not None


def test_a_stop_with_no_code_or_an_unknown_one_is_read_by_its_words():
    for stop in (None, {}, {"code": "from-a-newer-version"}, stops.Stop(code="from-a-newer-one")):
        read = classify("rate limit exceeded", stop=stop)
        assert (read.cause, read.code) == (TRANSIENT, "")


def test_a_kind_the_registry_says_is_tried_once_is_tried_once_whatever_its_class(monkeypatch):
    """The registry's row is what decides: changed there, every reader follows."""
    import dataclasses

    read = classify("x", stop=stops.of(stops.AREA_UNKNOWN))
    assert one_try(read, state=ON_HOLD) > 0
    assert one_try(read, state=ON_HOLD, tried=[read.cause]) == 0
    monkeypatch.setitem(stops.KINDS, stops.AREA_UNKNOWN, dataclasses.replace(
        stops.KINDS[stops.AREA_UNKNOWN], may_try=stops.NOTHING))
    assert one_try(read, state=ON_HOLD) == 0


def test_the_card_record_is_counted_by_code():
    """The two tables that count parks by class read the stop the card's row kept."""
    import inspect

    from beeverforge.observability import autonomy, query

    for module in (autonomy, query):
        assert 'stop=facts.get("stop")' in inspect.getsource(module)
    entry = typed(stops.of(stops.REBASE_FAILED, base="main"), "connection reset")
    for row in (stops.kept(entry), stops.kept(stops.told(entry))):
        assert row == {"code": "rebase-failed", "data": {"base": "main"}, "cause": "transient",
                       "detail": "network"}, "what the registry says already is kept twice"
        assert classify("what does the ticket too large banner do?", stop=row).cause == TRANSIENT
    assert stops.kept(None) is None and stops.kept({}) is None


# ═══ the box ════════════════════════════════════════════════════════════════════════════════════

repo = skeleton.repo        # the fixture of a project's checkout


def test_the_hold_of_a_run_carries_its_stop_and_hands_its_code_to_the_card(repo, tmp_path):
    runner = skeleton._runner(repo, skeleton.FakeTracker(skeleton._supp_ticket("12")),
                              Manifest(validate={"test": "true"}, recovery_max_attempts=0),
                              tmp_path, agent=skeleton.PartialThenStopAgent())
    held = runner.run("12")
    assert held.state == JobState.ON_HOLD
    assert held.stop.code == stops.AGENT_STOPPED
    assert held.stop.cause, "what the agent said was not read where the stop was made"
    assert [b.stop for b in held.handed_back if b.state == JobState.ON_HOLD] == [held.stop]


def _a_gate(name: str, *, unrunnable: str = "", advisory: bool = False) -> ValidationResult:
    return ValidationResult(name=name, command="x", exit_code=1, passed=False, advisory=advisory,
                            unrunnable=unrunnable)


def _a_runner(repo, tmp_path, **manifest):
    return skeleton._runner(repo, skeleton.FakeTracker(skeleton._supp_ticket("12")),
                            Manifest(validate={"test": "true"}, **manifest), tmp_path)


def test_gates_that_stay_red_say_which_of_three_things_they_are(repo, tmp_path):
    runner = _a_runner(repo, tmp_path, max_cost_usd=5.0)
    red = [_a_gate("lint"), _a_gate("licences", advisory=True)]
    made = runner._stop_of_the_gates(red, 2, "validations failed after 2 repair attempt(s)")
    assert (made.code, made.data, made.tried) == (stops.GATES_RED, {"check": "lint"}, {"repair": 2})
    gone = [_a_gate("test", unrunnable="command not found")]
    made = runner._stop_of_the_gates(gone, 0, "a gate could not run: `test` (command not found)")
    assert (made.code, made.cause) == (stops.GATE_DID_NOT_RUN, "project")

    # the correction a person asked for: the same three, the cost, or its own
    assert runner._stop_of_the_correction(red, 1, 1.0).code == stops.CORRECTION_RED
    spent = runner._stop_of_the_correction(red, 1, 9.0)
    assert (spent.code, spent.data, spent.tried) == (
        stops.COST_CEILING, {"value": "9.00", "limit": "5.00"}, {"repair": 1})
    made = runner._stop_of_the_correction(gone, 0, 9.0)
    assert (made.code, made.cause) == (stops.GATE_DID_NOT_RUN, "project")

    runner._leaked = "the secret scan `secrets` finds a secret"
    assert runner._stop_of_the_gates(red, 1, "x").code == stops.SECRET_ON_THE_FORGE
    assert runner._stop_of_the_correction(red, 1, 9.0).code == stops.SECRET_ON_THE_FORGE


def test_an_agent_that_ended_unfinished_says_whether_its_turns_are_spent(repo, tmp_path):
    runner = _a_runner(repo, tmp_path, effort_budget_turns=80)
    runner._turns = 10
    made = runner._stop_of_the_agent(2)
    assert (made.code, made.data, made.tried) == (stops.AGENT_STOPPED, {}, {"pass": 2})
    runner._turns = 90
    made = runner._stop_of_the_agent(0)
    assert (made.code, made.data) == (stops.EFFORT_SPENT, {"value": "90", "limit": "80"})


def test_a_setup_that_failed_names_its_command_and_whose_it_is(repo, tmp_path):
    from beeverforge.orchestrator.errors import SetupFailed

    runner = _a_runner(repo, tmp_path)
    failed = SetupFailed("setup: `npm ci` exited 1", command="npm ci", exit_code=1)
    held = runner._unprepared(skeleton._supp_ticket("12"), "b", str(failed), cause="repository",
                              setup=failed)
    assert held.stop.data == {"was": "repository", "command": "npm ci", "exit": "1"}
    assert (held.stop.cause, held.stop.tried) == ("project", {"pass": 1})
    held = runner._unprepared(skeleton._supp_ticket("12"), "b", "connection reset by peer",
                              cause="network", failed=failed)
    assert (held.stop.cause, held.stop.tried) == (TRANSIENT, {})


@pytest.mark.parametrize(("secret", "way", "code"), [
    ("found one", "", stops.SECRET_IN_THE_COMMITS), ("", "unread", stops.PUSH_HELD_BACK),
    ("", "theirs", stops.MERGE_SET_BY_SOMEBODY), ("", "", stops.BRANCH_MOVED)])
def test_a_push_that_was_not_made_says_what_stood_in_its_way(repo, tmp_path, monkeypatch, secret,
                                                             way, code):
    from beeverforge.adapters.forge import base
    from beeverforge.adapters.sandbox.base import PushRefused
    from beeverforge.orchestrator import machine

    runner = _a_runner(repo, tmp_path)
    runner._push_stop = "what an earlier push stopped on"
    monkeypatch.setattr(runner, "_a_secret_in_what_is_pushed", lambda *a: secret)
    monkeypatch.setattr(runner, "_head", lambda ws: "abc")
    monkeypatch.setattr(runner, "_tip_that_is_pushed", lambda ws: "abc")
    runner._handed_pr = (PR, "before") if way else None

    def armed(forge, pr):
        raise (base.SomebodyElsesMerge if way == "theirs" else base.MergeInTheWay)("in the way")

    monkeypatch.setattr(machine, "withdraw_before_a_push", armed)

    class Refuses:
        def publish_branch(self, **_):
            raise PushRefused("stale", branch="b")

    runner.sandbox = Refuses()
    runner.forge = SimpleNamespace(push_remote=lambda: "r")
    ws = SimpleNamespace(branch="b", lease="")
    assert runner._publish(skeleton._supp_ticket("12"), ws, "b")
    assert runner._push_stop == code


def test_a_merge_somebody_else_set_is_told_apart_where_it_is_found(monkeypatch):
    from beeverforge.adapters.forge import base

    was = SimpleNamespace(is_open=True, armed=True, ours=False, by="ana")
    monkeypatch.setattr(base, "arming_of", lambda forge, pr: was)
    with pytest.raises(base.SomebodyElsesMerge, match="ana set"):
        base.withdraw_before_a_push(object(), PR)
    monkeypatch.setattr(base, "arming_of", lambda forge, pr: None)
    with pytest.raises(base.MergeInTheWay) as caught:
        base.withdraw_before_a_push(object(), PR)
    assert not isinstance(caught.value, base.SomebodyElsesMerge)


def test_a_box_that_raised_says_what_stopped_it(monkeypatch):
    from beeverforge.runtime import boxed_job

    made = boxed_job._what_stopped_it(RuntimeError("no space left on device"))
    assert (made.code, made.cause) == (stops.BOX_FAILED, "environment")
    monkeypatch.setattr(sys.modules["beeverforge.techlead.classify"], "typed", None)
    made = boxed_job._what_stopped_it(RuntimeError("x"))
    assert (made.code, made.cause) == (stops.BOX_FAILED, "")


def _a_check_only_a_person_settles() -> RunResult:
    """The hold the repair gate makes of a required check a team called "rate-limit tests"."""
    from beeverforge.runtime.repairable import what_to_repair
    from tests.test_a_machine_made_hold_says_its_own_cause import _Forge

    held, _ = what_to_repair(lambda: _Forge("rate-limit tests"), "12", PR)
    return held


def test_checks_that_need_a_person_or_cannot_be_read_say_so(monkeypatch):
    from beeverforge.runtime.repairable import what_to_repair

    held = _a_check_only_a_person_settles()
    assert (held.stop.code, held.stop.data["check"]) == (stops.CHECK_NO_PASS_SETTLES,
                                                         "rate-limit tests")
    monkeypatch.setattr("beeverforge.runtime.repairable.time.sleep", lambda _s: None)

    def refused():
        raise RuntimeError("403 Forbidden")

    held, _ = what_to_repair(refused, "12", PR)
    assert (held.stop.code, held.stop.cause, held.stop.tried) == (
        stops.CHECKS_UNREAD, "environment", {"read": 2})


# ═══ the card's record ══════════════════════════════════════════════════════════════════════════

def test_the_park_a_box_hands_back_is_recorded_with_its_stop(monkeypatch):
    from beeverforge.contracts.run import HandedBack
    from beeverforge.lifecycle import card, handed_back

    seen = []

    def door(project, ref, event, *, facts, **_):
        seen.append(facts)
        return SimpleNamespace(refused="", recorded=True, event_id="e")

    monkeypatch.setattr(card, "transition", door)
    entry = stops.of(stops.BRANCH_MOVED, branch="b")
    for stop in (entry, None):
        handed_back.apply(object(), "12", RunResult(
            ticket_id="12", state=JobState.ON_HOLD, stop=stop,
            handed_back=[HandedBack(state=JobState.ON_HOLD, reason="moved", stop=stop)]))
    assert seen[0]["stop"] == {"code": "branch-moved", "data": {"branch": "b"}}
    assert "stop" not in seen[1]


async def test_the_park_the_workflow_makes_is_recorded_with_its_stop(monkeypatch):
    from temporalio.testing import ActivityEnvironment

    from beeverforge import lifecycle
    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import HoldSyncInput

    seen = []

    def door(project, ref, event, *, facts, **_):
        seen.append(facts)
        return SimpleNamespace(refused="")

    monkeypatch.setattr(lifecycle, "transition", door)
    monkeypatch.setattr(activities, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda name: object()))
    monkeypatch.setattr(activities, "_tracker_for", lambda p: skeleton.FakeTracker(
        skeleton._supp_ticket("12")))
    told = stops.told(stops.of(stops.CHECKS_RED, check="build"))
    for stop in (told, None):
        await ActivityEnvironment().run(activities.mark_needs_action, HoldSyncInput(
            project="p", issue="12", note="x", event_id="e", stop=stop))
    assert seen[0]["stop"] == {"code": "checks-red", "data": {"check": "build"}}
    assert "stop" not in seen[1]


def test_the_hourly_round_is_handed_the_entry_and_goes_by_it():
    """The gatherer needs an engine to run, so what it builds is read in its source; what the round
    makes of it is run."""
    import inspect

    from beeverforge.runtime.temporal import activities
    from beeverforge.techlead import watch

    source = inspect.getsource(activities.techlead_watch)
    assert 'stop=state.get("stop")' in source
    assert "classify(p.note, cause=p.cause, stop=p.stop)" in source
    assert "stop=here.stop if here else None" in source
    assert 'stop=getattr(inp, "stop", None)' in inspect.getsource(activities._do_diagnose)

    def said(stop) -> watch.Finding:
        return next(f for f in watch.watch(watch.FloorState(parked=[watch.Parked(
            ticket="12", hours=9.0, stop=stop,
            note="knowledge gate — what does the rate limit do?")])) if f.ticket == "12")

    assert said(None).resumable is True
    assert said(stops.told(stops.of(stops.AREA_UNKNOWN))).resumable is False


# ═══ who acts on it ═════════════════════════════════════════════════════════════════════════════

def _park(**more) -> dict:
    return {"kind": "impediment", "state": "on_hold", "note": "could not rebase: x",
            "parked_at": "2026-01-01T00:00:00+00:00", "stop": stops.told(
                stops.of(stops.REBASE_FAILED, base="main"), tried={"run_again": 1}), **more}


def test_the_session_is_handed_the_entry_beside_the_sentence():
    from beeverforge.roles import wakes

    job = {"issue": "12", "title": "Pay", "status": "running", "attention": True}
    told, _ = wakes.stops([{**job, "action": _park(note="n" * 5000)}], [],
                          now=datetime(2026, 1, 1, 1, tzinfo=UTC), seen={})
    text = told[0].text
    assert '"code": "rebase-failed"' in text and '"acts_first": "tech_lead"' in text
    assert '"goes_on": "resume"' in text and '"data": {"base": "main"}' in text
    assert '"tried": {"run_again": 1}' in text
    assert text.index('"rebase-failed"') < text.index("nnnn"), "a long note would cut the entry off"
    old, _ = wakes.stops([{**job, "action": _park(stop=None)}], [],
                         now=datetime(2026, 1, 1, 1, tzinfo=UTC), seen={})
    assert "as the factory records it" not in old[0].text


def test_the_classic_diagnosis_is_handed_it_too(monkeypatch):
    from beeverforge.techlead import diagnosis

    monkeypatch.setattr(diagnosis, "_why_its_deploy_failed", lambda *a: "")
    monkeypatch.setattr(diagnosis, "_tracker", lambda p: None)
    said = diagnosis._situation(object(), issue="12", state="on_hold", note="could not rebase",
                                stop=_park()["stop"])
    assert "could not rebase" in said and '"code": "rebase-failed"' in said
    assert "recorded of this stop" not in diagnosis._situation(
        object(), issue="12", state="on_hold", note="could not rebase")


async def test_a_diagnosis_asked_for_is_handed_it(monkeypatch):
    from beeverforge import actions
    from tests.test_the_action_layer import _parked_floor

    park, seen = _park(), {}
    _parked_floor(monkeypatch, [{"project": "demo", "issue": "412", "state": "on_hold",
                                 "attention": True, "action": park}])

    class Job:
        async def query(self, asked):
            return park

    def diagnosed(project, **given):
        seen.update(given)
        return SimpleNamespace(headline="h")

    monkeypatch.setattr("beeverforge.runtime.temporal.view.job_handle", lambda *a: Job())
    monkeypatch.setattr("beeverforge.techlead.diagnosis.diagnose", diagnosed)
    monkeypatch.setattr("beeverforge.contracts.handoff_to_plain", lambda ho, ref="": "analysis")
    out = await actions.perform("diagnose", by=actions.SYSTEM, project="demo", issue="412")
    assert out.ok, out.message
    assert seen["stop"] == park["stop"]


def test_the_conversation_is_handed_it_on_the_jobs_line():
    from beeverforge.techlead.conversation import state_snapshot

    job = {"issue": "12", "title": "Pay", "state": "on_hold", "attention": True}
    said = state_snapshot([{**job, "action": _park()}])
    assert "could not rebase: x" in said and '"code": "rebase-failed"' in said
    assert "as recorded" not in state_snapshot([{**job, "action": _park(stop=None)}])


def test_the_loop_of_plays_reads_the_entry_before_the_words():
    from beeverforge.techlead import loop
    from beeverforge.techlead import stops as kinds

    entry = stops.told(stops.of(stops.AREA_UNKNOWN))
    stop = kinds.Stop(project="p", card="12", where=kinds.PARK, entry=entry,
                      note="knowledge gate — what does the rate limit do?")
    assert kinds.decide(stop).cause == UNKNOWN and kinds.passing(stop) == ""
    import dataclasses
    assert kinds.passing(dataclasses.replace(stop, entry=None)) == "throttled"

    class Row:
        card, stop_record = "12", loop._record_of(stop)
    assert loop.stop_of(Row, "p").entry == entry


def _floor() -> list[dict]:
    row = {"project": "p", "status": "running", "state": "on_hold", "attention": True,
           "start_time": "2026-01-01T00:00:00+00:00"}
    return [{**row, "issue": "1", "action": _park()}, {**row, "issue": "2", "action": _park()},
            {**row, "issue": "3", "action": _park(stop=None)},
            {**row, "issue": "4", "attention": False, "state": "paused", "action": _park(
                kind="rate_limit", stop=stops.told(stops.of(stops.USAGE_LIMIT)))},
            {**row, "issue": "5", "action": {"kind": "merge_wait", "pr_url": PR}},
            {**row, "issue": "6", "status": "completed", "action": _park()},
            {**row, "issue": "7", "project": "other", "action": _park()}]


def test_the_health_answer_counts_the_stops_by_code():
    from beeverforge.observability import factory_health

    check = factory_health.waiting_check({"jobs": _floor()}, factory_health.thresholds(),
                                         datetime(2026, 1, 1, 1, tzinfo=UTC))
    assert check.value["stops"] == {"rebase-failed": 3, "no-code": 1, "usage-limit": 1}
    assert next(iter(check.value["stops"])) == "rebase-failed"


def test_the_list_of_what_is_stopped_counts_them_by_code(monkeypatch):
    from beeverforge.product import blockers

    monkeypatch.setattr(blockers, "SOURCES", {"jobs": lambda f: [
        blockers.Blocker(key="card:1", group=blockers.YOU, what="x", card="1",
                         stop=stops.code_of(_park()["stop"]))]})
    found = blockers.of(SimpleNamespace(name="p", language="en"), jobs=_floor())
    data = found.as_data("en")
    assert data["stops"] == {"rebase-failed": 2, "no-code": 1, "usage-limit": 1}
    assert data["items"][0]["stop"] == "rebase-failed"
    assert blockers.of(SimpleNamespace(name="p", language="en"), jobs=None).stops == {}


# ═══ the workflow ═══════════════════════════════════════════════════════════════════════════════

TQ = "test-every-stop-says-what-it-is"
engine = pytest.mark.owns_its_engine
SAID: list[str] = []


@pytest.fixture
async def env():
    from temporalio.testing import WorkflowEnvironment

    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _to_its_park(env, **params) -> tuple[dict, RunResult, object]:
    """The real job on a pull request whose checks stay red: its repairs are spent and the WATCH
    stops it. What it asks a person, what it ended as, and its history."""
    @activity.defn(name="notify_coordinator_say")
    async def said(inp) -> None:
        SAID.append(str(inp.get("text")))

    SAID.clear()
    ci._reset(ci.RED_BUILD, open_for=99)
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=[m for m in ci.MOCKS if m is not ci.mock_say] + [said]):
        h = await env.client.start_workflow(
            JobWorkflow.run,
            JobParams(project="p", issue="12", merge_deadline_days=3650, **params),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        for _ in range(40):
            parked = await h.query(JobWorkflow.awaiting_action) or {}
            if parked.get("kind") == "impediment":
                break
            await env.sleep(timedelta(minutes=10))
        else:
            raise AssertionError("the job never asked a person")
        await h.signal(JobWorkflow.act_on_impediment, args=["skip", "skip"])
        ended = await h.result()
        return parked, ended, await h.fetch_history()


@engine
async def test_a_parked_job_publishes_its_stop_and_its_end_says_what_it_was(env):
    parked, ended, history = await _to_its_park(env, stops_have_codes=True)
    entry = parked["stop"]
    assert entry["code"] == stops.CHECKS_RED and entry["tried"]["repair"] >= 1
    assert entry["acts_first"] == "tech_lead" and entry["goes_on"] == "resume"
    assert entry["data"]["pull_request"]
    assert "could not identify the cause" not in "\n".join(SAID)
    assert ended.stop.code == stops.SET_ASIDE and ended.stop.data["was"] == stops.CHECKS_RED
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


@engine
async def test_a_job_begun_before_stops_had_a_code_shows_none_and_does_the_same(env):
    """The same commands, one for one, whether its stops have a code or not: nothing is added to a
    history, and the job that says nothing is read by its words."""
    new, _, with_codes = await _to_its_park(env, stops_have_codes=True)
    said = list(SAID)
    old, ended, without = await _to_its_park(env)
    assert old["stop"] is None and ended.stop is None
    apart = ("stop", "parked_at", "wakes_at", "ends_at", "if_skipped")   # the last names its run
    assert {k: v for k, v in old.items() if k not in apart} == {
        k: v for k, v in new.items() if k not in apart}
    assert SAID == said, "what people read changed with the code"

    def commands(history) -> list[str]:
        return [e.WhichOneof("attributes") + ":" + str(
            e.activity_task_scheduled_event_attributes.activity_type.name
            or e.marker_recorded_event_attributes.marker_name)
            for e in history.events if "task_scheduled" in e.WhichOneof("attributes")
            or "marker" in e.WhichOneof("attributes") or "timer_started" in
            e.WhichOneof("attributes")]

    was, now = ([c for c in commands(h) if not c.startswith("workflow_task")]
                for h in (without, with_codes))
    assert was == now and len(was) > 5
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(without)


@engine
async def test_the_job_goes_by_the_code_and_not_by_the_words_around_it(env, monkeypatch):
    """A check a team called "rate-limit tests", on a hold that gives its code and nothing else: by
    its words it is a service out of breath, waited out and run again at an agent's pass a time."""
    import tests.test_a_machine_made_hold_says_its_own_cause as made

    told = []

    @activity.defn(name="mark_needs_action")
    async def marked(inp) -> str:
        told.append(("the board", (inp.get("stop") or {}).get("code")))
        return ""

    @activity.defn(name="diagnose_impediment")
    async def diagnosed(inp) -> bool:
        told.append(("the diagnosis", (inp.get("stop") or {}).get("code")))
        return True

    theirs = made._mocks
    names = ("mark_needs_action", "diagnose_impediment")
    monkeypatch.setattr(made, "_mocks", lambda hold: [
        m for m in theirs(hold) if activity._Definition.must_from_callable(m).name not in names
    ] + [marked, diagnosed])
    hold = _a_check_only_a_person_settles().model_copy(update={"hold_cause": ""})
    seen, _, parked = await made._drive(env, hold)
    assert seen == ["impediment"], f"the job waited out a check only a person settles: {seen}"
    assert len(ci._RUNS) == 1
    assert parked["stop"]["code"] == stops.CHECK_NO_PASS_SETTLES
    assert "passes on its own" not in "\n".join(made.SAID)
    assert told == [("the board", stops.CHECK_NO_PASS_SETTLES),
                    ("the diagnosis", stops.CHECK_NO_PASS_SETTLES)]


async def test_a_question_at_the_merge_is_recorded_with_its_stop(monkeypatch):
    from beeverforge.runtime.temporal import workflow as wf

    moved = []

    async def executed(act, inp, **_):
        moved.append(inp)

    async def asked(*_, **__):
        return "skip", None, True

    job = JobWorkflow()
    monkeypatch.setattr(wf.workflow, "patched", lambda name: True)
    monkeypatch.setattr(wf.workflow, "execute_activity", executed)
    monkeypatch.setattr(job, "_coord_say", asked)
    monkeypatch.setattr(job, "_wait_operator", asked)
    params = JobParams(project="p", issue="12", stops_have_codes=True)
    for kind, code in (("check", stops.MERGE_HELD_BY_A_CHECK), ("behind", stops.BEHIND_ITS_BASE),
                       ("dirty", stops.FORGE_WILL_NOT_MERGE)):
        await job._decide_merge(params, RunResult(ticket_id="12", state=JobState.PR_OPEN,
                                                  pr_url=PR), kind)
        assert moved[-1].stop["code"] == code
        assert job._stopped.stop.data["pull_request"] == PR


@engine
@pytest.mark.parametrize(("box_is_down", "tried"), [(False, {"pass": 1}), (True, {})],
                         ids=["the pass left it", "no pass could be made"])
async def test_a_pass_on_a_conflict_is_counted_only_where_one_was_made(env, box_is_down, tried):
    """The person is told why nothing was made, and the entry does not say that a pass was."""
    import tests.test_a_waiting_pull_request_that_conflicts_gets_one_pass_first as waits

    waits.F.__init__()
    waits.F.resolves, waits.F.box_is_down = False, box_is_down
    _gate, asked = await waits._an_hour_of(env, stops_have_codes=True)
    assert asked["stop"]["code"] == stops.FORGE_WILL_NOT_MERGE
    assert asked["stop"]["tried"] == tried
    assert "What the factory tried" in asked["decision"]["context"]


def test_what_the_job_tried_by_itself_is_counted_where_it_asks_a_person():
    job = JobWorkflow()
    assert job._what_it_tried("impediment") == {"run_again": 0, "pass": 0}
    job._tries, job._tried_once, job._remedied = {"made": 2}, {"unknown"}, {"transient": 1}
    job._lead_passes = 1
    assert job._what_it_tried("impediment") == {"run_again": 4, "pass": 1}
    assert job._what_it_tried("self_healing") == {"run_again": 2}


@pytest.mark.whole_tree
def test_whoever_starts_a_job_says_that_its_stops_have_codes():
    """The field defaults to a history from before it, so a door that forgets it starts jobs whose
    own stops say nothing."""
    made = [(path.relative_to(ROOT).as_posix(), node) for path in sorted(PACKAGE.rglob("*.py"))
            if "JobParams(" in path.read_text(encoding="utf-8") for node in ast.walk(parsed(path))
            if isinstance(node, ast.Call) and _name(node.func) == "JobParams"]
    assert len(made) >= 4
    for rel, node in made:
        given = {k.arg: ast.unparse(k.value) for k in node.keywords if k.arg}
        assert given.get("stops_have_codes") == "True", f"{rel}:{node.lineno}"
