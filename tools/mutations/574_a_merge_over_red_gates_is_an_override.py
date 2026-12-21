"""#574, second half, proven by breaking it: a job parked because its last gates were red refuses a
`merge`, naming them, and takes one that says it is an override, which is recorded.

ROWS 1-2 ARE THE PARK: it says it hears a `merge` only for gates that hold the job. ROWS 3-5 ARE THE
REFUSAL and the answer that passes it. ROWS 6-8 ARE WHO MAY: a person, not the Tech Lead, and only
what the panel sealed. ROWS 9-10 ARE THE JOBS BEFORE THIS and the park's own deadline.
"""

TEST = "tests/test_a_merge_over_red_gates_is_an_override.py"

CATALOG = "beeverforge/actions/catalog.py"
VIEW = "beeverforge/runtime/temporal/view.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    ("an advisory gate that failed holds the job", WORKFLOW,
     "        red = [v.name for v in parked.validations if not v.passed and not v.advisory]\n",
     "        red = [v.name for v in parked.validations if not v.passed]\n"),

    ("a park whose gates are green hears a merge", WORKFLOW,
     "        if not (red and parked.pr_url and parked.finished is not None\n",
     "        if not (parked.pr_url and parked.finished is not None\n"),

    ("a merge is let through without saying it is an override", VIEW,
     "        if not override:\n            raise GatesAreRed(red)\n",
     "        if False:\n            raise GatesAreRed(red)\n"),

    ("the job's history does not say the merge was over red gates", VIEW,
     "        instruction = \"over red gates: \" + \", \".join(red)\n",
     "        instruction = \"\"\n"),

    ("the answer does not name the gates it was given over", CATALOG,
     "        + (f\", over gates that failed: {_named(red)}\" if red else \"\")\n",
     "        + \"\"\n"),

    ("the Tech Lead may merge over red gates", CATALOG,
     "    if over and getattr(by, \"id\", \"\") == \"techlead\":\n",
     "    if False:\n"),

    ("an answer nobody sealed takes the job out of its park", WORKFLOW,
     "            if gate and await self._gate_sealed(\n"
     "                    \"human_merge_gate\",\n",
     "            if gate and True or await self._gate_sealed(\n"
     "                    \"human_merge_gate\",\n"),

    ("a sealed override is not acted on at once, and the watch asks for it again", WORKFLOW,
     "                self._held_pass = dict(gate)\n"
     "                return act, choice, by_a_person\n",
     "                self._gate = gate\n"
     "                return act, choice, by_a_person\n"),

    ("a job parked before this one hears a merge", WORKFLOW,
     "                and workflow.patched(_RED_GATES_HEAR_A_MERGE)):\n",
     "                and True):\n"),

    ("an answer nobody sealed keeps the park open past its deadline", WORKFLOW,
     "                \"impediment\", parked, timeout - (workflow.now() - began), default,\n",
     "                \"impediment\", parked, timeout, default,\n"),
]
