"""Run with the repository's tools/mutate.py from 3fa4c123^."""

TEST = ("tests/test_the_cost_read_counts_every_token.py"
        "::test_a_partial_cache_report_adds_only_the_count_it_gives_and_leaves_the_share_alone")
VIEW = "beeverforge/api/metrics_view.py"
MUTATIONS = [
    ("Discard a read without a write", VIEW, "if read is not None:",
     "if read is not None and written is not None:"),
    ("Discard a write without a read", VIEW, "if written is not None:",
     "if written is not None and read is not None:"),
]
