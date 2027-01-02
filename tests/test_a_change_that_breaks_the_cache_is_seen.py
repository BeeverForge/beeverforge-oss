"""A change that breaks the prompt cache is caught before it merges, where the factory writes what is
sent, and seen after the fact where it does not: in the doctor and on the cost read.
"""

import importlib
import json
import os
import pkgutil
import subprocess
import sys
from datetime import datetime, timedelta

import pytest

from beeverforge import doctor
from beeverforge.api.metrics_view import dashboard
from beeverforge.api.read_models import MetricsRead
from beeverforge.observability import cache_share
from beeverforge.observability.metrics import MetricRecord

# ── before it merges: what a session role is sent first is the same bytes every time ────────────

#: Run in a process of its own: what each session role's provider is sent first, as the harness
#: sends it (the tools' list, then the page), on a clock that says `days` more.
FIRST = '''
import datetime, json, sys, time
from types import SimpleNamespace

ahead = datetime.timedelta(days=int(sys.argv[1]), hours=5, minutes=7)
real, clock = datetime.datetime, time.time


class Later(real):
    @classmethod
    def now(cls, tz=None):
        return real.now(tz) + ahead

    @classmethod
    def utcnow(cls):
        return real.utcnow() + ahead


datetime.datetime, time.time = Later, lambda: clock() + ahead.total_seconds()

from beeverforge.contracts.project import Project
from beeverforge.roles import (asked_by_the_factory, breakdown, news, session, techlead_orders,
                               techlead_session, who_writes_cards)
from beeverforge.roles.protocol import Protocol

project = Project(name="acme", repo_path="/nowhere")
by_hand = SimpleNamespace(lang="en", order={"requirement": 3}, _write=None, _no_card=None,
                          _correct=None, _nothing=None)
page = session.page_of(project)
roles = {
    session.PHASE: (session.tools_of(project), page),
    news.PHASE: ((*news.reading_tools(), news.silence([])), page),
    asked_by_the_factory.PHASE: (news.reading_tools(), page),
    techlead_session.PHASE: (techlead_session._tools(), techlead_session.INSTRUCTIONS),
    techlead_orders.PHASE: (techlead_orders._Order.tools(by_hand),
                            who_writes_cards.TECH_LEAD_WRITES),
    breakdown.TECH_LEAD_PHASE: (breakdown._Work.tools(by_hand),
                                who_writes_cards.TECH_LEAD_WRITES),
}
listed = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
print(json.dumps({role: Protocol(tools, None).reply_to(listed) + page.read_text(encoding="utf-8")
                  for role, (tools, page) in roles.items()}))
'''


def _sent_first(tmp_path, *, days: int, seed: str, who: str) -> dict[str, str]:
    home = tmp_path / who
    home.mkdir()
    said = subprocess.run(
        [sys.executable, "-c", FIRST, str(days)], capture_output=True, text=True, timeout=120,
        env={**os.environ, "PYTHONHASHSEED": seed, "HOME": str(home), "USER": who,
             "LOGNAME": who, "TZ": "UTC" if days else "Asia/Tokyo"})
    assert said.returncode == 0, said.stderr[-2000:]
    return json.loads(said.stdout.splitlines()[-1])


def test_what_each_session_role_is_sent_first_is_the_same_bytes_in_every_process(tmp_path):
    one = _sent_first(tmp_path, days=0, seed="1", who="maria")
    other = _sent_first(tmp_path, days=40, seed="2", who="joao")

    assert [role for role in one if one[role] != other[role]] == []
    assert all(len(text) > 1000 for text in one.values())


def test_every_session_role_is_held_to_it(tmp_path):
    from beeverforge import roles

    phases = {value for found in pkgutil.iter_modules(roles.__path__) if not found.ispkg
              for name, value in vars(importlib.import_module(
                  f"beeverforge.roles.{found.name}")).items()
              if name.endswith("PHASE") and isinstance(value, str)}

    assert set(_sent_first(tmp_path, days=0, seed="1", who="maria")) == phases


# ── after the fact: an update the cache serves less after ───────────────────────────────────────

START = datetime.fromisoformat("2030-01-01T08:00:00+00:00")


def _run(minutes: float, share: float | None, *, role="product_answer", ticket="_answers_",
         wall_s=30.0, project="acme") -> dict:
    """A run of 1,000 tokens of input, `share` of them from the cache."""
    counts = {} if share is None else {"cache_read_tokens": round(1000 * share),
                                       "cache_creation_tokens": 1000 - round(1000 * share)}
    return MetricRecord(project=project, ticket=ticket, role=role, wall_s=wall_s, input_tokens=0,
                        output_tokens=5, harness="claude_code",
                        ts=(START + timedelta(minutes=minutes)).isoformat(),
                        **counts).model_dump(exclude_none=True)


def _job(minutes: float, version: str) -> dict:
    return MetricRecord(project="acme", ticket="7", kind="job", state="merged",
                        ts=(START + timedelta(minutes=minutes)).isoformat(),
                        extra={"platform": {"version": version, "build": ""}},
                        ).model_dump(exclude_none=True)


def _a_deployment(was: float, now: float, *, before=12, after=12, role="product_answer"):
    """`before` runs under 1.0.0 and `after` under 1.1.0, ten minutes apart, and the jobs that say
    which version ran."""
    runs = [_run(10 * n, was if n < before + 1 else now, role=role)
            for n in range(before + 1 + after)]
    return runs, [_job(10 * before + 1, "1.0.0"), _job(10 * before + 2, "1.1.0")]


def test_a_role_the_cache_serves_less_of_since_the_update_is_named():
    falls = cache_share.falls_after_an_update(*_a_deployment(0.9, 0.4), "1.1.0")

    # the first run of all has nothing before it, so twelve are compared on each side
    assert falls == [cache_share.Fall("product_answer", 0.9, 0.4, 12, 12)]


def test_a_role_is_held_to_its_own_past_and_not_to_the_mix_of_roles():
    """Before, mostly the role the cache serves well; since, mostly the other. Neither changed."""
    runs = ([_run(n, 0.9) for n in range(41)]
            + [_run(n, 0.2, role="product_news", ticket="_news_") for n in range(11)]
            + [_run(50 + n, 0.9) for n in range(11)]
            + [_run(50 + n, 0.2, role="product_news", ticket="_news_") for n in range(41)])

    assert cache_share.falls_after_an_update(runs, [_job(45, "1.0.0"), _job(46, "1.1.0")],
                                             "1.1.0") == []


def test_only_the_last_runs_before_the_update_say_what_the_share_was():
    """A share that had fallen long before the update did not fall with it."""
    last = cache_share.BEFORE
    runs = ([_run(n, 0.9) for n in range(100)]
            + [_run(100 + n, 0.4) for n in range(last)]
            + [_run(110 + last + n, 0.4) for n in range(12)])
    jobs = [_job(101 + last, "1.0.0"), _job(102 + last, "1.1.0")]

    assert cache_share.falls_after_an_update(runs, jobs, "1.1.0") == []


def test_a_run_of_another_project_keeps_no_cache_warm():
    read_whole_again = _run(180, 0.0)
    runs = [_run(0, 0.9), _run(170, 0.9, project="other"), read_whole_again]

    assert cache_share.could_be_served(runs) == []


@pytest.mark.parametrize("was, now, before, after", [
    (0.9, 0.8, 12, 12),        # under the threshold
    (0.4, 0.9, 12, 12),        # it serves more
    (0.9, 0.1, 12, 9),         # too few since
    (0.9, 0.1, 9, 12),         # too few before
])
def test_nothing_is_said_of_a_small_change_or_of_too_few_runs(was, now, before, after):
    assert cache_share.falls_after_an_update(
        *_a_deployment(was, now, before=before, after=after), "1.1.0") == []


def test_a_project_only_one_version_ran_has_nothing_to_compare():
    runs, jobs = _a_deployment(0.9, 0.1)

    assert cache_share.falls_after_an_update(runs, jobs[1:], "1.1.0") == []
    assert cache_share.falls_after_an_update(runs, [], "1.1.0") == []


def test_until_a_job_ends_under_the_new_version_no_fall_is_put_down_to_the_one_before():
    runs, jobs = _a_deployment(0.9, 0.4)

    assert cache_share.falls_after_an_update(runs, jobs, "1.2.0") == []


def test_a_cache_that_expired_is_not_a_broken_one():
    runs, jobs = _a_deployment(0.9, 0.9)
    # since the update somebody writes every two hours, and each is read whole again
    runs += [_run(300 + 120 * n, 0.0) for n in range(20)]

    assert cache_share.falls_after_an_update(runs, jobs, "1.1.0") == []


def test_a_long_run_that_began_within_the_hour_is_compared():
    # it ended 90 minutes after the one before, and had worked for 70 of them
    kept = cache_share.could_be_served([_run(0, 0.9), _run(90, 0.5, wall_s=70 * 60.0)])

    assert [run["cache_read_tokens"] for run in kept] == [500]


def test_a_pass_of_a_job_is_compared_by_its_own_calls(tmp_path, monkeypatch):
    """A job's passes are written together, with one time and no duration (`record_job`)."""
    from beeverforge.contracts.run import AgentRunMetric
    from beeverforge.observability.job_record import record_job
    from beeverforge.observability.query import records_of_kind

    _store([], tmp_path, monkeypatch)
    said = {"input_tokens": 0, "output_tokens": 5, "cache_read_tokens": 900,
            "cache_creation_tokens": 100}
    record_job(project="acme", issue="7", ts=START.isoformat(), agent_runs=[
        AgentRunMetric(role="executor", num_turns=40, **said),
        AgentRunMetric(role="review", num_turns=6, **said),
        AgentRunMetric(role="asked_once", num_turns=1, **said)])
    record_job(project="acme", issue="7", ts=(START + timedelta(minutes=5)).isoformat(),
               agent_runs=[AgentRunMetric(role="asked_once", num_turns=1, **said)])

    kept = cache_share.could_be_served(records_of_kind("acme", "agent_run"))

    # when a one-call run began is not known, and its whole share hangs on it
    assert sorted(run["role"] for run in kept) == ["executor", "review"]


def test_a_run_that_did_not_say_its_cache_is_on_neither_side():
    runs, jobs = _a_deployment(0.9, 0.4)
    unsaid = [_run(125 + 10 * n, None) for n in range(12)]

    assert cache_share.falls_after_an_update(runs + unsaid, jobs, "1.1.0")[0].runs_now == 12


@pytest.mark.parametrize("said, named", [("0.6", False), ("0.4", True), ("0", False),
                                         ("a lot", True), ("nan", True), ("1", True)])
def test_a_deployment_sets_how_far_it_must_fall(said, named, monkeypatch):
    monkeypatch.setenv(cache_share.ENV_DROP, said)

    fell = cache_share.falls_after_an_update(*_a_deployment(0.9, 0.4), "1.1.0")

    assert bool(fell) is named


# ── where a person meets it ─────────────────────────────────────────────────────────────────────

def _store(records, tmp_path, monkeypatch):
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    sink = SqliteMetricsSink(str(tmp_path / "metrics.db"))
    for row in records:
        assert sink.record(MetricRecord(**row))


@pytest.fixture
def runs_1_1_0(monkeypatch):
    monkeypatch.setattr("beeverforge.__version__", "1.1.0")


def _findings(project="acme"):
    from pinned_probes import a_fully_pinned_probe_set

    report = doctor.diagnose(a_fully_pinned_probe_set(prompt_cache=lambda: cache_share.doctor_line(project)))
    return [f for f in report.findings if f.check == "prompt_cache"]


def test_the_doctor_says_which_role_fell_and_holds_no_ticket(tmp_path, monkeypatch, runs_1_1_0):
    runs, jobs = _a_deployment(0.9, 0.4)
    _store(runs + jobs, tmp_path, monkeypatch)

    (line,) = _findings()

    assert line.ok is True
    for said in ("1.1.0", "product_answer", "90%", "40%"):
        assert said in line.message
    assert cache_share.ENV_DROP in line.note


def test_the_line_stays_while_many_jobs_end_under_the_new_version(
        tmp_path, monkeypatch, runs_1_1_0):
    runs, jobs = _a_deployment(0.9, 0.4)
    _store(runs + jobs + [_job(300 + n, "1.1.0") for n in range(600)], tmp_path, monkeypatch)

    (line,) = _findings()

    assert "product_answer" in line.message


def test_the_doctor_is_silent_with_too_few_runs_to_say(tmp_path, monkeypatch, runs_1_1_0):
    runs, jobs = _a_deployment(0.9, 0.1, after=5)
    _store(runs + jobs, tmp_path, monkeypatch)

    assert _findings() == []


def test_the_doctor_of_a_real_project_asks_it_of_that_projects_own_runs(tmp_path, monkeypatch, runs_1_1_0):
    from beeverforge.contracts.project import Project

    runs, jobs = _a_deployment(0.9, 0.4)
    _store(runs + jobs, tmp_path, monkeypatch)

    def asked(name: str) -> str:
        return doctor.probes_for(Project(name=name, repo_path="/nowhere")).prompt_cache()[0]

    assert "product_answer" in asked("acme")
    assert asked("another") == ""


def test_a_store_that_does_not_answer_is_not_a_fall_and_breaks_nothing(monkeypatch):
    from beeverforge.observability import query

    def unread(*_args, **_kwargs):
        raise query.StoreUnreadable("the store is away")

    monkeypatch.setattr(query, "records_of_kind", unread)

    assert cache_share.doctor_line("acme") == ("", "")
    assert _findings() == []


@pytest.mark.parametrize("said, marked", [("0.15", True), ("0.7", False), ("0", False)])
def test_the_same_setting_says_which_day_is_marked(said, marked, monkeypatch):
    monkeypatch.setenv(cache_share.ENV_DROP, said)
    runs = [_run(24 * 60 * day + 10 * n, share)
            for day, share in {0: 0.9, 1: 0.9, 2: 0.3}.items() for n in range(12)]

    assert dashboard(runs, project="acme")["cache_by_day"]["2030-01-03"]["low"] is marked


def test_the_apis_model_of_the_read_has_the_usual_share():
    assert "cache_usual_share" in MetricsRead.model_json_schema()["properties"]


def test_the_cost_read_marks_a_day_far_below_the_usual_share():
    days = {0: 0.9, 1: 0.88, 2: 0.3, 3: 0.91}
    runs = [_run(24 * 60 * day + 10 * n, share) for day, share in days.items() for n in range(12)]

    read = dashboard(runs, project="acme")

    assert read["cache_usual_share"] == 0.89
    assert {day: of["low"] for day, of in read["cache_by_day"].items()} == {
        "2030-01-01": False, "2030-01-02": False, "2030-01-03": True, "2030-01-04": False}


def test_with_fewer_than_three_days_no_day_is_usual():
    runs = [_run(24 * 60 * day + 10 * n, share)
            for day, share in {0: 0.9, 1: 0.1}.items() for n in range(12)]

    read = dashboard(runs, project="acme")

    assert read["cache_usual_share"] is None
    assert not any(of["low"] for of in read["cache_by_day"].values())
