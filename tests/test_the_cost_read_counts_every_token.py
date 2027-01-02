"""The cost read carries the four token counts and what the prompt cache served.

A run that does not say what the cache did is not measured: counted as such, never read as zero.
"""

import json
import sys

import pytest

from beeverforge.adapters.agent.registry import HARNESSES
from beeverforge.api.metrics_view import cost_dashboard, dashboard
from beeverforge.knowledge.experiment import CONTROLS, ENOUGH, TREATMENT
from beeverforge.observability.metrics import MetricRecord

sys.path.insert(0, "tests")
import one_machine as om  # noqa: E402
from test_the_review_is_read_from_the_last_result_event_of_its_stream import _review  # noqa: E402

COUNTS = {"input_tokens": 100, "output_tokens": 10, "cache_read_tokens": 700,
          "cache_creation_tokens": 200}


def _run(ticket="1", role="executor", day="2030-01-01", **counts) -> dict:
    """A row as a sink hands it back: a count nobody recorded is no key at all."""
    return MetricRecord(project="acme", ticket=ticket, ts=f"{day}T10:00:00", role=role,
                        model="opus", harness="claude_code",
                        **counts).model_dump(exclude_none=True)


def _said(inp, out, read, written) -> dict:
    return {"input_tokens": inp, "output_tokens": out, "cache_read_tokens": read,
            "cache_creation_tokens": written}


def _counts(bucket: dict) -> tuple:
    return tuple(bucket[k] for k in ("input_tokens", "output_tokens", "cache_read_tokens",
                                     "cache_creation_tokens"))


def test_the_four_counts_add_up_and_the_share_is_read_by_role_model_harness_and_day():
    read = dashboard([
        _run(**_said(100, 10, 700, 200)),
        _run(role="review", day="2030-01-02", **_said(50, 5, 0, 50)),
    ], project="acme")

    assert _counts(read["totals"]) == (150, 15, 700, 250)
    assert _counts(read["tasks"][0]) == (150, 15, 700, 250)
    assert [_counts(r) for r in read["runs"]] == [(100, 10, 700, 200), (50, 5, 0, 50)]
    assert read["totals"]["tokens"] == 165
    assert read["totals"]["all_tokens"] == 1115
    assert read["totals"]["cache_share"] == round(700 / 1100, 4)
    assert read["cache_by_role"]["executor"]["cache_share"] == 0.7
    assert read["cache_by_role"]["review"]["cache_share"] == 0.0
    assert read["cache_by_day"]["2030-01-01"]["cache_share"] == 0.7
    assert read["cache_by_day"]["2030-01-02"]["cache_share"] == 0.0
    assert read["cache_by_model"]["opus"]["cache_share"] == round(700 / 1100, 4)
    assert read["cache_by_harness"]["claude_code"]["cache_unmeasured_runs"] == 0


def test_a_run_that_does_not_say_is_left_out_of_the_share_and_counted():
    read = dashboard([
        _run(**_said(100, 10, 300, 100)),
        _run(input_tokens=9000, output_tokens=1),
    ], project="acme")

    bucket = read["cache_by_role"]["executor"]
    assert bucket["cache_share"] == 0.6
    assert bucket["cache_unmeasured_runs"] == 1
    assert (bucket["cache_read_tokens"], bucket["cache_creation_tokens"]) == (300, 100)
    # a total short of somebody's cache is not offered as the whole
    assert bucket["all_tokens"] is None
    assert read["tasks"][0]["tokens"] == 9111


def test_a_partial_cache_report_adds_only_the_count_it_gives_and_leaves_the_share_alone():
    read = dashboard([
        _run(**_said(100, 10, 300, 100)),
        _run(input_tokens=700, cache_read_tokens=40),
        _run(input_tokens=800, cache_creation_tokens=20),
    ], project="acme")

    for bucket in (read["totals"], read["tasks"][0]):
        assert bucket["cache_read_tokens"] == 340
        assert bucket["cache_creation_tokens"] == 120
        assert bucket["cache_share"] == 0.6
        assert bucket["cache_unmeasured_runs"] == 2
        assert bucket["all_tokens"] is None


def test_rows_with_no_cache_counts_keep_their_totals_and_read_as_not_measured():
    read = dashboard([_run(input_tokens=40, output_tokens=2), _run(ticket="2")], project="acme")

    assert read["totals"]["tokens"] == 42
    assert read["totals"]["cache_unmeasured_runs"] == 2
    for bucket in (read["totals"], read["cache_by_role"]["executor"], *read["tasks"]):
        assert bucket["cache_share"] is None
        assert bucket["cache_read_tokens"] is None
        assert bucket["cache_creation_tokens"] is None
        assert bucket["all_tokens"] is None
    assert {r["cache_read_tokens"] for r in read["runs"]} == {None}


def test_the_product_roles_calls_are_read_the_same_way():
    read = dashboard([
        _run(ticket="_product_answer_", role="product_answer", **_said(10, 1, 90, 0)),
        _run(ticket="_product_draft_", role="product_draft", input_tokens=5, output_tokens=5),
    ], project="acme")

    product = read["product"]
    assert product["tokens"] == 21
    assert product["cache_share"] == 0.9
    assert product["cache_unmeasured_runs"] == 1
    assert product["by_kind"]["product_answer"]["all_tokens"] == 101
    assert product["by_kind"]["product_draft"]["cache_share"] is None
    # `totals` is the board's, as `tokens` there always was
    assert read["totals"]["input_tokens"] == 0


def test_the_maps_comparison_keeps_tokens_and_adds_the_cache_over_measured_tickets():
    with_it = [f"with-{n}" for n in range(ENOUGH)]
    without = [f"without-{n}" for n in range(ENOUGH)]
    jobs = [MetricRecord(project="acme", ticket=ticket, ts="2030-01-01T11:00:00", kind="job",
                         knowledge=arm).model_dump(exclude_none=True)
            for tickets, arm in ((with_it, TREATMENT), ([*without, "3"], CONTROLS[0]))
            for ticket in tickets]

    ab = dashboard([
        *jobs,
        *(_run(ticket=ticket, **_said(100, 10, 50, 40)) for ticket in with_it),
        *(_run(ticket=ticket, **_said(200, 20, 100, 80)) for ticket in without),
        _run(ticket="3", input_tokens=200, output_tokens=20),
    ], project="acme")["knowledge_ab"]

    control = ab["arms"][CONTROLS[0]]
    assert control["tokens"]["median"] == 220
    assert control["all_tokens"] == {"n": ENOUGH, "avg": 400, "median": 400}
    assert control["cache_read_tokens"]["median"] == 100
    assert control["cache_unmeasured_tasks"] == 1
    measures = ab["delta"]["measures"]
    assert measures["tokens"]["treatment_median"] == 110
    assert measures["all_tokens"]["pct"] == -50.0
    assert measures["cache_creation_tokens"]["pct"] == -50.0


# ── from the harness's result to the read, through a job that really runs ───────────────────────

class _Counts(om.Scripted):
    """The scripted harness, its builder and its judging calls reporting what `said` holds. The
    review of the job is the platform's shared `HarnessReviewer` over `ask`."""

    said: dict = {}
    judged: dict = {}

    def execute(self, **kw):
        return super().execute(**kw).model_copy(update=self.said)

    def ask(self, **kw):
        return super().ask(**kw).model_copy(update=self.judged)


@pytest.fixture
def a_job(tmp_path, monkeypatch):
    from beeverforge import own_work

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(own_work.VARIABLE, "1")
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **k: None)
    repo = om.a_repository(tmp_path)
    om.a_deployment(tmp_path, monkeypatch=monkeypatch)

    def run(said: dict, judged: dict | None = None) -> dict:
        monkeypatch.setattr(_Counts, "said", said)
        monkeypatch.setattr(_Counts, "judged", judged or {})
        monkeypatch.setitem(HARNESSES, "scripted", lambda **_: _Counts())
        assert om.cli("project", "init", "myapp", str(repo))[0] == 0
        om.plug_the_project_in(repo, merge_policy="auto")
        om.cli("act", "card_create", "-p", "myapp", "-P", "title=Add the feature",
               "-P", f"body={om.CARD_BODY}")
        om.cli("act", "card_move", "-p", "myapp", "-i", "1", "-P", "column=TO-DO")
        code, out = om.cli("poll", "myapp")
        assert code == 0, out
        return cost_dashboard(project="myapp")

    return run


def test_a_job_pass_that_reported_the_counts_is_stored_with_them_and_read(a_job):
    read = a_job(COUNTS, judged={"input_tokens": 10, "output_tokens": 1, "cache_read_tokens": 30,
                                 "cache_creation_tokens": 0})

    assert _counts(read["cache_by_role"]["executor"]) == (100, 10, 700, 200)
    assert read["cache_by_role"]["executor"]["cache_share"] == 0.7
    assert read["cache_by_role"]["review"]["cache_share"] == 0.75
    assert _counts(read["totals"]) == (110, 11, 730, 200)


def test_a_job_pass_that_reported_none_is_stored_and_read_as_not_measured(a_job):
    read = a_job({"input_tokens": 100, "output_tokens": 10})

    bucket = read["cache_by_role"]["executor"]
    assert bucket["cache_read_tokens"] is None and bucket["cache_creation_tokens"] is None
    assert bucket["cache_share"] is None and bucket["cache_unmeasured_runs"] == 1
    assert bucket["input_tokens"] == 100


@pytest.mark.parametrize("door", ["outside a job", "the tech lead's answer"])
def test_a_pass_made_beside_the_jobs_keeps_its_counts(door, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.contracts import AgentRunResult
    from beeverforge.observability.job_record import record_one_pass
    from beeverforge.techlead import conversation

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    res = AgentRunResult(ok=True, summary="done", harness="claude_code", **COUNTS)

    if door == "outside a job":
        record_one_pass(project="acme", ticket="backfill:web", role="backfill", result=res)
    else:
        conversation._record_chat_spend(SimpleNamespace(name="acme"), conversation._spent(res))

    (run,) = cost_dashboard(project="acme")["runs"]
    assert _counts(run) == (100, 10, 700, 200)


# ── the reviewer that reads the CLI's own output ────────────────────────────────────────────────

_USAGE = {"input_tokens": 100, "output_tokens": 10, "cache_read_input_tokens": 700,
          "cache_creation_input_tokens": 200}


def _stored_review(out: str, rc: int, tmp_path, monkeypatch) -> dict:
    """The review of that CLI output, counted as the job counts it and stored as it stores it."""
    from beeverforge.observability.job_record import record_job
    from beeverforge.orchestrator.machine import JobRunner

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    job = JobRunner.__new__(JobRunner)
    job._count_review(_review(out, rc))
    record_job(project="acme", issue="1", ts="2030-01-01T10:00:00", agent_runs=job._agent_runs)
    (run,) = cost_dashboard(project="acme")["runs"]
    return run


def _cli_said(usage: dict, **over) -> str:
    verdict = {"decision": "approved", "score": 90, "summary": "fine"}
    return json.dumps({"type": "result", "result": json.dumps(verdict), "total_cost_usd": 0.1,
                       "num_turns": 1, "usage": usage, **over})


@pytest.mark.parametrize("rc, over", [(0, {}), (1, {"is_error": True})],
                         ids=["a verdict", "a run that ended in error"])
def test_a_review_that_reported_the_counts_is_stored_with_them(rc, over, tmp_path, monkeypatch):
    run = _stored_review(_cli_said(_USAGE, **over), rc, tmp_path, monkeypatch)

    assert _counts(run) == (100, 10, 700, 200)


@pytest.mark.parametrize("rc, over", [(0, {}), (1, {"is_error": True})],
                         ids=["a verdict", "a run that ended in error"])
def test_a_review_with_no_cache_keys_is_stored_as_not_measured(rc, over, tmp_path, monkeypatch):
    run = _stored_review(_cli_said({"input_tokens": 100, "output_tokens": 10}, **over), rc,
                         tmp_path, monkeypatch)

    assert _counts(run) == (100, 10, None, None)
