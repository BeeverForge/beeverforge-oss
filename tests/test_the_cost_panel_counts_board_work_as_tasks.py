"""#605 — the Cost panel counts board work as tasks and shows the product role's calls apart.

The product role records its runs as `agent_run` under pseudo-tickets (`_product_answer_`, …).
They used to become per-task rows and count in TASKS and the average cost, so one board job and
two cents-level calls read as three tasks. What is board work is decided ONCE, from the records
(`metrics_view.run_kind`), and the panel reads the `kind` the server sends on each run — it keeps no
list of pseudo-ticket names. The panel's aggregation runs under node here, never read as text.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from beeverforge.api.metrics_view import dashboard
from tests.test_a_refusal_is_not_an_answer import CODE, _function
from tests.test_autonomy_is_read_from_the_record import life, measure, passes


def _run(ticket, role, cost, ts="2026-07-26T10:00:00", **more):
    return {"pk": "p", "kind": "agent_run", "ticket": ticket, "ts": ts, "role": role,
            "model": "opus", "harness": "claude_code", "cost_usd": cost, "num_turns": 2,
            "input_tokens": 100, "output_tokens": 50, **more}


def _job(ticket, wall, ts="2026-07-26T10:00:00", **more):
    return {"pk": "p", "kind": "job", "ticket": ticket, "ts": ts, "state": "merged",
            "wall_s": wall, "title": "a card", **more}


BOARD = [_run("7", "executor", 4.0), _job("7", 3600.0)]
PRODUCT = [_run("_product_answer_", "product_answer", 0.02, model="haiku",
                ts="2026-07-27T10:00:00"),
           _run("_product_draft_", "product_draft", 0.04, ts="2026-07-28T10:00:00")]


def test_product_calls_are_not_tasks():
    d = dashboard(BOARD + PRODUCT, project="p")
    assert d["totals"]["tasks"] == 1
    assert d["totals"]["avg_cost_per_task"] == 4.0
    assert d["totals"]["avg_wall_s"] == 3600.0
    assert [t["ticket"] for t in d["tasks"]] == ["7"]


def test_the_product_section_counts_calls_by_kind():
    product = dashboard(BOARD + PRODUCT, project="p")["product"]
    assert product["calls"] == 2
    assert product["by_kind"] == {
        "product_answer": {"calls": 1, "cost_usd": 0.02, "tokens": 150},
        "product_draft": {"calls": 1, "cost_usd": 0.04, "tokens": 150}}
    assert product["cost_usd"] == 0.06 and product["tokens"] == 300
    assert product["avg_cost_per_call"] == 0.03


def test_total_cost_is_board_plus_product_and_both_are_given():
    totals = dashboard(BOARD + PRODUCT, project="p")["totals"]
    assert totals["cost_usd"] == 4.06
    assert totals["board_cost_usd"] == 4.0 and totals["product_cost_usd"] == 0.06


def test_each_run_carries_its_kind():
    kinds = {r["ticket"]: r["kind"] for r in dashboard(BOARD + PRODUCT, project="p")["runs"]}
    assert kinds == {"7": "board", "_product_answer_": "product", "_product_draft_": "product"}


def test_a_ticket_that_ran_as_a_job_is_board_work_whatever_its_role_is_called():
    d = dashboard([_run("9", "product_refine", 1.0), _job("9", 60.0)], project="p")
    assert d["totals"]["tasks"] == 1 and d["product"]["calls"] == 0


def test_a_role_of_the_product_makes_a_card_less_run_product():
    d = dashboard([_run("12", "product_triage", 0.1)], project="p")
    assert d["product"]["calls"] == 1 and d["tasks"] == []


def test_a_project_without_product_activity_is_unchanged():
    d = dashboard(BOARD, project="p")
    assert d["totals"]["tasks"] == 1 and d["totals"]["cost_usd"] == 4.0
    assert d["totals"]["avg_cost_per_task"] == 4.0 and len(d["tasks"]) == 1
    assert d["product"] == {"calls": 0, "by_kind": {}, "cost_usd": 0.0, "tokens": 0,
                            "avg_cost_per_call": 0.0}
    assert d["totals"]["product_cost_usd"] == 0.0


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A deployment whose metrics store is a real SQLite file, with the project `acme`."""
    from beeverforge.contracts.project import Project
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.delenv("BEEVERFORGE_METRICS_TABLE", raising=False)
    ProjectRegistry().add(Project(name="acme", repo_path=str(tmp_path / "acme")))
    return SqliteMetricsSink(tmp_path / "metrics.db")


def test_merged_untouched_and_code_passes_count_board_work_only(store):
    """Both figures are read from the card's record and its passes (`observability/autonomy.py`):
    the product role's calls — against a pseudo-ticket or against the card — are neither a code
    pass nor a repair, and a pseudo-ticket is no card, so the figures are the board's alone."""
    life(store, "7", "promoted", "pr_opened", "merged")
    passes("7", "executor")
    passes("_product_answer_", "product_answer", "product_answer")
    passes("7", "product_refine")
    block = measure()
    assert block["measured"] == 1 and block["first_pass"] == 1 and block["yield"] == 1.0
    assert block["code_passes"] == 1 and block["rework_rate"] == 1.0


# ── the panel's own aggregation, executed ───────────────────────────────────────────────────────

def _split(data: dict, flt: dict) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH")
    fn = _function("_dashSplit")
    assert fn, "the panel has no _dashSplit"
    arm = re.search(r"^function _arm\(.*$", CODE, re.M).group(0)
    has = re.search(r"^function _hasMap\(.*$", CODE, re.M).group(0)
    script = (f"{arm}\n{has}\n{fn}\nconst d={json.dumps(data)},f={json.dumps(flt)};"
              "const s=_dashSplit(d,f);console.log(JSON.stringify({"
              "tasks:s.tasks.map(t=>t.ticket),board:s.board.length,product:s.product.length,"
              "cost:s.cost,productCost:s.productCost,boardCost:s.boardCost}))")
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout)


NONE = {"model": "", "harness": "", "role": "", "know": "", "from": "", "to": ""}
DATA = dashboard(BOARD + PRODUCT, project="p")


def test_the_panel_keeps_the_split_with_no_filter():
    got = _split(DATA, NONE)
    assert got["tasks"] == ["7"] and got["board"] == 1 and got["product"] == 2
    assert round(got["cost"], 2) == 4.06 and round(got["productCost"], 2) == 0.06


@pytest.mark.parametrize("flt,tasks,product", [
    ({"model": "haiku"}, [], 1),
    ({"harness": "claude_code"}, ["7"], 2),
    ({"role": "product_draft"}, [], 1),
    ({"from": "2026-07-27"}, [], 2),
    ({"to": "2026-07-26"}, ["7"], 0),
    ({"know": "without"}, ["7"], 2),
])
def test_the_panel_keeps_the_split_when_a_filter_changes(flt, tasks, product):
    got = _split(DATA, {**NONE, **flt})
    assert got["tasks"] == tasks and got["product"] == product
    assert got["board"] == len(tasks)


def test_the_panel_names_no_pseudo_ticket():
    assert "_product_" not in CODE
