"""Cut each place the reviewer is handed the project's guidelines, one at a time (#1149).

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/1149_the_reviewer_is_handed_the_projects_guidelines.py
"""

TEST = "tests/test_the_reviewer_is_handed_the_projects_guidelines.py"

_MACHINE = "beeverforge/orchestrator/machine.py"
_CONTEXT = "beeverforge/orchestrator/context.py"
_FIT = "beeverforge/adapters/reviewer/fit.py"

MUTATIONS = [
    ("the guidelines are read from the job's own worktree, which the agent edited",
     _MACHINE,
     "        review = self.reviewer.review(sandbox=sandbox, workspace=workspace,\n"
     "                                      review_input=review_input)",
     "        from beeverforge.orchestrator.context import review_guidelines\n"
     "        review_input = review_input.model_copy(update={\n"
     "            \"guidelines\": review_guidelines(self.manifest, workspace.path)})\n"
     "        review = self.reviewer.review(sandbox=sandbox, workspace=workspace,\n"
     "                                      review_input=review_input)"),
    ("a guideline that could not be read is not named: `unread` is dropped from the fit",
     _CONTEXT,
     "    notes = [_unread_notice(unread)] if unread else []",
     "    notes = []"),
    ("a base clone that is not a directory is read as every guideline missing",
     _CONTEXT,
     "    if named and not repo_path.is_dir():\n"
     "        raise FileNotFoundError(f\"the base clone {repo_path} is not a directory\")\n",
     ""),
    ("the guidelines are fitted against their own bytes, not the reviewer's whole prompt",
     _FIT,
     "            measure=lambda texts: review_prompt_size("
     "ri.model_copy(update={\"guidelines\": texts})))",
     "            measure=lambda texts: sum(len(t.encode()) for t in texts))"),
    ("the records are fitted first and the guidelines into what remains",
     _MACHINE,
     # re-pinned: the records are fitted with the product's design records the job was lent, both
     # read as the job's base commit has them (#5)
     "            guidelines = guidelines_for(self.manifest, rules, bare)\n"
     "            constraints = records_for(self.manifest, rules,\n"
     "                                      bare.model_copy(update={\"guidelines\": guidelines}),\n"
     "                                      records=getattr(self, \"_lent_records\", None))\n",
     "            constraints = records_for(self.manifest, rules, bare,\n"
     "                                      records=getattr(self, \"_lent_records\", None))\n"
     "            guidelines = guidelines_for(self.manifest, rules,\n"
     "                                        bare.model_copy("
     "update={\"constraints\": constraints}))\n"),
    ("a guideline left out is not said in the log",
     _CONTEXT,
     "    _log.warning(\"%s names %r, which could not be shown to the reviewer",
     "    _log.debug(\"%s names %r, which could not be shown to the reviewer"),
    ("the first review of a job is handed no guidelines",
     _MACHINE,
     "validations=result.validations,\n"
     "                        **self._review_constraints(ticket, diff, result.validations),",
     "validations=result.validations,\n"
     "                        constraints=[],"),
    ("the re-review after a review repair is handed no guidelines",
     _MACHINE,
     # re-pinned: the review reads the change with the documents it delivers
     "                            validations=result.validations,\n"
     "                            **self._review_constraints(ticket, diff, result.validations),",
     "                            validations=result.validations,"),
    ("the review after a CI repair is handed no guidelines",
     _MACHINE,
     "validations=validations,\n"
     "                                             **self._review_constraints(\n"
     "                                                 ticket, diff, validations)),",
     "validations=validations),"),
    ("the re-review of a pull request is handed no guidelines",
     _MACHINE,
     # re-pinned for #818: the gates of the commit it reads, where they ran on it
     "**self._review_constraints(ticket, diff, gates)),",
     "constraints=[]),"),
    ("the reviewer's guidelines are not the context's guidelines",
     _CONTEXT,
     "    documents, unread = _guideline_documents(manifest, repo_path)\n",
     "    documents, unread = _guideline_documents(manifest, repo_path)\n"
     "    documents = documents[:1]\n"),

    # A GUIDELINE THAT LINKS TO ITSELF IS REFUSED ALIKE ON EVERY SUPPORTED PYTHON (review of PR
    # 1183): 3.12's `resolve()` raises on a loop, 3.13's returns the looping path, so the loop is
    # detected in `_resolved`. The tests run each case under this interpreter's `resolve` and
    # under 3.13's (`tests/resolve_on_every_python.py`).
    ("3.12's RuntimeError on a loop escapes the rule instead of refusing the guideline",
     _CONTEXT,
     "    except RuntimeError as exc:\n        raise OSError(errno.ELOOP",
     "    except ZeroDivisionError as exc:\n        raise OSError(errno.ELOOP"),
    ("a path through a looping link resolves as inside on 3.13",
     _CONTEXT,
     "        if exc.errno == errno.ELOOP:\n",
     "        if False:\n"),
    ("a guideline linked to itself resolves as inside on 3.13",
     _CONTEXT,
     "    if stat.S_ISLNK(st.st_mode):\n",
     "    if False:\n"),
    ("a missing guideline is said as a loop, not as missing",
     _CONTEXT,
     "        return resolved                     # missing, or not ours to stat",
     "        raise OSError(errno.ELOOP, 'loop')  # missing, or not ours to stat"),
    ("a project with no guidelines reads the budget, and an unreadable one hands it a note",
     _CONTEXT,
     "    if not documents and not unread:\n        # NOTHING TO FIT",
     "    if False:\n        # NOTHING TO FIT"),
]
