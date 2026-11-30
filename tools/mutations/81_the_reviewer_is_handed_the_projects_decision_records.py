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
     "    return [d.text for d in _constraint_documents(manifest, repo_path)]",
     "    return [p.read_text() for p in _md_files(repo_path, manifest.docs.constraints)]"),
    ("the reviewer's records are not the context's records",
     _CONTEXT,
     "    return [d.text for d in _constraint_documents(manifest, repo_path)]",
     "    return [d.text for d in _constraint_documents(manifest, repo_path)][:1]"),
]
