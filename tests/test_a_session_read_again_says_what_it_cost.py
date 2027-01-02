"""A conversation whose cache is gone is sent and paid for again from its beginning. The run says how
much that was and why, and the cost read adds it up by role.

Each figure below is worked out by hand beside the requests it is expected of.
"""

import json
import stat
from datetime import UTC, datetime, timedelta

import pytest

from beeverforge.adapters.agent.base import AgentContext, SessionTurn
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter, read_again
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.api.metrics_view import dashboard
from beeverforge.api.read_models import MetricsTotals
from beeverforge.contracts import Ticket
from beeverforge.observability.metrics import MetricRecord
from tests.test_a_run_with_no_result_event_is_continued_once import (
    _Scripted,
    job,  # noqa: F401 - the real runner and the real adapter, over a CLI that answers a script
)
from tests.test_walking_skeleton import repo  # noqa: F401 - what `job` builds on

_ASKED = iter(range(10_000))
_TICKET = Ticket(id="#7", title="add a feature", objective="add a feature", repo="o/app")


def _asked(served: int, written: int, fresh: int = 0, **over) -> dict:
    """One request of a run: what the cache served of it, what it wrote, and the rest."""
    return {"type": "assistant", "parent_tool_use_id": None, "session_id": "s1", "message": {
        "id": f"msg_{next(_ASKED)}", "model": "claude-opus-5-6",
        "content": [{"type": "text", "text": "working"}],
        "usage": {"input_tokens": fresh, "output_tokens": 5, "cache_read_input_tokens": served,
                  "cache_creation_input_tokens": written}}, **over}


def _ended(**over) -> dict:
    return {"type": "result", "subtype": "success", "is_error": False, "num_turns": 1,
            "result": "done", "session_id": "s1", "total_cost_usd": 0.1,
            "usage": {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": 1,
                      "cache_creation_input_tokens": 1}, **over}


def _stream(*events: dict) -> str:
    return "".join(json.dumps(event) + "\n" for event in events)


# ── the requests of one run ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("requests, goes_on, by_hand", [
    # a session that goes on and finds its 90,000 in the cache
    ([_asked(90_000, 2_000)], "expired", {}),
    # the same one, of which the cache held 7,000: 83,000 and the message's 2,000 are sent again
    ([_asked(7_000, 85_000)], "expired", {"expired": 85_000}),
    # a session that opens with this run has nothing to read again
    ([_asked(7_000, 85_000)], "", {}),
    # a tool worked longer than the cache lives: the third request finds 7,000 of its 60,000
    ([_asked(0, 50_000), _asked(50_000, 5_000), _asked(7_000, 53_000)], "",
     {"tool_call": 53_000}),
    # both, in one run
    ([_asked(0, 50_000), _asked(0, 52_000)], "credential",
     {"credential": 50_000, "tool_call": 52_000}),
    # the harness shortened the conversation from 200,000 to 20,000: a new one, not the old again
    ([_asked(0, 200_000), _asked(5_000, 15_000)], "", {}),
    # a sub-agent's first request is a conversation of its own
    ([_asked(0, 50_000), _asked(0, 40_000, parent_tool_use_id="toolu_1"), _asked(50_000, 900)],
     "", {}),
])
def test_what_is_sent_again_is_read_off_the_requests(requests, goes_on, by_hand):
    assert read_again(_stream(*requests, _ended()), goes_on=goes_on) == by_hand


def test_a_message_told_twice_as_it_grows_is_one_request():
    asked = _asked(7_000, 85_000)

    assert read_again(_stream(asked, asked), goes_on="expired") == {"expired": 85_000}


@pytest.mark.parametrize("out", ["", "error: unknown option", _stream(_ended()), _stream(
    {"type": "assistant", "message": {"id": "m", "content": [], "usage": {"input_tokens": 3}}})])
def test_a_stream_that_does_not_say_leaves_it_unknown(out):
    assert read_again(out, goes_on="expired") is None


# ── why: a session of a role ────────────────────────────────────────────────────────────────────

@pytest.fixture
def said_by_a_session(tmp_path, monkeypatch):
    """`run(**turn)`: what the real adapter says of one turn of a session it remembers, over a CLI
    that answers with a request the cache hardly served."""
    program = tmp_path / "claude"
    (tmp_path / "answer.jsonl").write_text(_stream(_asked(7_000, 85_000), _ended()))
    program.write_text(f"#!/bin/sh\ncat > /dev/null\ncat {tmp_path}/answer.jsonl\n")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "page.md").write_text("the role")
    kept = tmp_path / "home" / ".claude" / "projects" / "here"
    kept.mkdir(parents=True)
    (kept / "s-1.jsonl").write_text("{}\n")
    monkeypatch.setenv("BEEVERFORGE_AGENT_TOKENS", json.dumps(
        [{"id": "first", "type": "subscription", "token": "made-up-1"},
         {"id": "second", "type": "subscription", "token": "made-up-2"}]))
    monkeypatch.delenv("ENABLE_PROMPT_CACHING_1H", raising=False)

    class Box:
        extra_env = ()

        @staticmethod
        def harness_path(name):
            return str(program)

    def run(session="s-1", **turn):
        return ClaudeCodeAdapter().converse(
            SessionTurn(message="hello", session=session, home=tmp_path / "home",
                        instructions=tmp_path / "page.md", tools=("true",), seconds=30, **turn),
            sandbox=Box(), workspace=Workspace(path=str(tmp_path), branch="", base_branch=""))

    return run


@pytest.mark.parametrize("turn, why", [
    ({"idle_s": 3 * 3600.0, "last_credential": "first"}, "expired"),
    ({"idle_s": 60.0, "last_credential": "second"}, "credential"),
    # the cache is there and it is the same account: what is sent first is not what it was
    ({"idle_s": 60.0, "last_credential": "first"}, "changed"),
])
def test_a_session_says_why_it_was_read_again(turn, why, said_by_a_session):
    ran = said_by_a_session(**turn)

    assert ran.ok and ran.read_again == {why: 85_000}
    assert ran.credential["id"] == "first" and ran.paid_by == "subscription"


_REFUSED = _ended(is_error=True, subtype="error", result="API Error: 429 rate limit reached")


@pytest.mark.parametrize("idle_s, last, why", [
    # back on the one it was last answered on: the same account, and only time passed
    (3 * 3600.0, "second", "expired"),
    (60.0, "second", "changed"),
    (60.0, "first", "credential"),
    (60.0, "", "credential"),           # not known: another than the one just refused
])
def test_a_turn_that_falls_over_to_the_next_credential_says_why(idle_s, last, why, tmp_path,
                                                                said_by_a_session):
    (tmp_path / "first.jsonl").write_text(_stream(_REFUSED))
    program = tmp_path / "claude"
    program.write_text(f"#!/bin/sh\ncat > /dev/null\ncd {tmp_path}\n"
                       "if [ -f first.jsonl ]; then cat first.jsonl; rm first.jsonl; exit 1; fi\n"
                       "cat answer.jsonl\n")

    ran = said_by_a_session(idle_s=idle_s, last_credential=last)

    assert ran.credential["id"] == "second" and ran.read_again == {why: 85_000}


def test_a_session_that_opens_was_read_for_the_first_time(said_by_a_session):
    assert said_by_a_session(session="s-2", idle_s=3 * 3600.0).read_again == {}


def test_a_deployment_that_switched_the_long_cache_off_has_the_short_one(said_by_a_session,
                                                                         monkeypatch):
    ten_minutes = {"idle_s": 600.0, "last_credential": "first"}

    assert said_by_a_session(**ten_minutes).read_again == {"changed": 85_000}
    monkeypatch.setenv("ENABLE_PROMPT_CACHING_1H", "0")
    assert said_by_a_session(**ten_minutes).read_again == {"expired": 85_000}


def test_a_role_keeps_when_it_last_answered_and_on_what(tmp_path):
    from beeverforge.roles.running import Kept

    hour_ago = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    Kept("s-1", at=hour_ago, credential="first").write(tmp_path)

    kept = Kept.read(tmp_path)
    assert kept.credential == "first" and 3590 < kept.idle_s() < 3700
    assert Kept("s-2").idle_s() is None


def test_a_role_asks_with_how_long_its_session_waited_and_what_it_was_answered_on(tmp_path):
    from types import SimpleNamespace

    from beeverforge.contracts import AgentRunResult
    from beeverforge.roles import running

    asked: list[SessionTurn] = []

    class Agent:
        name = "claude_code"

        def remembers(self, **_):
            return True

        def converse(self, turn, **_):
            asked.append(turn)
            return AgentRunResult(ok=True, summary="All is well.", raw_output="",
                                  credential={"id": "second"})

    hour_ago = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    running.Kept("s-1", at=hour_ago, credential="first").write(tmp_path)
    (tmp_path / "page.md").write_text("the role")
    desk = SimpleNamespace(home=tmp_path, project=SimpleNamespace(name="acme"), conversation="c",
                           turn="t", scratch=None, shown=None)
    role = running.Role(phase="product_answer", instructions=tmp_path / "page.md", tools=())

    for _ in range(2):
        running.ask(Agent(), role, desk, sandbox=SimpleNamespace(), ground=tmp_path,
                    words=lambda opens, kept: "hello")

    first, then = asked
    assert first.last_credential == "first" and 3590 < first.idle_s < 3700
    assert then.last_credential == "second" and then.idle_s < 60


# ── why: a pass of a card ───────────────────────────────────────────────────────────────────────

def test_a_pass_continued_after_it_was_cut_says_what_was_sent_again(job):  # noqa: F811
    result, sessions, _ = job(
        (-9, _stream({"type": "system", "subtype": "init", "session_id": "s1"},
                     _asked(0, 50_000))),
        (0, _stream(_asked(0, 51_000), _ended())))

    assert sessions == ["", "s1"]
    (built,) = [run for run in result.agent_runs if run.role == "executor"]
    assert built.read_again == {"changed": 51_000}


@pytest.fixture
def passes(tmp_path, monkeypatch):
    """`run(*answers, resume=handle)`: one pass of a card through the real adapter, over a CLI that
    answers these, and the session each run was told to go on with."""
    home = tmp_path / "home"
    kept = home / ".claude" / "projects" / "here"
    kept.mkdir(parents=True)
    (kept / "s1.jsonl").write_text("{}\n")
    (tmp_path / "wt").mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("BEEVERFORGE_RESUME_DIR", str(tmp_path / "store"))
    for name in ("BEEVERFORGE_RESUME_BUCKET", "BEEVERFORGE_SESSION_STORE",
                 "BEEVERFORGE_AGENT_TOKENS"):
        monkeypatch.delenv(name, raising=False)

    def run(*answers, resume=""):
        box = _Scripted(tmp_path / "wt", *answers)
        ran = ClaudeCodeAdapter().execute(
            sandbox=box, context=AgentContext(ticket=_TICKET, resume_handle=resume),
            workspace=Workspace(path=str(tmp_path / "wt"), branch="b", base_branch="main"))
        return ran, box.sessions

    return run


def test_a_pass_that_paused_and_goes_on_later_says_what_was_sent_again(passes):
    stopped, _ = passes((1, _stream(_asked(0, 50_000), _REFUSED)))
    assert stopped.pause_reason == "rate_limit" and stopped.read_again == {}

    went_on, sessions = passes((0, _stream(_asked(0, 51_000), _ended())),
                               resume=stopped.resume_handle)

    assert sessions == ["s1"]
    assert went_on.read_again == {"paused": 51_000}


def test_a_pass_that_falls_over_to_the_next_credential_says_so(passes, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_AGENT_TOKENS", json.dumps(
        [{"id": "first", "type": "subscription", "token": "made-up-1"},
         {"id": "second", "type": "subscription", "token": "made-up-2"}]))

    ran, sessions = passes((1, _stream(_asked(0, 50_000), _REFUSED)),
                           (0, _stream(_asked(0, 51_000), _ended())))

    assert sessions == ["", "s1"] and ran.credential["id"] == "second"
    assert ran.read_again == {"credential": 51_000}


def test_a_pass_that_outlived_its_token_is_still_of_the_same_account(passes):
    from beeverforge.adapters.credential.foundry import TOKEN_WALL
    from beeverforge.adapters.sandbox.timeouts import TIMEOUT_EXIT

    walled = (f"{TOKEN_WALL} this pass was given 840s\nBEEVERFORGE_TIMEOUT: killed after 840s\n"
              + _stream(_asked(0, 50_000)))

    ran, sessions = passes((TIMEOUT_EXIT, walled), (0, _stream(_asked(0, 51_000), _ended())))

    assert sessions == ["", "s1"]
    assert ran.read_again == {"changed": 51_000}


# ── the read ────────────────────────────────────────────────────────────────────────────────────

def _row(role: str, said: dict | None, n: int) -> dict:
    return MetricRecord(project="acme", ticket="1", ts=f"2030-01-01T10:00:{n:02}", role=role,
                        harness="claude_code", read_again=said).model_dump(exclude_none=True)


def test_the_read_adds_it_up_by_role_and_by_why():
    rows = [_row("product_news", {"expired": 300_000}, 1), _row("product_news", {}, 2),
            _row("product_news", {"expired": 20_000, "changed": 5_000}, 3),
            _row("executor", {"tool_call": 40_000}, 4), _row("review", None, 5)]

    read = dashboard(rows, project="acme")

    assert {role: of["read_again"] for role, of in read["cache_by_role"].items()} == {
        "product_news": {"changed": 5_000, "expired": 320_000},
        "executor": {"tool_call": 40_000}, "review": None}
    # the totals are of the board's runs; and the API's own model of them has the field
    assert read["totals"]["read_again"] == {"tool_call": 40_000}
    assert "read_again" in MetricsTotals.model_json_schema()["properties"]
    assert {run["role"]: run["read_again"] for run in read["runs"]
            if run["role"] != "product_news"} == {"executor": {"tool_call": 40_000}, "review": None}
