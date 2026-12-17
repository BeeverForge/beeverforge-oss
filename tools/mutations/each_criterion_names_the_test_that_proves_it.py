"""Each criterion proven by a test names its test, and the end checks it — proven by breaking it.

THE CLAIMS, each held by `tests/test_each_criterion_names_the_test_that_proves_it.py`:

  1. **The hand-over is read, bounded and tolerant**: the last block, by criterion.
  2. **A named test must be there**, at the head of the change, and be a test.
  3. **A gate that passed must run it**, by its runner, the kind of file and the project's inventory.
  4. **What is missing is ONE repair pass** that says which; a pass that only names runs nothing again.
  5. **"Could not look" is neither "there" nor "not there"**.
  6. **A job begun before the rule keeps the per-card one**, on either box.
  7. **A head read again looks for the same names.**
"""

TEST = "tests/test_each_criterion_names_the_test_that_proves_it.py"

PLAN = "beeverforge/review/plan.py"
EVIDENCE = "beeverforge/review/evidence.py"
POLICY = "beeverforge/orchestrator/merge_policy.py"
MACHINE = "beeverforge/orchestrator/machine.py"
HANDOVER = "beeverforge/contracts/handover.py"
CRITERIA = "beeverforge/contracts/criteria.py"
RUN = "beeverforge/contracts/run.py"
BASE = "beeverforge/adapters/agent/base.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
BOXED = "beeverforge/runtime/boxed_job.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ENGINE = "tests/test_a_job_begun_before_criteria_named_their_tests.py"

MUTATIONS = [
    # ── 1. the hand-over ───────────────────────────────────────────────────────────────────────
    ("the first block is read, not the last", HANDOVER,
     "    for raw in reversed(_BLOCK.findall(text or \"\")):\n",
     "    for raw in _BLOCK.findall(text or \"\"):\n"),
    ("the names of one criterion are not bounded", HANDOVER,
     "list(dict.fromkeys(names))[:NAMES_PER_CRITERION]", "list(dict.fromkeys(names))"),
    ("the block is published as the agent's account", MACHINE,
     "            account = without_proven_by(final_text(agent_result))\n",
     "            account = final_text(agent_result)\n"),

    # ── 2. it is there ─────────────────────────────────────────────────────────────────────────
    ("a criterion nobody named a test for is proven", PLAN,
     "    if not mine:\n        return NOT_NAMED, \"\"\n",
     "    if not mine:\n        return \"\", \"some test\"\n"),
    ("a named test that is not there proves it", PLAN,
     "    if any(n.found is False for n in mine):\n        return NAMED_MISSING, \"\"\n", ""),
    ("one of two named tests is enough", PLAN,
     "    if any(n.found is False for n in mine):\n",
     "    if all(n.found is False for n in mine):\n"),
    ("the test's name is not looked for in its file", HANDOVER,
     "        there = (f\"git show {at} 2>/dev/null | grep -qF {wanted}\" if inner else \"true\")\n",
     "        there = \"true\"\n"),
    ("a folder is a test", HANDOVER,
     " = blob ] && {there} '\n", " != \"\" ] && {there} '\n"),
    ("any file of the repository is a test", HANDOVER,
     "    return bool(inner) or is_a_test_path(path)\n", "    return True\n"),
    ("a path that leaves the repository is asked for", HANDOVER,
     "    if not path or path.startswith((\"/\", \"~\")) or \"..\" in path.split(\"/\"):\n"
     "        return False\n", "", TEST + "::test_a_name_outside_the_repository_is_never_looked_for"),

    # ── 3. a gate runs it ──────────────────────────────────────────────────────────────────────
    ("a green gate of another stack proves it", PLAN,
     "        runs = [] if n.collected is False else gates_that_run(in_the_file(n.test)[0], gates)\n",
     "        runs = [] if n.collected is False else [\"test\"]\n"),
    ("a gate that hides its runner is said to run nothing", CRITERIA,
     "        if kind in runs or (name in tests and not runs):\n",
     "        if kind in runs:\n"),
    ("the project's own inventory is not asked", MACHINE,
     "            \"collected\": _listed_in(inventory, r.test)}) for r in rows]\n",
     "            \"collected\": None}) for r in rows]\n"),

    # ── 4. one repair pass ─────────────────────────────────────────────────────────────────────
    ("a criterion with no named test earns no pass", PLAN,
     "REPAIRABLE = frozenset({NO_TEST, NOT_NAMED, NAMED_MISSING, NAMED_NOT_RUN})\n",
     "REPAIRABLE = frozenset({NO_TEST})\n"),
    ("the pass is not told which criterion", MACHINE,
     "        words=\"\\n\".join([\"What is missing:\", *missing]))\n", "        words=\"\")\n"),
    ("a pass that only named its tests is read again", MACHINE,
     "        if head and head == before:\n", "        if False:\n"),
    ("what a repair pass names is dropped", MACHINE,
     "            self._handed = {**getattr(self, \"_handed\", {}), **named}\n",
     "            self._handed = getattr(self, \"_handed\", {}) or named\n"),
    ("the test the card itself names does not count", MACHINE,
     "handed.get(n) or ([d.proof.what] if is_a_test_path(d.proof.what) else [])",
     "handed.get(n) or []"),

    # ── 5. could not look ──────────────────────────────────────────────────────────────────────
    ("a look cut short is an answer", HANDOVER,
     " if \"end\" in said else None\n", "\n"),
    ("a name nobody could look for is missing", PLAN,
     "    if any(n.found is None for n in mine):\n        return TESTS_UNREAD, \"\"\n",
     "    if any(n.found is None for n in mine):\n        return NAMED_MISSING, \"\"\n"),

    # ── 6. before the rule ─────────────────────────────────────────────────────────────────────
    ("a job begun before the rule is held for names", MACHINE,
     "        if not getattr(self, \"_names_tests\", False):\n            return None\n",
     "        if not getattr(self, \"_names_tests\", False):\n            return []\n"),
    ("the merge never reads the names", POLICY,
     "                  named=result.named_tests, files", "                  files"),
    ("the verdict a person reads goes by the card", EVIDENCE,
     "            happened = (tests_changed if named is None else\n",
     "            happened = (tests_changed if True else\n"),
    ("a remote box is told to ask for names whenever it was begun", ACTIVITIES,
     "    return {\"BEEVERFORGE_NAMES_TESTS\": \"1\"} if names_tests else {}\n",
     "    return {\"BEEVERFORGE_NAMES_TESTS\": \"1\"}\n"),
    ("a job recorded before the rule is asked for names when it resumes", WORKFLOW,
     "                names_tests=workflow.patched(_NAMES_ITS_TESTS),\n",
     "                names_tests=True,\n", ENGINE),
    ("a pass at the gate turns a per-card job into one held for names", WORKFLOW,
     "        if named and result.named_tests is not None:\n", "        if named:\n"
     "            result.named_tests = result.named_tests or []\n", ENGINE),
    ("a box told nothing asks for names", BOXED,
     "        names_tests=env.get(\"BEEVERFORGE_NAMES_TESTS\") == \"1\",\n",
     "        names_tests=True,\n"),
    ("the builder is never asked", MACHINE,
     "        ctx.name_the_tests = bool(getattr(self, \"_names_tests\", False))\n", ""),
    ("the brief does not say which criteria", BASE,
     "    if by_a_test and name_the_tests:\n", "    if False:\n"),

    # ── 7. a head read again ───────────────────────────────────────────────────────────────────
    ("the decision's inputs forget the names", RUN,
     "            \"named_tests\": True,\n", ""),
    ("a new head is not asked for them", MACHINE,
     "        self._names_tests, self._handed = _named_by((decided_from or {}).get("
     "\"named_tests\"))\n",
     "        self._names_tests, self._handed = False, {}\n"),
    ("a test a pass moved is looked for where it was", WORKFLOW,
     "                                  if n.criterion not in again] + list(named)\n",
     "                                  if n.criterion not in again or True] + []\n", ENGINE),
    ("a pass at the gate does not hand back what it named", MACHINE,
     "                             for t in names] or None,\n",
     "                             for t in names] and None,\n"),
]
