"""A criterion the review proved by reading is proven on every surface that reads the merge.

THE CHECK: the pull request said "1 passed, 1 unknown" of a card's two criteria, and the list of
what holds the product said "none of its 2 criteria could be executed" of the same card — the
`verdict` query's projection left each criterion's proof out, so its readers counted a criterion
proved by reading as one nothing verified.
"""

TEST = "tests/test_a_criterion_proven_by_reading_is_proven_wherever_the_merge_is_read.py"
VERDICT = "beeverforge/review/verdict.py"

MUTATIONS = [
    ("THE CHECK: the verdict query leaves each criterion's proof out", VERDICT,
     "                        \"proof\": getattr(c, \"proof\", None) or \"\",\n", ""),
    ("a criterion proved by reading is counted as unverified", VERDICT,
     "        elif proof == \"reading\":\n",
     "        elif False:\n"),
]
