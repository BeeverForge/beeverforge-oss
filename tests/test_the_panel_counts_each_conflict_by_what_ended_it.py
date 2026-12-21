"""The project's panel and `beeverforge autonomy` say how many conflicts with the base there were and
what ended each one (#1303).

The worker and the attended driver write each record a run leaves
(`test_each_conflict_with_the_base_is_recorded`) to the metrics store, a real SQLite one here.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from pathlib import Path
from types import SimpleNamespace

from beeverforge.contracts import ConflictRecord, JobState, RunResult
from tests import test_autonomy_is_read_from_the_record as counted

store = counted.store


def _ran(*ended: str, issue: str = "41", project: str = "acme", event: str = "run-1") -> None:
    """What the worker does with a result a box returned."""
    from beeverforge.runtime.temporal.activities import _the_worker_applies

    _the_worker_applies(project, issue, event, RunResult(
        ticket_id=issue, state=JobState.PR_OPEN,
        conflicts=[ConflictRecord(files=["shared.py"], ended=e, cost_usd=0.5) for e in ended]))


def test_the_project_is_told_how_many_there_were_and_how_each_ended(store):
    _ran("pass", "person")
    _ran("pass", "person")                      # the activity answered twice
    _ran("pass", issue="42", event="run-2")
    _ran("derived", project="loja", event="run-3")

    block = counted._api("acme")["autonomy"]
    assert (block["conflicts"], block["conflicts_ended"]) == (3, {"pass": 2, "person": 1})
    assert "3 time(s) a change did not fit its base" in block["said"]["conflicts"]
    printed = counted._cli("loja")
    assert "1 vez(es) em que uma mudança não coube na base" in printed.stdout
    assert "o comando dos próprios arquivos" in printed.stdout


def test_a_project_that_met_none_is_told_so(store):
    assert "Every change fitted its base" in counted._cli("acme").stdout


def _ways_a_conflict_ends() -> set[str]:
    """Every ending `conflict_record` can write, read from the code that writes them: the string
    literals it assigns to `met.ended` or returns from `_ended`, plus each step the merge step
    appends to `met.steps` (a step that settles a conflict is its ending)."""
    from beeverforge.orchestrator import conflict_record, machine

    def literals_written(source: str) -> set[str]:
        found: set[str] = set()
        for node in ast.walk(ast.parse(textwrap.dedent(source))):
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Attribute) and t.attr == "ended" for t in node.targets):
                found |= {n.value for n in ast.walk(node.value)
                          if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            if isinstance(node, ast.FunctionDef) and node.name == "_ended":
                for ret in ast.walk(node):
                    if isinstance(ret, ast.Return) and ret.value is not None:
                        found |= {n.value for n in ast.walk(ret.value)
                                  if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "append"
                    and isinstance(node.func.value, ast.Attribute)
                    and node.func.value.attr == "steps"):
                found |= {a.value for a in node.args
                          if isinstance(a, ast.Constant) and isinstance(a.value, str)}
        return found

    return (literals_written(inspect.getsource(conflict_record))
            | literals_written(inspect.getsource(
                machine.JobRunner._a_conflict_gets_a_builder_pass))
            | literals_written(inspect.getsource(
                machine.JobRunner._repair_a_rebase_that_validated_red)))


def test_every_way_a_conflict_ends_has_its_words():
    from beeverforge.observability.autonomy import ENDINGS
    from beeverforge.techlead import voice

    ways = _ways_a_conflict_ends()
    assert ways == set(ENDINGS), (
        f"`conflict_record` can write {sorted(ways)}; the table names {sorted(ENDINGS)}")
    assert {f"ended.{e}" for e in ways} == {k for k in voice.AUTONOMY if k.startswith("ended.")}
    for ending in ways:
        assert {"en", "pt-BR"} <= set(voice.AUTONOMY[f"ended.{ending}"])


def test_the_adr_records_the_bullet_once():
    adr = (Path(__file__).resolve().parents[1] / "docs" / "adr" /
           "0003-autonomous-merge-on-current-base.md").read_text(encoding="utf-8")

    bullet = adr.split("- **Each conflict is recorded**:", 1)[1].split("\n\n", 1)[0]

    assert bullet.count("its cost and its time (`contracts.ConflictRecord`)") == 1
    assert bullet.count("The card's journal carries the line") == 1
    assert "the project's panel and `beeverforge autonomy` count them by what ended them" in bullet


def test_the_autonomy_docstring_names_the_repair_roles_it_has():
    from beeverforge.observability import autonomy

    names = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
    expected = f"the {names[len(autonomy.REPAIR_ROLES)]} repair roles"
    assert expected in (autonomy.__doc__ or "")


def test_the_integrator_pass_is_counted_as_conflict_repair():
    from beeverforge.orchestrator import machine

    tree = ast.parse(textwrap.dedent(inspect.getsource(
        machine.JobRunner._a_conflict_gets_a_builder_pass)))
    tags = {node.args[1].value for node in ast.walk(tree)
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "_count"
            and len(node.args) > 1 and isinstance(node.args[1], ast.Constant)}
    roles = {n.value for n in ast.walk(tree)
             if isinstance(n, ast.Constant) and isinstance(n.value, str)}

    assert "conflict_repair" in tags and "integrator" in roles


def test_the_merge_watch_conflict_pass_goes_through_the_worker_that_writes_its_rows():
    from beeverforge.runtime.temporal import activities

    tree = ast.parse(textwrap.dedent(inspect.getsource(activities.settle_conflict)))
    called = {node.func.id for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert {"_the_worker_applies", "_run_conflict_pass"} <= called


def test_the_attended_driver_records_them_too(store, monkeypatch):
    from beeverforge import cli

    result = RunResult(ticket_id="41", state=JobState.DONE,
                       conflicts=[ConflictRecord(files=["shared.py"], ended="pass")])
    monkeypatch.setattr(cli, "build_runner", lambda *a, **k: SimpleNamespace(
        run=lambda issue, **kw: result, tracker=None))
    from beeverforge.registry import ProjectRegistry

    cli._drive_one(ProjectRegistry().get("acme"), "41", sandbox="worktree", image="",
                   review=False)
    assert counted.measure()["conflicts_ended"] == {"pass": 1}
