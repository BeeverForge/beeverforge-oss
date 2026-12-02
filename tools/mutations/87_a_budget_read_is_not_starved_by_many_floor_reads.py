"""#87: a budget read that falls due during many floor reads is not starved by their box reads.

One row: each floor read runs its own box read instead of joining the shared one, so more floor
reads than the default executor has workers fill it and the budget read queues behind them.

THE ROW RUNS ONE TEST, the one that asserts the budget and nothing else (the review of #802): run
over the whole file it is red from plan 85's tests of the shared read, whatever the budget does,
and a red that cannot say which assertion failed proves nothing about starvation.
"""

TEST = "tests/test_the_floors_box_read_is_shared_and_bounded.py"
BUDGET_TEST = (TEST + "::test_a_budget_read_due_among_many_floor_reads_is_answered_in_time")
READING = "beeverforge/floor/reading.py"

MUTATIONS = [
    ("every floor read runs its own box read — the default executor fills and the budget starves",
     READING,
     "_projects_read.shared(lambda flight: _read_projects()), deadline)",
     "_read_projects(), deadline)", BUDGET_TEST),
]
