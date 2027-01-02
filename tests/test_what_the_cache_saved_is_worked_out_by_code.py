"""The cost read says what the prompt cache saved: in tokens always, and in money at the API's list
price, by arithmetic over the counts every run records.

Each figure below is worked out by hand beside the run it is expected of.
"""

import json
import sys

import pytest

from beeverforge.adapters.agent import claude_code
from beeverforge.adapters.agent.claude_code import _after_the_cut, _parse_stream, who_pays
from beeverforge.api.metrics_view import cost_dashboard, dashboard
from beeverforge.observability.cache_saving import load_prices, price_of, saved_usd, saving
from beeverforge.observability.metrics import MetricRecord
from tests.test_a_run_with_no_result_event_is_continued_once import (
    job,  # noqa: F401 - the real runner and the real adapter, over a CLI that answers a script
)
from tests.test_walking_skeleton import repo  # noqa: F401 - what `job` builds on

sys.path.insert(0, "tests")
from test_the_review_is_read_from_the_last_result_event_of_its_stream import _review  # noqa: E402

M = 1_000_000


def _run(model="claude-opus-5-6", *, read=0, written=0, for_an_hour=0, **over) -> dict:
    return {"served_model": model, "cache_read_tokens": read, "cache_creation_tokens": written,
            "cache_creation_1h_tokens": for_an_hour, **over}


def _row(project="acme", role="executor", day="2030-01-01", ticket="1", **said) -> dict:
    return MetricRecord(project=project, ticket=ticket, ts=f"{day}T10:00:00", role=role,
                        model="opus", harness="claude_code", input_tokens=1, output_tokens=1,
                        **said).model_dump(exclude_none=True)


# ── the arithmetic, by hand ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("run, by_hand", [
    # ordinary input costs 4, a cached read 0.20: 1M read spared 3.80
    (_run(read=M), 3.8),
    # 200k written for five minutes at 5 (1 above input) cost 0.20, 100k for an hour at 8 (4 above)
    # cost 0.40: 3.80 - 0.20 - 0.40
    (_run(read=M, written=300_000, for_an_hour=100_000), 3.2),
    # written for an hour and never read: 1M at 4 above input
    (_run(written=M, for_an_hour=M), -4.0),
    # another model's prices: input 5, read 0.50, a five-minute write 6.25. 2M x 4.50 - 1M x 1.25
    (_run("claude-opus-5", read=2 * M, written=M), 7.75),
    # the cache did nothing, which cost and saved nothing whoever answered
    (_run("a-model-nobody-priced"), 0.0),
])
def test_the_saving_of_a_run_is_the_one_worked_out_by_hand(run, by_hand):
    assert saved_usd(run) == by_hand


@pytest.mark.parametrize("run", [
    _run("a-model-nobody-priced", read=M),
    _run(None, read=M),
    _run(read=M, written=10, for_an_hour=None),
    {"cache_read_tokens": M, "cache_creation_tokens": 0},   # a run stored before the model was
], ids=["no row for the model", "no model, or several", "a write of unknown lifetime", "an old run"])
def test_where_the_arithmetic_has_a_hole_the_saving_is_in_tokens_alone(run):
    assert saving([run]) == {"tokens": M, "usd": None, "unpriced_runs": 1, "subscription_runs": 0}


def test_a_run_that_did_not_say_what_the_cache_did_is_in_no_figure():
    silent = {"served_model": "claude-opus-5-6", "input_tokens": 9, "paid_by": "subscription"}

    assert saving([silent]) == {"tokens": None, "usd": None, "unpriced_runs": 0,
                                "subscription_runs": 0}
    assert saving([silent, _run(read=M)])["usd"] == 3.8


@pytest.mark.parametrize("said", ["claude-opus-5-6[1m]", "claude-opus-5-6-20300101",
                                  "claude-opus-5-6-20300101[1m]"])
def test_a_models_window_and_snapshot_are_not_another_model(said):
    assert price_of(said) == price_of("claude-opus-5-6")


# ── the price list ──────────────────────────────────────────────────────────────────────────────

_PRICED = ("{model: m, input: 4, cache_read: 1, cache_write_5m: 5, cache_write_1h: 8, "
           "as_of: 2030-01-01, source: 'https://example.com/prices'}")


def test_every_price_shipped_says_where_it_was_read_and_when():
    shipped = load_prices()

    assert shipped
    assert all(price.source.startswith("https://") and price.as_of for price in shipped.values())
    # a cached read is the cheap one and a write the dear one: two columns swapped would not be
    assert all(p.cache_read < p.input < p.cache_write_5m < p.cache_write_1h
               for p in shipped.values())


@pytest.mark.parametrize("rows, named", [
    ([_PRICED.replace(", source: 'https://example.com/prices'", "")], "source"),
    ([_PRICED.replace("as_of: 2030-01-01, ", "")], "as_of"),
    ([_PRICED.replace("as_of: 2030-01-01", "as_of: lately")], "as_of"),
    ([_PRICED.replace("cache_write_1h: 8, ", "")], "cache_write_1h"),
    ([_PRICED, _PRICED], "twice"),
], ids=["no source", "no date", "a date that is none", "a price missing", "a model written twice"])
def test_a_row_that_cannot_be_checked_is_refused(rows, named, tmp_path):
    listed = tmp_path / "prices.yaml"
    listed.write_text("prices:\n" + "".join(f"  - {row}\n" for row in rows), encoding="utf-8")

    with pytest.raises(ValueError, match=named):
        load_prices(listed)


# ── the read ────────────────────────────────────────────────────────────────────────────────────

ROWS = [
    _row(**_run(read=M), paid_by="subscription"),                                      # 3.80
    _row(role="review", day="2030-01-02", **_run("claude-opus-5", read=M)),             # 4.50
    _row(ticket="_product_answer_", role="product_answer", **_run("nobody", read=M)),
    _row(project="other", **_run(read=2 * M), paid_by="api"),                           # 7.60
]


def test_the_saving_is_said_by_role_day_and_model_and_for_the_project_and_the_deployment():
    read = dashboard(ROWS, project="acme")

    assert read["cache_by_role"]["executor"]["cache_saving"]["usd"] == 3.8
    assert read["cache_by_day"]["2030-01-02"]["cache_saving"]["usd"] == 4.5
    assert read["cache_by_model"]["opus"]["cache_saving"] == {
        "tokens": 3 * M, "usd": 8.3, "unpriced_runs": 1, "subscription_runs": 1}
    assert read["totals"]["cache_saving"]["usd"] == 8.3
    assert read["product"]["cache_saving"]["usd"] is None
    saved = read["cache_saving"]
    assert saved["basis"] == "api_list_price"
    assert {p: s["usd"] for p, s in saved["projects"].items()} == {"acme": 8.3, "other": 7.6}
    assert saved["deployment"] == {"tokens": 5 * M, "usd": 15.9, "unpriced_runs": 1,
                                   "subscription_runs": 1}
    assert [(r["cache_saved_usd"], r["paid_by"]) for r in read["runs"]] == [
        (3.8, "subscription"), (4.5, None), (None, None)]


def test_a_caller_confined_to_a_project_is_told_nothing_of_the_others():
    saved = dashboard(ROWS, project="acme", only=frozenset({"acme"}))["cache_saving"]

    assert list(saved["projects"]) == ["acme"]
    assert saved["deployment"] is None


# ── from the harness's own output to the stored row ─────────────────────────────────────────────

def _said_by(model, **over) -> dict:
    return {"type": "assistant", "message": {"id": "m1", "model": model, "content": []}, **over}


def _ended(read, written, for_an_hour=None, **over) -> dict:
    usage = {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": read,
             "cache_creation_input_tokens": written}
    if for_an_hour is not None:
        usage["cache_creation"] = {"ephemeral_1h_input_tokens": for_an_hour,
                                   "ephemeral_5m_input_tokens": written - for_an_hour}
    return {"type": "result", "result": "done", "usage": usage, **over}


def _stream(*events) -> str:
    return "\n".join(json.dumps(e) for e in events)


def test_the_stream_says_the_model_and_how_long_the_writes_live():
    res = _parse_stream(0, _stream(
        _said_by("claude-opus-5-6"),
        _said_by("claude-haiku-4-5", parent_tool_use_id="t1"),   # a subagent's
        _said_by("<synthetic>"),                                 # the CLI's own sentence
        _ended(M, 300, 100), _ended(0, 30, 10)))

    assert (res.served_model, res.cache_creation_1h_tokens) == ("claude-opus-5-6", 110)


def test_a_run_that_two_models_answered_has_no_model_to_be_priced_at():
    res = _parse_stream(0, _stream(_said_by("claude-fable-5-2"), _said_by("claude-opus-5-6"),
                                   _ended(M, 0, 0)))

    assert res.served_model is None and res.cache_read_tokens == M


def test_a_stream_that_says_no_lifetime_leaves_it_unknown():
    res = _parse_stream(0, _stream(_said_by("claude-opus-5-6"), _ended(M, 300)))

    assert res.cache_creation_1h_tokens is None


def _stopped_run(model="claude-opus-5-6", **over) -> str:
    usage = _ended(M, 300, 100)["usage"]
    return _stream({"type": "assistant", "message": {"id": "m1", "model": model, "content": [],
                                                     "usage": {**usage, **over}}})


def test_a_run_that_was_killed_says_them_from_its_messages():
    res = _parse_stream(137, _stopped_run())

    assert (res.served_model, res.cache_creation_1h_tokens) == ("claude-opus-5-6", 100)
    assert _parse_stream(137, _stopped_run(cache_creation=None)).cache_creation_1h_tokens is None


@pytest.mark.parametrize("helper, answered", [("claude-opus-5-6", "claude-opus-5-6"),
                                              ("claude-haiku-4-5", None)])
def test_a_run_that_was_killed_has_its_helpers_tokens_in_the_sum_and_their_model_too(helper,
                                                                                     answered):
    helped = {"type": "assistant", "parent_tool_use_id": "toolu_1", "message": {
        "id": "m2", "model": helper, "content": [], "usage": {**_ended(M, 300, 100)["usage"]}}}

    res = _parse_stream(137, f"{_stopped_run()}\n{_stream(helped)}")

    assert (res.cache_read_tokens, res.served_model) == (2 * M, answered)


def test_a_collector_is_sent_what_the_saving_needs():
    from beeverforge.observability import otel

    said = MetricRecord(project="acme", ticket="1", ts="2030-01-01T10:00:00+00:00", **_SAID)

    sent = {a["key"]: a["value"]["stringValue"] for a in otel._metric_attributes(said)}
    assert sent["beeverforge.served_model"] == "claude-opus-5-6"
    assert sent["beeverforge.paid_by"] == "api"
    assert json.loads(sent["beeverforge.read_again"]) == {"tool_call": 40_000}


def test_a_pass_of_two_runs_keeps_what_both_say_alike():
    def after(**over):
        cut, res = (_parse_stream(137, _stopped_run()) for _ in range(2))
        cut.paid_by = res.paid_by = "api"
        return _after_the_cut(cut, res.model_copy(update=over))

    same, other = after(), after(served_model="claude-opus-5", paid_by="subscription")
    assert (same.cache_creation_1h_tokens, same.served_model, same.paid_by) == (
        200, "claude-opus-5-6", "api")
    assert (other.served_model, other.paid_by) == (None, None)


# ── who paid ────────────────────────────────────────────────────────────────────────────────────

class _Box:
    def __init__(self, *names):
        self.extra_env = names


@pytest.fixture
def held(monkeypatch):
    for name in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL",
                 *claude_code._A_CLOUDS_SWITCH):
        monkeypatch.delenv(name, raising=False)
    return lambda **env: [monkeypatch.setenv(k, v) for k, v in env.items()]


@pytest.mark.parametrize("env, chosen, names, payer", [
    ({}, {"type": "subscription"}, (), "subscription"),
    ({}, {"type": "api"}, (), "api"),
    ({"CLAUDE_CODE_OAUTH_TOKEN": "made-up"}, None, (), "subscription"),
    ({"ANTHROPIC_API_KEY": "made-up"}, None, (), "api"),
    ({"CLAUDE_CODE_OAUTH_TOKEN": "made-up", "ANTHROPIC_API_KEY": "made-up"}, None, (), None),
    ({}, None, (), None),
    ({"CLAUDE_CODE_USE_FOUNDRY": "1"}, {"type": "subscription"},
     ("CLAUDE_CODE_USE_FOUNDRY",), "api"),
    # the worker's switch, which this project's box is not given
    ({"CLAUDE_CODE_USE_FOUNDRY": "1"}, {"type": "subscription"}, (), "subscription"),
    ({"ANTHROPIC_BASE_URL": "https://gateway.example.com"}, {"type": "api"},
     ("ANTHROPIC_BASE_URL",), None),
], ids=["a subscription of the pool", "a key of the pool", "one token", "one key", "both",
        "none held", "a cloud's service", "another project's service", "a gateway"])
def test_what_paid_is_said_where_it_is_known(env, chosen, names, payer, held):
    held(**env)

    assert who_pays(_Box(*names), chosen) == payer


def test_a_job_says_of_each_of_its_runs_the_model_and_what_paid(job):  # noqa: F811
    result, _, _ = job((0, _stream(_said_by("claude-opus-5-6"), _ended(M, 300, 100))))

    # the worker of `job` holds one subscription token
    assert [(r.served_model, r.cache_creation_1h_tokens, r.paid_by)
            for r in result.agent_runs if r.harness == "claude_code"] == [
        ("claude-opus-5-6", 100, "subscription")]


# ── through the doors that store a run ──────────────────────────────────────────────────────────

@pytest.fixture
def stored(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))

    def read() -> dict:
        (run,) = cost_dashboard(project="acme")["runs"]
        return run

    return read


#: 1M read and 300k written, 100k of them for an hour: the 3.20 worked out above
_SAID = {"cache_read_tokens": M, "cache_creation_tokens": 300_000,
         "cache_creation_1h_tokens": 100_000, "served_model": "claude-opus-5-6", "paid_by": "api",
         "read_again": {"tool_call": 40_000}}


def _by_a_job(res):
    from beeverforge.observability.job_record import record_job
    from beeverforge.orchestrator.machine import JobRunner

    runner = JobRunner.__new__(JobRunner)
    runner._count(res, role="executor")
    # as the workflow hands them to the activity that stores them
    record_job(project="acme", issue="1", ts="2030-01-01T10:00:00",
               agent_runs=[m.model_dump() for m in runner._agent_runs])


def _outside_a_job(res):
    from beeverforge.observability.job_record import record_one_pass

    record_one_pass(project="acme", ticket="backfill:web", role="backfill", result=res)


def _by_the_tech_lead(res):
    from types import SimpleNamespace

    from beeverforge.techlead import conversation

    conversation._record_chat_spend(SimpleNamespace(name="acme"), conversation._spent(res))


def _by_the_product_role(res):
    from beeverforge.product import role

    role.meter("acme", "claude_code", res, "product_answer")


@pytest.mark.parametrize("store", [_by_a_job, _outside_a_job, _by_the_tech_lead,
                                   _by_the_product_role])
def test_every_door_that_stores_a_run_keeps_what_the_saving_needs(store, stored):
    from beeverforge.contracts import AgentRunResult

    store(AgentRunResult(ok=True, summary="done", harness="claude_code", **_SAID))

    run = stored()
    assert {name: run[name] for name in _SAID} == _SAID
    assert run["cache_saved_usd"] == 3.2


@pytest.mark.parametrize("rc, over", [(0, {}), (1, {"is_error": True})],
                         ids=["a verdict", "a run that ended in error"])
def test_a_review_read_from_the_clis_stream_keeps_it_too(rc, over, stored, held):
    from beeverforge.observability.job_record import record_job
    from beeverforge.orchestrator.machine import JobRunner

    held(ANTHROPIC_API_KEY="made-up")
    verdict = json.dumps({"decision": "approved", "score": 90, "summary": "fine"})
    runner = JobRunner.__new__(JobRunner)
    runner._count_review(_review(_stream(_said_by("claude-opus-5-6"), _ended(
        M, 300_000, 100_000, result=verdict, total_cost_usd=0.1, **over)), rc))
    record_job(project="acme", issue="1", ts="2030-01-01T10:00:00", agent_runs=runner._agent_runs)

    run = stored()
    # the one request of this stream is of a review that opened with it: nothing to send again
    assert {name: run[name] for name in _SAID} == {**_SAID, "read_again": None}
    assert run["cache_saved_usd"] == 3.2
