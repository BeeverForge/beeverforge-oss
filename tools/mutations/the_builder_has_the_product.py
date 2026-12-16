"""What the builder lacks is said, proven by breaking it.

THE CLAIMS, each held by the test file its section names unless a row names another target:

  3. **What is missing is said** (`tests/test_what_the_builder_lacks_is_said.py`): the
     missing-material block read word for word, bounded, withheld of credentials; the run ends
     needing refinement with it, before any gate or repair; without one the end says the builder
     gave no reason.
"""

TEST = "tests/test_what_the_builder_lacks_is_said.py"
LACKS = "tests/test_what_the_builder_lacks_is_said.py"

MACHINE = "beeverforge/orchestrator/machine.py"
EXECUTOR_MD = "beeverforge/org_defaults/roles/executor.md"
REFINEMENT = "beeverforge/contracts/refinement.py"

MUTATIONS = [
    # ── 3. what is missing is said ───────────────────────────────────────────────────────────────
    ("a finished pass's block is not read", MACHINE,
     "            lacking = _finding_of(agent_result)\n"
     "            if lacking is not None and self._unchanged(ws, base):",
     "            lacking = None\n"
     "            if lacking is not None and self._unchanged(ws, base):",
     LACKS),

    ("a stopped pass's block is not read, and the ladder recovers it", MACHINE,
     "                lacking = _finding_of(agent_result)\n                if lacking is not None and self._left_as_found(ws, base):\n",
     "                lacking = None\n                if lacking is not None and self._left_as_found(ws, base):\n",
     LACKS),

    ("a block beside a change wins over the change", MACHINE,
     "            if lacking is not None and self._unchanged(ws, base):",
     "            if lacking is not None:",
     LACKS),

    ("the generic sentence wins over the finding", MACHINE,
     "    if finding is not None:\n"
     '        return (f"the agent finished its pass and changed nothing on `{branch}`, so',
     "    if False:\n"
     '        return (f"the agent finished its pass and changed nothing on `{branch}`, so',
     LACKS),

    # RE-PINNED 2026-12-10: the sentence ends with the agent's last words, the generic remedy gone
    ("without a block the end no longer says the builder gave no reason", MACHINE,
     '            f"no reason, so “{title}” has no change delivered and no pull request.{left}")',
     '            f"so “{title}” has no change delivered and no pull request.{left}")',
     LACKS),

    ("a credential in the builder's words reaches the card", MACHINE,
     "        found = parse_missing_material(text, withhold=_without_credentials)",
     "        found = parse_missing_material(text)",
     LACKS),

    ("the first block is taken, not the last", REFINEMENT,
     "    for raw in reversed(_blocks(text)):",
     "    for raw in _blocks(text):",
     LACKS),

    ("a block that says nothing is taken for one", REFINEMENT,
     "        if not needed:\n            continue\n",
     "",
     LACKS),

    ("the role loses the missing-material way out", EXECUTOR_MD,
     '{"missing_material": {',
     '{"lacking": {',
     LACKS),
]
