"""A stop wakes the project's tech lead, where the tech lead is a session (#1294, ADR-0061).

  1. what is a stop, and what is not: a job that waits, a job that ended and left its card, a queue
     nobody serves - and never a job that is working, pausing by itself or waiting for its checks;
  2. which stop is told now: each one, then again while it stays, then handed to the operators;
  3. the session: told the stop in the factory's words, with its bench the one place it may edit;
  4. the setting: a fourth word, under which the loop of plays stands down.
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge import roles
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.contracts import tech_lead as authority
from beeverforge.ops import notice
from beeverforge.roles import places, techlead_session
from beeverforge.roles.tool import Act, Done, Tool, arguments
from beeverforge.roles.wakes import AGAIN, CHECKS_LAST, IDLE_LASTS, MOST, Wake, due, stops, worn_out

NOON = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def _job(issue: str, status: str = "running", **row) -> dict:
    return {"issue": issue, "title": f"card {issue}", "status": status, "state": "running", **row}


def _card(number: str, column: str, state: str = "open"):
    return SimpleNamespace(number=number, column=column, state=state, title=f"card {number}")


def _told(jobs, cards, *, now=NOON, seen=None):
    return stops(jobs, cards, now=now, seen=seen or {})


# ── 1. what is a stop ───────────────────────────────

def test_a_job_that_waits_for_somebody_is_a_stop_and_says_what_the_factory_wrote():
    park = {"kind": "impediment", "state": "on_hold", "note": "conflicts with main",
            "parked_at": "2026-12-18T11:00:00+00:00", "failure": "https://bot:s3cret@host"}
    [wake], _ = _told([_job("7", state="on_hold", action=park)], [_card("7", "In progress")])
    assert wake.key == "stop:7:2026-12-18T11:00:00+00:00" and wake.card == "7"
    assert "conflicts with main" in wake.text
    assert "s3cret" not in wake.text, "the whole failure is added later, scrubbed"
    again = {**park, "parked_at": "2026-12-18T11:30:00+00:00"}
    [other], _ = _told([_job("7", state="on_hold", action=again)], [])
    assert other.key != wake.key, "it stopped again: another stop"


def test_a_stop_is_said_to_hold_what_it_holds_and_no_more():
    """A card that waits for somebody holds no place (ADR-0065): told that it stops every other card,
    the session put the project's work aside to free what was free."""
    park = {"kind": "impediment", "state": "on_hold", "note": "x", "parked_at": "t1"}
    [free], _ = _told([_job("7", state="on_hold", action=park, place="waiting")], [])
    assert "holds no place" in free.text and "that depend on it wait" in free.text
    assert "no other card" not in free.text and "keeps its place" not in free.text
    [held], _ = _told([_job("7", state="on_hold", action=park, place="held")], [])
    assert "keeps its place" in held.text and "holds no place" not in held.text
    for where in ("instructions/techlead.md", "limits.py", "techlead_tools.py"):
        said = " ".join((Path(roles.__file__).parent / where).read_text().split())
        assert not re.search(r"place held|lane is free|frees the (?:card's place|lane)|so the next "
                             r"one (?:goes|can go) on|keeps every other card waiting", said), where


@pytest.mark.parametrize("job", [
    _job("7"), _job("7", action=None), _job("7", action={"kind": "rate_limit", "state": "paused"}),
    _job("7", action={"kind": "self_healing"}), _job("7", status="completed", state="merged"),
    _job("7", action={"kind": "merge_wait", "pr": "12", "auto": True})])
def test_a_job_that_works_or_goes_on_by_itself_is_no_stop(job):
    wakes, _ = _told([job], [_card("7", "In progress")])
    assert wakes == []


def test_checks_that_do_not_end_are_a_stop_only_once_they_lasted():
    job = _job("7", action={"kind": "merge_wait", "pr": "12", "auto": True})
    wakes, seen = _told([job], [])
    assert wakes == []
    wakes, seen = _told([job], [], now=NOON + CHECKS_LAST - timedelta(seconds=1), seen=seen)
    assert wakes == []
    [wake], _ = _told([job], [], now=NOON + CHECKS_LAST, seen=seen)
    assert wake.key == "checks:7:12" and "have not ended" in wake.text
    [asked], _ = _told([_job("7", action={"kind": "merge_wait", "pr": "12",
                                          "needs_person": True})], [])
    assert asked.key.startswith("stop:7"), "one that asks a person is a stop at once"


def test_a_job_that_waits_for_the_red_main_line_is_not_told_as_slow_checks():
    """#1294: `#210 "goes on by itself once main is green"` — its checks FAILED, and `_waiting`
    read every merge_wait nobody asked about as slow checks, so the Tech Lead filed a factory
    fault over a card that was never stuck at all."""
    job = _job("7", action={"kind": "merge_wait", "pr": "12", "auto": True, "waits_for_main": True})
    wakes, seen = _told([job], [])
    assert wakes == []
    wakes, _ = _told([job], [], now=NOON + CHECKS_LAST, seen=seen)
    assert wakes == [], "it waits for the main line, not for its own slow checks"


def test_a_job_that_ended_without_delivering_is_a_stop_while_its_card_is_in_a_work_column():
    ended = _job("7", status="completed", state="failed", close_time="t1", note="the box died")
    [wake], _ = _told([ended], [_card("7", "In progress")])
    assert wake.key == "ended:7:t1" and "the box died" in wake.text
    for cards in ([], [_card("7", "Backlog")], [_card("7", "In progress", state="closed")]):
        assert _told([ended], cards)[0] == []
    assert _told([ended, _job("7")], [_card("7", "In progress")])[0] == [], "a newer job has it"


def test_a_queue_nobody_serves_is_a_stop_once_it_lasted():
    cards = [_card("8", "TO-DO"), _card("9", "TO-DO")]
    wakes, seen = _told([], cards)
    assert wakes == []
    [wake], _ = _told([], cards, now=NOON + IDLE_LASTS, seen=seen)
    assert "10 minutes" in wake.text and "2 card(s)" in wake.text and "#8" in wake.text
    assert _told([_job("7")], cards, now=NOON + IDLE_LASTS, seen=seen)[0] == []
    _, forgotten = _told([_job("7")], cards, now=NOON + IDLE_LASTS, seen=seen)
    assert forgotten == {}, "a job ran: the wait is counted from nothing"


def test_the_board_s_own_names_are_read_by_their_key():
    stages = {"Zu erledigen": "todo", "In Arbeit": "in_progress"}
    ended = _job("7", status="completed", state="failed", close_time="t1")
    [wake], _ = stops([ended], [_card("7", "In Arbeit")], now=NOON, seen={}, stages=stages)
    assert wake.key == "ended:7:t1"


# ── 2. which is told now ─────────────────────────────

A, B = Wake("a", "a stopped", "1"), Wake("b", "b stopped", "2")


def test_each_stop_is_told_then_again_while_it_stays_and_never_for_ever():
    told: dict = {}
    assert due([A, B], told, now=NOON) == (A, 0)
    told["a"] = {"times": 1, "at": NOON.isoformat()}
    assert due([A, B], told, now=NOON) == (B, 0), "the one nobody told it yet goes first"
    told["b"] = {"times": 1, "at": NOON.isoformat()}
    assert due([A, B], told, now=NOON + AGAIN - timedelta(seconds=1)) is None
    assert due([A, B], told, now=NOON + AGAIN) == (A, 1)
    told["a"]["times"] = MOST
    assert due([A], told, now=NOON + AGAIN * 9) is None
    assert worn_out([A, B], told) == [A]
    told["a"]["given_up"] = NOON.isoformat()
    assert worn_out([A, B], told) == []


# ── 3. the session ────────────────────────────────

CLI = '''
import json, os, subprocess, sys
argv = sys.argv[1:]
def after(flag): return argv[argv.index(flag) + 1] if flag in argv else ""
name = after("--session-id") or after("--resume")
kept = os.path.join(os.environ["HOME"], ".claude", "projects", "x"); os.makedirs(kept, exist_ok=True)
open(os.path.join(kept, name + ".jsonl"), "a").write("{{}}\\n")
open({here!r} + "/runs.jsonl", "a").write(json.dumps({{"argv": argv, "message": sys.stdin.read()}}) + "\\n")
server = json.load(open(after("--mcp-config")))["mcpServers"]["factory"]
hands = subprocess.Popen([server["command"], *server["args"]], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
hands.stdin.write(json.dumps({{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
    "params": {{"name": "put_aside", "arguments": {{"number": "7"}}}}}}) + "\\n"); hands.stdin.flush()
hands.stdout.readline(); hands.stdin.close(); hands.wait()
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False,
    "result": "It clashed with main. I set it aside.", "total_cost_usd": 0.1, "num_turns": 1}}))
'''


@pytest.fixture()
def project(tmp_path, monkeypatch):
    (tmp_path / "cli.py").write_text(CLI.format(here=str(tmp_path)))
    cli = tmp_path / "claude"
    cli.write_text(f"#!/bin/sh\nexec {sys.executable} {tmp_path}/cli.py \"$@\"\n")
    cli.chmod(0o755)
    view = tmp_path / "cache" / "acme-turns" / "t"
    (view / "docs").mkdir(parents=True), (view / "src" / "shop").mkdir(parents=True)
    made = SimpleNamespace(name="acme", language="en",
                           tech_lead=authority.TechLeadAuthority(mode="session"),
                           product=SimpleNamespace(docs_repo="acme/context", admins=["ana"]))
    agent = ClaudeCodeAdapter()
    agent._pool = []
    sandbox = SimpleNamespace(harness_path=lambda name: str(cli), extra_env=())
    made.module = SimpleNamespace(
        project=made, _techlead_harness=lambda: agent, _docs_at="docs", _missing_sources={},
        context=lambda: SimpleNamespace(available=True, docs_path=str(tmp_path / "cache" / "docs")),
        _workspace=lambda: (sandbox, SimpleNamespace(path=view)), sight=lambda: None,
        release=lambda: None)
    monkeypatch.setattr(places, "shelf", lambda project: tmp_path / "shelf")
    monkeypatch.setattr("beeverforge.product.role.meter", lambda *a, **k: None)

    def put_aside(desk, number: str) -> Done:
        return Done(text="set aside", acts=(Act("skip", on=f"#{number}"),))

    monkeypatch.setattr(techlead_session, "_tools", lambda: (
        Tool("put_aside", "", arguments({"number": {"type": "string"}}), put_aside, writes=True),))
    made.runs = lambda: [json.loads(x) for x in (tmp_path / "runs.jsonl").read_text().splitlines()]
    return made


STOP = Wake("stop:7:t1", "Card #7 is stopped and keeps the place.", "7")


def test_the_session_is_told_the_stop_and_edits_its_bench_alone(project, caplog):
    caplog.set_level("INFO", logger="beeverforge.roles")
    said = techlead_session.wake(project, STOP, module=project.module)
    assert said == "It clashed with main. I set it aside."
    run = project.runs()[0]
    assert "the factory]\nCard #7 is stopped" in run["message"] and "acme" in run["message"]
    bench = (techlead_session.home(project) / techlead_session.BENCH).resolve()
    allowed = run["argv"][run["argv"].index("--allowedTools") + 1:]
    assert allowed[:3] == ["mcp__factory", f"Edit(/{bench}/**)", f"Write(/{bench}/**)"]
    assert run["argv"][run["argv"].index("--tools") + 1] == "Read,Grep,Glob,Edit,Write"
    denied = run["argv"][run["argv"].index("--disallowedTools") + 1].split(",")
    assert "Bash" in denied and "Edit" not in denied
    assert "BEEVERFORGE_TECHLEAD_SESSION project=acme stop=stop:7:t1 told=1 acts=[skip #7]" in (
        caplog.text)


def test_the_same_session_is_told_again_that_it_is_still_so(project):
    techlead_session.wake(project, STOP, module=project.module)
    techlead_session.wake(project, STOP, before=1, module=project.module)
    first, second = project.runs()
    assert "--resume" in second["argv"] and "--session-id" in first["argv"]
    assert "still so, and you were told 1 time(s) before" in second["message"]
    assert "You are the tech lead" not in second["message"]


def test_a_turn_that_was_cut_is_told_so(project):
    techlead_session.wake(project, STOP, again=True, module=project.module)
    assert "cut by a restart" in project.runs()[0]["message"]


def test_the_floor_is_read_and_the_stop_told_is_remembered_across_processes(project, monkeypatch):
    job = _job("7", state="on_hold", action={"kind": "impediment", "parked_at": "t1", "note": "x"})
    ask = {"jobs": [job], "cards": [_card("7", "In progress")]}
    stop, before = techlead_session.next_stop(project, now=NOON, **ask)
    assert (stop.key, before) == ("stop:7:t1", 0)
    techlead_session.wake(project, stop, before=before, module=project.module)
    soon = datetime.now(UTC) + timedelta(minutes=1)
    assert techlead_session.next_stop(project, now=soon, **ask) is None
    later = datetime.now(UTC) + AGAIN + timedelta(minutes=1)
    assert techlead_session.next_stop(project, now=later, **ask)[1] == 1
    gone = techlead_session.next_stop(project, now=later, jobs=[], cards=[])
    assert gone is None
    kept = json.loads((techlead_session.home(project) / "stops.json").read_text())
    assert kept["told"] == {}, "a stop that is gone is forgotten"


def test_a_stop_it_could_not_move_is_handed_to_the_operators_once(project, monkeypatch):
    told: list = []
    monkeypatch.setattr(notice, "notify", lambda project, **k: told.append(k))
    job = _job("7", state="on_hold", action={"kind": "impediment", "parked_at": "t1", "note": "x"})
    ask = {"jobs": [job], "cards": [_card("7", "In progress")]}
    for n in range(MOST):
        techlead_session._told(techlead_session.home(project), STOP, n)
    later = datetime.now(UTC) + AGAIN * 3
    techlead_session.next_stop(project, now=later, **ask)
    techlead_session.next_stop(project, now=later + AGAIN, **ask)
    assert len(told) == 1 and told[0]["card"] == "7" and "looked 4 time" in told[0]["seen"]


def test_nothing_is_told_while_it_works_and_nothing_is_concluded_from_an_unread_board(
        project, monkeypatch):
    from beeverforge.roles.running import one_turn_at_a_time

    job = _job("7", state="on_hold", action={"kind": "impediment", "parked_at": "t1"})
    with one_turn_at_a_time(techlead_session.home(project)):
        assert techlead_session.next_stop(project, now=NOON, jobs=[job], cards=[]) is None
    monkeypatch.setattr(techlead_session, "_the_board", lambda project: (None, None))
    # CHANGED ON PURPOSE (a parked job needs no card): what needs the board is not concluded from
    # one that could not be read: a job that ended, and a queue nobody serves
    ended = _job("8", status="completed", state="failed", close_time="t1")
    assert techlead_session.next_stop(project, now=NOON, jobs=[ended]) is None


def test_the_end_of_the_failure_is_told_with_no_credential_in_it():
    secret = "ghp_" + "a1B2" * 9
    told = techlead_session.with_the_failure(STOP, "x" * 9000 + f"\nfatal: token {secret}\nlast line")
    assert told.key == STOP.key and told.text.endswith("last line") and secret not in told.text
    assert len(told.text) < techlead_session.FAILURE_TOLD + 300
    assert techlead_session.with_the_failure(STOP, "") is STOP


# ── 4. the setting ────────────────────────────────

def test_a_session_is_a_fourth_word_of_the_project_and_no_play_s():
    given = authority.TechLeadAuthority(mode="session", plays={"merge": "on"})
    project = SimpleNamespace(tech_lead=given)
    assert techlead_session.chosen(project) is True
    assert authority.loop_mode(project) == authority.OFF, "one tech lead, not two"
    assert authority.play_mode(project, "merge") == authority.OFF
    assert authority.deadline_skips(project) is False, "a deadline does not skip what it works on"
    with pytest.raises(ValueError):
        authority.TechLeadAuthority(plays={"merge": "session"})
    for word in ("off", "shadow", "on"):
        other = SimpleNamespace(tech_lead=authority.TechLeadAuthority(mode=word))
        assert techlead_session.chosen(other) is False
        assert authority.loop_mode(other) == word
    assert techlead_session.chosen(SimpleNamespace()) is False


# ── 5. the round and the engine ────────────────────────────

def _round(activities) -> dict:
    """What `TechLeadWakeWorkflow` does: the projects to look at, then each one's look."""
    return {name: key for name in asyncio.run(activities.tech_lead_projects())
            if (key := asyncio.run(activities.wake_tech_lead(name)))}


@pytest.fixture()
def floor(monkeypatch, tmp_path):
    """Three projects in a real registry, and an engine that records what is started on it."""
    from beeverforge.contracts.project import Project
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import activities

    registry = ProjectRegistry(tmp_path / "registry.yaml")
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    for name, mode, enabled in (("acme", "session", True), ("other", "on", True),
                                ("asleep", "session", False)):
        registry.add(Project(name=name, repo_path=str(tmp_path / name), enabled=enabled,
                             tech_lead=authority.TechLeadAuthority(mode=mode)))
    started: list = []
    floor = SimpleNamespace(started=started, park={"failure": "boom at line 3"}, busy=False)

    async def start_workflow(run, inp, *, id, task_queue):
        from temporalio.exceptions import WorkflowAlreadyStartedError

        if floor.busy:
            raise WorkflowAlreadyStartedError(id, "TechLeadSessionWorkflow")
        started.append((id, inp))

    async def query(name, rpc_timeout=None):
        if floor.park is None:
            raise RuntimeError("the job is gone")
        return floor.park

    monkeypatch.setattr(activities, "engine_client", lambda: SimpleNamespace(
        start_workflow=start_workflow,
        get_workflow_handle=lambda ident: SimpleNamespace(query=query)))
    asked: list = []
    monkeypatch.setattr(techlead_session, "next_stop",
                        lambda project: asked.append(project.name) or (STOP, 2))
    floor.asked = asked
    floor.round = lambda: _round(activities)
    return floor


def test_a_round_tells_the_stop_to_every_project_whose_tech_lead_is_a_session(floor):
    assert floor.round() == {"acme": STOP.key}
    assert floor.asked == ["acme"], "not where the loop of plays is, nor on a project switched off"
    [(ident, inp)] = floor.started
    assert ident == "techlead-session-acme"
    assert (inp.project, inp.key, inp.card, inp.before) == ("acme", STOP.key, "7", 2)
    assert inp.text.endswith("boom at line 3"), "with why it failed, asked of the job itself"


def test_one_at_a_time_and_a_project_s_trouble_is_its_own(floor, monkeypatch, caplog):
    floor.busy = True
    assert floor.round() == {} and floor.started == []
    floor.busy, floor.park = False, None
    assert floor.round() == {"acme": STOP.key}
    assert floor.started[0][1].text == STOP.text, "told without the failure nobody could read"

    def broken(project):
        raise OSError("the board is down")

    monkeypatch.setattr(techlead_session, "next_stop", broken)
    assert floor.round() == {}
    assert "BEEVERFORGE_TECHLEAD_WAKE_FAILED" in caplog.text


def test_the_worker_holds_the_workflow_and_both_activities():
    from beeverforge.runtime.temporal import worker
    from beeverforge.runtime.temporal.techlead_session import workflow_id

    names = {getattr(a, "__name__", "") for a in worker.WORKER_ACTIVITIES}
    assert {"tech_lead_projects", "wake_tech_lead", "techlead_session_turn"} <= names
    assert workflow_id("acme") == "techlead-session-acme"


def test_a_turn_has_the_time_a_pipeline_takes_and_the_engine_gives_it_more():
    from beeverforge.roles import running, techlead_tools
    from beeverforge.runtime.temporal.techlead_session import CEILING

    # A WAIT INSIDE A TURN IS TWO MINUTES AT MOST (what runs longer is told when it ends), and the
    # turn has the time the role's own turns have
    assert techlead_tools.WAIT_AT_MOST <= 2 and techlead_session.SECONDS > running.SECONDS
    assert CEILING.total_seconds() > techlead_session.SECONDS + 60
