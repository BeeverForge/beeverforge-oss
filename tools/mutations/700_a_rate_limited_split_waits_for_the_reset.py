"""#700: a rate-limited split waits for `reset_at` on a durable timer, then retries.

Each cut shortens or removes the wait; the retry would then land before the reset and the test that
reads the workflow-side time of the second call goes red.
"""

TEST = "tests/test_temporal_workflow.py::test_a_rate_limited_split_waits_for_the_reset_and_retries"
PARK_TEST = ("tests/test_temporal_workflow.py::"
             "test_a_split_still_rate_limited_after_the_bound_parks_naming_limit_and_reset")
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    ("the wait is cut to one second, whatever the reset says "
     "(test_a_rate_limited_split_waits_for_the_reset_and_retries)", WORKFLOW,
     "                        wait = min(max(reset_at - workflow.now().timestamp(), 1.0),\n"
     "                                   _MAX_SPLIT_RATE_WAIT_S)\n",
     "                        wait = 1.0\n"),

    ("the wait is removed: the split is asked again at once "
     "(test_a_rate_limited_split_waits_for_the_reset_and_retries)", WORKFLOW,
     "                        await workflow.sleep(wait)\n                        continue\n",
     "                        continue\n"),

    ("the park note no longer names the reset time "
     "(test_a_split_still_rate_limited_after_the_bound_parks_naming_limit_and_reset)", WORKFLOW,
     "waits (resets at {_utc(reset_at)})\")",
     "waits (resets at {_utc(reset_at + 1)})\")",
     PARK_TEST),
]
