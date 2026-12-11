"""A front routed to the requirements is not counted as a task (found on a real-model run:
"Requirement 1 became 4 tasks: #26, #27, #28.").

The worker's row for a result carries `routed`, so the panel's rendering keeps the routed front out
of the cards it counts.
"""

TEST = "tests/test_a_front_routed_to_the_requirements_is_not_counted_as_a_task.py"

MUTATIONS = [
    ("the worker's row drops the routed front", "beeverforge/runtime/temporal/activities.py",
     "            \"routed\": dict(r.routed) if getattr(r, \"routed\", None) else None,\n",
     "            \"routed\": None,\n"),

    ("a routed front is counted among the cards", "beeverforge/product/confirm.py",
     "        cards = [r for r in results if not getattr(r, \"routed\", None)]\n",
     "        cards = list(results)\n"),
]
