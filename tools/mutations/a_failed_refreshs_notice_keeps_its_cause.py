"""A refresh that failed every try tells the operators the last real cause its tries ended with,
and says when a restart interrupted the last one."""

TEST = "tests/test_a_failed_refreshs_notice_keeps_its_cause.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
READY = "beeverforge/runtime/ready.py"

MUTATIONS = [
    ("the last try's end is the cause said, a restart included", WORKFLOW,
     "    why = next((said for said, step in reversed(ends) if step is None), \"\")\n",
     "    why = ends[-1][0] if ends else \"\"\n"),
    ("a worker that stopped answering is read as a cause", WORKFLOW,
     "    if isinstance(cause, TimedOut) and cause.type == TimeoutType.HEARTBEAT:\n",
     "    if False:\n"),
    ("the tries are the engine's again, and only the last one's failure is seen", WORKFLOW,
     "        if workflow.patched(_EACH_TRY_KEEPS_ITS_CAUSE):\n            ends: list",
     "        if False:\n            ends: list"),
    ("the operators are not told the last try was interrupted", READY,
     "    if not interrupted:\n        return said\n",
     "    if True:\n        return said\n"),
]
