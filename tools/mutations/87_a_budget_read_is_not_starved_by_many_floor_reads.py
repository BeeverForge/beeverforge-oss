"""#87: a budget read that falls due during many floor reads is not starved by their box reads.

One row: each floor read runs its own box read instead of joining the shared one, so more floor
reads than the default executor has workers fill it and the budget read queues behind them.
"""

TEST = "tests/test_the_floors_box_read_is_shared_and_bounded.py"
READING = "beeverforge/floor/reading.py"

MUTATIONS = [
    ("every floor read runs its own box read — the default executor fills and the budget starves",
     READING,
     "_projects_read.shared(lambda flight: _read_projects()), deadline)",
     "_read_projects(), deadline)"),
]
