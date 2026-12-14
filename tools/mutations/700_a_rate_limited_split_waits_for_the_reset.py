"""#700: a rate-limited split waits for `reset_at` on a durable timer, then retries.

Each cut shortens or removes the wait; the retry would then land before the reset and the test that
reads the workflow-side time of the second call goes red.
"""

TEST = "tests/test_temporal_workflow.py::test_a_rate_limited_split_waits_for_the_reset_and_retries"
PARK_TEST = ("tests/test_temporal_workflow.py::"
             "test_a_split_still_rate_limited_after_the_bound_parks_naming_limit_and_reset")
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CONVERSION_TEST = "tests/test_a_rate_limited_split_raises_its_reset_to_the_workflow.py"
CAUSE_TEST = ("tests/test_temporal_workflow.py::"
              "test_the_park_after_the_bound_declares_the_ticket_as_its_cause")
REPLAY_TEST = ("tests/test_temporal_workflow.py::"
               "test_a_history_recorded_before_the_marker_replays_on_the_park_path")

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

    ("the engine may retry a rate limit (the conversion test)", ACTIVITIES,
     "type=\"RateLimited\",\n                               non_retryable=True)",
     "type=\"RateLimited\",\n                               non_retryable=False)",
     CONVERSION_TEST),

    ("the error drops the reset from its details (the conversion test)", ACTIVITIES,
     "raise ApplicationError(str(exc), exc.reset_at, type=",
     "raise ApplicationError(str(exc), type=",
     CONVERSION_TEST),

    ("the error is typed as something else (the conversion test)", ACTIVITIES,
     "type=\"RateLimited\",\n                               non_retryable=True)",
     "type=\"Throttled\",\n                               non_retryable=True)",
     CONVERSION_TEST),

    ("the park no longer declares its cause (the cause test)", WORKFLOW,
     "hold_cause=CAUSE_REQUIREMENT if reset_at is not None or refusal else \"\",",
     "hold_cause=\"\",",
     CAUSE_TEST),

    ("the wait is not behind its patch marker: a pre-marker history diverges (the replay test)",
     WORKFLOW,
     "reset_at = _rate_limit_reset(exc) if workflow.patched(\n"
     "                        \"split-waits-for-rate-limit\") else None",
     "reset_at = _rate_limit_reset(exc)",
     REPLAY_TEST),
]
