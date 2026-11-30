"""#605, proven by breaking it — the Cost panel counts board work as tasks and shows the product
role's calls apart.

THE CLAIMS, each a rule the guard states over cases read from the code:

  1. **What is board work is decided once** (`run_kind`): a ticket that ran as a job, else a
     product-role run is the product's, else a real card's.
  2. **The task figures count board work only**: the per-task rows, TASKS, the average cost.
  3. **The product section counts the calls by kind**, and TOTAL COST gives both parts.
  4. **The panel's re-aggregation keeps the split** when a filter changes.

The guard under test is `tests/test_the_cost_panel_counts_board_work_as_tasks.py`.
"""

TEST = "tests/test_the_cost_panel_counts_board_work_as_tasks.py"

VIEW = "beeverforge/api/metrics_view.py"
PANEL = "beeverforge/api/panel.html"

MUTATIONS = [
    # ── 1. one place decides ───────────────────────────────────────────────────────────────────
    ("a ticket that ran as a job is no longer board work by that fact alone", VIEW,
     "    if str(run.get(\"ticket\")) in jobs:\n        return BOARD\n",
     ""),

    ("a product role no longer makes a card-less run the product's", VIEW,
     "str(run.get(\"role\") or \"\").startswith(\"product\")",
     "str(run.get(\"role\") or \"\").startswith(\"nonesuch\")"),

    ("the run sent to the panel is always board work", VIEW,
     "\"ticket\": str(r.get(\"ticket\")), \"kind\": kind,",
     "\"ticket\": str(r.get(\"ticket\")), \"kind\": BOARD,"),

    # ── 2. the task figures ────────────────────────────────────────────────────────────────────
    ("the per-task rows roll up every run, the product's calls included", VIEW,
     "    for r in board_runs:\n        tk = str(r.get(\"ticket\"))",
     "    for r in runs:\n        tk = str(r.get(\"ticket\"))"),

    ("the average cost per task divides the total, product calls and all", VIEW,
     "round(board_cost / n, 4) if n else 0.0,",
     "round(total_cost / n, 4) if n else 0.0,"),

    # ── 3. the product section and the total ───────────────────────────────────────────────────
    ("the product section files every call under one kind", VIEW,
     "        kind = str(r.get(\"role\") or str(r.get(\"ticket\") or \"\").strip(\"_\")"
     " or \"unknown\")",
     "        kind = \"product\""),

    ("the product section's average cost is the sum, not per call", VIEW,
     "round(cost / len(calls), 4) if calls else 0.0,",
     "round(cost, 4) if calls else 0.0,"),

    ("the totals give no product part", VIEW,
     "\"product_cost_usd\": product[\"cost_usd\"],",
     "\"product_cost_usd\": 0.0,"),

    # ── 4. the panel's re-aggregation ──────────────────────────────────────────────────────────
    ("the panel's board is every run, whatever its kind", PANEL,
     "  let board=runs.filter(r=>r.kind!==\"product\");",
     "  let board=runs;"),

    ("the panel finds no product call among the runs", PANEL,
     "  const product=runs.filter(r=>r.kind===\"product\");",
     "  const product=[];"),
]
