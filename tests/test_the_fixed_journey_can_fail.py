"""What the fixed journey (`tests/journey/`) reads at the end of a leg finds what it looks for, and a
red journey stops a merge and a release (#35). A green journey says that nothing was found; these say
that something would have been. The journey itself is CI's job `journey` (`make journey`)."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import sys
from pathlib import Path

import pytest
import yaml

from beeverforge.memory import store
from beeverforge.observability import logs
from tests.journey import across, bed, records, run

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("text", [
    "It stopped.\nTraceback (most recent call last):\n  File x",
    "It had stopped on: KeyError: 'x'",
    "Stopped on ApplicationError, tried again",
])
def test_an_exception_told_to_a_person_is_found(text):
    assert across.told_an_exception(["All is well.", text])


@pytest.mark.parametrize("text", [
    "Warning: this card touches the invoices.",
    "The check failed:\n\n    $ pytest -q\n    E  KeyError: 'x'\n\nIt is being mended.",
])
def test_plain_words_and_the_projects_own_output_are_not(text):
    assert not across.told_an_exception([text])


def _logged(level: int) -> str:
    """A line as the worker writes it: through the deployment's own format."""
    line = logging.LogRecord("beeverforge.worker", level, __file__, 1, "BEEVERFORGE_X broke", (), None)
    return logs._UTC(logs.FORMAT).format(line)


def test_an_error_line_of_the_worker_or_the_engine_is_found():
    broke, warned = _logged(logging.ERROR), _logged(logging.WARNING)
    engine = 'time=2026-12-24T10:00:00 level=ERROR msg="shard lost"'
    expected = 'time=2026-12-24T10:00:00 level=ERROR msg="unable to add metrics baggage to gRPC trailer"'

    found = across.unexpected_errors({"worker": f"{warned}\n{broke}",
                                      "engine": f"{expected}\n{engine}"})

    assert found == [f"worker: {broke}", f"engine: {engine}"]


#: as the engine wrote it, on a query whose asker had gone
_NO_TRAILER = ('level=ERROR msg="ContextMetadataInterceptor: Failed to set trailer" '
               'error="rpc error: code = Internal desc = transport: SendHeader called multiple times" '
               'fullMethod=/temporal.server.api.historyservice.v1.HistoryService/QueryWorkflow')


def test_the_engines_trailer_line_of_a_query_nobody_waits_for_is_expected():
    assert across.unexpected_errors({"engine": _NO_TRAILER}) == []


@pytest.mark.parametrize(("seen", "instead"), [
    ("Failed to set trailer", "Failed to set header"),
    ("SendHeader called multiple times", "the connection is draining"),
    ("HistoryService/QueryWorkflow", "HistoryService/RecordWorkflowTaskStarted"),
])
def test_a_line_that_differs_from_the_expected_trailer_line_is_found(seen, instead):
    other = _NO_TRAILER.replace(seen, instead)

    assert other != _NO_TRAILER
    assert across.unexpected_errors({"engine": other}) == [f"engine: {other}"]


def _read(tmp_path, monkeypatch, *, cards, events=(), jobs=(), requirements=None):
    board, metrics = tmp_path / "board.db", tmp_path / "metrics.db"
    with sqlite3.connect(board) as db:
        db.executescript(
            "create table cards(project, ref, title, body, state, closed_reason, column_key);"
            "create table columns(project, key); create table removed_cards(project, ref);"
            "create table links(project, parent_ref, child_ref);")
        db.executemany("insert into columns values ('acme', ?)",
                       [(k,) for k in ("backlog", "todo", "in_progress", "needs_action", "done")])
        db.executemany("insert into cards values ('acme', ?, ?, ?, ?, ?, ?)", cards)
    with sqlite3.connect(metrics) as db:
        db.execute("create table metrics(pk, sk, ts, kind, data)")
        db.executemany("insert into metrics values ('acme', ?, ?, 'card_transition', ?)", [
            (str(n), "2999-01-01T00:00:00Z", json.dumps({"ticket": ref, "extra": {"event": event}}))
            for n, (ref, event) in enumerate(events)])
    monkeypatch.setattr(store, "read", lambda *a, **k: [])
    rules = records.read("acme", board_db=board, metrics_db=metrics,
                         requirements=requirements or {}, jobs=list(jobs))
    return {name.split()[0]: rule["broken"] for name, rule in rules.items() if rule["broken"]}


def _card(ref, column, *, state="open", title=None, body="", why=""):
    return ref, title or f"card {ref}", body, state, why, column


def test_a_board_in_order_breaks_no_rule(tmp_path, monkeypatch):
    assert _read(tmp_path, monkeypatch, jobs=["1"], events=[("1", "pr_opened")],
                 cards=[_card("1", "in_progress"),
                        _card("2", "done", state="closed", why="completed")]) == {}


@pytest.mark.parametrize(("rule", "given"), [
    ("I1", {"cards": [_card("1", "in_progress")]}),
    ("I1", {"cards": [_card("1", "done", state="closed")], "jobs": ["1"]}),
    ("I2", {"cards": [_card("1", "todo", body="---\ndepends_on: ['9']\n---\n")]}),
    ("I3", {"cards": [_card("1", "todo", body="Executes **REQ-0001**")],
            "requirements": {"0001-x.md": "- **Status:** dropped"}}),
    ("I4", {"cards": [_card("1", "todo", state="closed")]}),
    ("I6", {"cards": [_card("1", "needs_action")], "events": [("1", "question_asked")]}),
    ("I11", {"cards": [_card("1", "todo")], "events": [("1", "pr_opened")]}),
    ("I11", {"cards": [], "events": [("1", "pr_opened")]}),
    ("I12", {"cards": [_card("1", "needs_action")], "events": [("1", "stopped")]}),
    ("I15", {"cards": [_card("1", "todo", title="Same"), _card("2", "todo", title="same")]}),
])
def test_each_rule_of_the_records_finds_what_breaks_it(tmp_path, monkeypatch, rule, given):
    assert rule in _read(tmp_path, monkeypatch, **given)


def test_a_question_that_was_chased_still_waits(tmp_path, monkeypatch):
    from beeverforge.memory import ledger

    asked = ledger.Loop(kind=ledger.CARD_QUESTION, subject="1", state=ledger.CHASED)
    monkeypatch.setattr(ledger, "fold", lambda events: [asked])

    assert _read(tmp_path, monkeypatch, cards=[_card("1", "needs_action")],
                 events=[("1", "question_asked")]) == {}


def test_every_rule_is_shown_broken_above():
    shown = {mark.args[1][n][0] for mark in
             test_each_rule_of_the_records_finds_what_breaks_it.pytestmark
             for n in range(len(mark.args[1]))}
    assert shown == {name.split()[0] for name in records.RULES}


def test_an_engine_that_cannot_be_fetched_is_said_and_fails_the_run(monkeypatch, tmp_path, capsys):
    def no_network():
        raise RuntimeError("the download did not answer")

    monkeypatch.setattr(run, "fetch_engine", no_network)
    monkeypatch.setattr(run.sys, "argv", ["run"])
    monkeypatch.setenv("JOURNEY_RUNS", str(tmp_path))

    assert run.main() != 0
    assert "the download did not answer" in capsys.readouterr().out


#: A dev server as CI saw it: it could not take one of its own ports, says so, says its name all the
#: same, answers, and dies. The next one takes its ports.
_ENGINE = """#!{python}
import pathlib, socket, sys, time
again = pathlib.Path("{home}/started").exists()
pathlib.Path("{home}/started").touch()
s = socket.create_server(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])))
if not again:
    print('level=ERROR msg="Failed to start gRPC listener" error="bind: address already in use"')
print("Temporal Server:      localhost", flush=True)
time.sleep(30)
"""


def test_an_engine_that_could_not_listen_is_started_again(monkeypatch, tmp_path):
    program = tmp_path / "temporal"
    program.write_text(_ENGINE.format(python=sys.executable, home=tmp_path))
    program.chmod(0o755)
    monkeypatch.setattr(bed, "engine", lambda: str(program))
    monkeypatch.setattr(bed.os, "environ", dict(bed.os.environ))
    b = bed.Bed(tmp_path)
    try:
        b.start_engine()
        assert "Failed to start" in (tmp_path / "engine-1.log").read_text()
        assert "Failed to start" not in (tmp_path / "engine.log").read_text()
    finally:
        b.stop()


def test_a_leg_whose_engine_is_gone_still_says_why_it_failed(monkeypatch, tmp_path, capsys):
    class Gone:
        worker = True

        def __init__(self, home, **_):
            self.home = home

        def start_worker(self):
            raise TimeoutError("the worker did not come in 60 s")

        def waits_for(self):
            raise RuntimeError("Failed client connect: Connection refused")

        def stand_up(self, *_):
            pass

        start_engine = stop = command = stand_up

        def cards(self):
            return {}

        changes = cards

    monkeypatch.setattr(run, "Bed", Gone)
    monkeypatch.setenv("JOURNEY_RUNS", str(tmp_path))

    assert run.one("power")
    said = capsys.readouterr().out
    assert "the worker did not come" in said and "could not be asked: RuntimeError" in said
    assert "---- power" in said


def test_a_red_journey_stops_a_merge_and_the_release_names_the_run_it_relies_on():
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    assert "journey" in jobs["test"]["needs"]
    assert any(step.get("run") == "make journey" for step in jobs["journey"]["steps"])

    night = yaml.safe_load((ROOT / ".github/workflows/nightly-release.yml").read_text())["jobs"]
    assert night["plan"]["outputs"]["ci"] == "${{ steps.ci.outputs.url }}"
    [says] = [step for job in night.values() for step in job.get("steps", [])
              if (step.get("env") or {}).get("CI_RUN") == "${{ needs.plan.outputs.ci }}"]
    assert re.search(r"job \\`journey\\`.*\$CI_RUN", says["run"])
