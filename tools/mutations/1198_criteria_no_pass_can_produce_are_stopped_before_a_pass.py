"""Criteria no pass can produce are stopped before sizing or splitting — proven by breaking it.

THE CLAIMS:

  1. A card whose criterion asks for a live lane, a manual run, a recorded result or a person's
     check is held before sizing, naming the criterion and asking for a test CI runs.
  2. A split child whose criterion asks for the same is refused before any child is created.
  3. The shapes are refused wherever they appear; a criterion a pass can prove is not touched.
  4. The manifest switch skips the check and nothing else.
"""

TEST = "tests/test_criteria_no_pass_can_produce_are_stopped_before_a_pass.py"

UNMEETABLE = "beeverforge/orchestrator/unmeetable.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("the pre-flight lets a criterion no pass can produce through to sizing", ACTIVITIES,
     "    if getattr(manifest.preflight, \"unmeetable_criteria\", \"on\") != \"off\":\n",
     "    if False:\n"),

    ("a split child with a criterion no pass can produce is still created", ACTIVITIES,
     "    if check_unmeetable:\n", "    if False:\n"),

    ("a live factory lane is mistaken for something a pass can prove", UNMEETABLE,
     "        return \"a live run\"\n", "        return None\n"),

    ("a manual run is mistaken for something a pass can prove", UNMEETABLE,
     "        return \"a manual run\"\n", "        return None\n"),

    ("the manifest switch does not turn the check off", ACTIVITIES,
     "    if getattr(manifest.preflight, \"unmeetable_criteria\", \"on\") != \"off\":\n",
     "    if True:\n"),
]
