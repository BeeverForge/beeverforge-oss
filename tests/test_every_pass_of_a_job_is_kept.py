"""A job's passes are written together, with one time. Two of one role (a second repair, a second
review) had one key, and the later replaced the earlier: the job's total was right, and what was
spent by role, by model and by day was under it.
"""

import pytest

from beeverforge.api.metrics_view import dashboard
from beeverforge.contracts.run import AgentRunMetric
from beeverforge.observability.job_record import record_job
from beeverforge.observability.query import records_of_kind

PASSES = [("executor", 2.0), ("review", 0.5), ("repair", 0.75), ("repair", 0.25), ("review", 0.5),
          ("repair", 1.0)]


@pytest.fixture(autouse=True)
def _a_store(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))


def _write(ts="2030-01-01T10:00:00+00:00"):
    record_job(project="acme", issue="7", ts=ts, state="merged",
               total_cost_usd=sum(cost for _role, cost in PASSES),
               agent_runs=[AgentRunMetric(role=role, model="m", cost_usd=cost)
                           for role, cost in PASSES])


def _kept():
    return sorted((row["role"], row["cost_usd"]) for row in records_of_kind("acme", "agent_run"))


def test_the_passes_kept_are_the_passes_made_and_add_up_to_the_jobs_total():
    _write()

    (job,) = records_of_kind("acme", "job")
    assert _kept() == sorted(PASSES)
    assert sum(cost for _role, cost in _kept()) == job["total_cost_usd"]
    assert (job["repair_passes"], job["review_rounds"]) == (3, 2)


def test_writing_the_same_job_again_keeps_no_pass_twice():
    _write()
    _write()

    assert _kept() == sorted(PASSES)


def test_the_first_pass_of_a_role_keeps_the_key_it_always_had():
    _write()

    keys = {row["sk"].rsplit("+00:00#", 1)[1] for row in records_of_kind("acme", "agent_run")}
    assert keys == {"7#executor", "7#review", "7#review#2", "7#repair", "7#repair#2", "7#repair#3"}


def test_the_cost_read_counts_every_pass():
    _write()

    read = dashboard(records_of_kind("acme", "agent_run") + records_of_kind("acme", "job"),
                     project="acme")
    assert read["by_role"] == {"executor": 2.0, "review": 1.0, "repair": 2.0}
