"""Cut each place the reviewer is handed the project's decision records, one at a time (#81)."""

TEST = "tests/test_the_reviewer_is_handed_the_projects_decision_records.py"

_MACHINE = "beeverforge/orchestrator/machine.py"
_CONTEXT = "beeverforge/orchestrator/context.py"
_CALL = "constraints=self._review_constraints()"

MUTATIONS = [
    ("`build_review_prompt` renders no records",
     "beeverforge/adapters/reviewer/harness.py",
     "    parts.extend(constraint_sections(ri.constraints))",
     "    pass"),
    ("`ClaudeCodeReviewer._prompt` renders no records",
     "beeverforge/adapters/reviewer/claude_code.py",
     "        parts.extend(constraint_sections(ri.constraints))",
     "        pass"),
    ("the records are rendered unfenced",
     "beeverforge/adapters/reviewer/base.py",
     '    fenced = "\\n\\n".join("\\n".join(_fenced(nonce, text)) for text in constraints)',
     '    fenced = "\\n\\n".join(constraints)'),
    ("the records' fence marker is not drawn against the records",
     "beeverforge/adapters/reviewer/base.py",
     "    nonce = _marker_nonce(constraints)",
     '    nonce = "00000000"'),
    ("the first review of a job is handed no records",
     _MACHINE,
     "                        ticket=ticket, diff=diff, validations=result.validations,\n"
     "                        " + _CALL + ",",
     "                        ticket=ticket, diff=diff, validations=result.validations,"),
    ("the re-review after a review repair is handed no records",
     _MACHINE,
     "                            ticket=ticket, diff=diff, validations=result.validations,\n"
     "                            " + _CALL + ",",
     "                            ticket=ticket, diff=diff, validations=result.validations,"),
    ("the review after a CI repair is handed no records",
     _MACHINE,
     "validations=validations,\n                                             " + _CALL + "),",
     "validations=validations),"),
    ("the re-review of a pull request is handed no records",
     _MACHINE,
     "validations=[],\n                                         " + _CALL + "),",
     "validations=[]),"),
    ("the first-round review is handed no records",
     "beeverforge/onboarding/firstrun.py",
     "                    constraints=review_constraints(self.p.manifest(), "
     "Path(self.p.repo_path()))),",
     "                    ),"),
    ("the records are read from the job's own worktree, which the agent edited",
     _MACHINE,
     "        review = self.reviewer.review(sandbox=sandbox, workspace=workspace,\n"
     "                                      review_input=review_input)",
     "        review_input = review_input.model_copy(update={\n"
     "            \"constraints\": review_constraints(self.manifest, workspace.path)})\n"
     "        review = self.reviewer.review(sandbox=sandbox, workspace=workspace,\n"
     "                                      review_input=review_input)"),
    ("a record is not cut at the context's limit",
     _CONTEXT,
     # re-pinned by hand: the records are now held to the prompt budget before they are answered
     "    texts = [d.text for i, d in enumerate(documents) if i in kept]",
     "    texts = [(repo_path / d.path).read_text() for i, d in enumerate(documents)"
     " if i in kept]"),
    ("the reviewer's records are not the context's records",
     _CONTEXT,
     "    texts = [d.text for i, d in enumerate(documents) if i in kept]",
     "    texts = [d.text for i, d in enumerate(documents) if i in kept][:1]"),

    ("the records are not held to the budget", "beeverforge/orchestrator/context.py",
     "        if used + size <= budget:\n",
     "        if True:\n"),

    ("the oldest record is kept first, so a later one that amends it is the one left out",
     "beeverforge/orchestrator/context.py",
     "    for i in _fill_order(documents):\n        size = _size(documents[i].text)\n",
     "    for i in range(len(documents)):\n        size = _size(documents[i].text)\n"),

    ("a record left out is not named", "beeverforge/orchestrator/context.py",
     "    if left_out:\n        texts.append(",
     "    if False:\n        texts.append("),

    ("the operator's budget is not read: every record is kept",
     "beeverforge/orchestrator/context.py",
     "    if budget is _THE_OPERATORS:\n        budget = prompt_budget()\n",
     "    if budget is _THE_OPERATORS:\n        budget = None\n"),
]
