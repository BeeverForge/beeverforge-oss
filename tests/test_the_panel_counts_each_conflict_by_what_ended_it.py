"""The project's panel and `beeverforge autonomy` say how many conflicts with the base there were and
what ended each one (#1303).

The worker and the attended driver write each record a run leaves
(`test_each_conflict_with_the_base_is_recorded`) to the metrics store, a real SQLite one here.
"""

from __future__ import annotations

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


def test_every_way_a_conflict_ends_has_its_words():
    from beeverforge.observability.autonomy import ENDINGS
    from beeverforge.techlead import voice

    assert {f"ended.{e}" for e in ENDINGS} == {k for k in voice.AUTONOMY if k.startswith("ended.")}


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
