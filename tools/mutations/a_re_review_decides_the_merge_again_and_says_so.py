"""A re-review at the merge gate is said on the card and decides the merge again — proven by
breaking it.

THE CLAIMS:

  1. **What the change is** (`tests/test_a_re_review_decides_the_merge_again_and_says_so.py`): the
     re-review hands back `document`, `prose_only` and `reading_criteria`.
  2. **The same decision, asked again**: handed what the first decision read, it asks
     `should_auto_merge` with the project's manifest and profile on the new verdict — a failed
     gate, a rejected review, an unread diff, a hold the first decision read and a project that
     merges by hand still hold.
  3. **Handed through**: the activity hands the inputs to a local runner and a remote box, and the
     box to its runner.
  4. **Said on the card**: the verdict and whether it merges, or why nothing was read again; a card
     that cannot be told is said in the log.
  5. **The workflow** (`tests/test_a_re_review_at_the_gate_ends_in_a_written_outcome.py`): every
     re-review is said, a refusal included; a verdict the policy merges is merged; the reason
     stays in the gate's note until the next answer; the arm is behind a marker of each pass.
"""

TEST = "tests/test_a_re_review_decides_the_merge_again_and_says_so.py"
WORKFLOW_TEST = "tests/test_a_re_review_at_the_gate_ends_in_a_written_outcome.py"

MACHINE = "beeverforge/orchestrator/machine.py"
RUN = "beeverforge/contracts/run.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
BOX = "beeverforge/runtime/boxed_job.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    # 1. what the change is
    # re-pinned 2026-12-12: the re-review hands back everything it read of the head
    ("the re-review hands back nothing of what the change is", MACHINE,
     "                code_changed=False, auto_merge=merges, **head,\n",
     '                code_changed=False, auto_merge=merges, **{**head, "document": "",\n'
     '                                                         "prose_only": None,\n'
     '                                                         "reading_criteria": []},\n'),

    # 2. the same decision
    ("nothing is decided again", MACHINE,
     "            merges = self._merges_again(decided_from, review=review, head=head)\n",
     "            merges = False\n"),

    ("a failed gate the first decision read does not hold", MACHINE,
     '            first = RunResult.model_validate({**decided_from, "state": JobState.PR_OPEN})\n',
     '            first = RunResult.model_validate({**decided_from, "state": JobState.PR_OPEN,\n'
     '                                              "validations": [{"name": "test", "command": '
     '"true", "exit_code": 0, "passed": True}]})\n'),

    # re-pinned 2026-12-12: the decision reads the current head (`_what_the_head_is`)
    ("a rejected review does not hold", MACHINE,
     '        again = first.model_copy(update={**head, "review": review})\n',
     '        again = first.model_copy(update={**head, "review": review.model_copy(\n'
     '            update={"decision": "approved"})})\n'),

    ("an unread diff does not hold", MACHINE,
     '                "diff_unreadable": changed is None,\n',
     '                "diff_unreadable": False,\n'),

    ("a hold the first decision read is dropped", MACHINE,
     '        again = first.model_copy(update={**head, "review": review})\n',
     "        again = RunResult(ticket_id=first.ticket_id, state=first.state,\n"
     '                          validations=first.validations).model_copy(update={**head,\n'
     '                                                                     "review": review})\n'),

    ("the project's merge policy is not asked", MACHINE,
     "        return should_auto_merge(self.manifest, again, profile=profile)\n",
     '        return should_auto_merge(self.manifest.model_copy(update={"merge_policy": "auto"}),\n'
     "                                 again, profile=profile)\n"),

    ("the first decision's gates are not handed on", RUN,
     '            "validations": {"__all__": {"name", "command", "exit_code", "passed", '
     '"advisory",\n'
     '                                        "unrunnable"}}})\n',
     "            })\n"),

    # 3. handed through
    ("a local runner is not handed the inputs", ACTIVITIES,
     "        )).review_pr(inp.issue, pr_url=inp.pr_url, decided_from=inp.decided_from)",
     "        )).review_pr(inp.issue, pr_url=inp.pr_url)"),

    ("a remote box is not handed the inputs", ACTIVITIES,
     "                   **_the_change_env(inp.change), **_the_decided_env(inp.decided_from)},",
     "                   **_the_change_env(inp.change)},"),

    ("the box does not hand on what it was handed", BOX,
     '                decided_from=_decided_from(os.environ.get("BEEVERFORGE_DECIDED_FROM")))\n',
     "                decided_from=None)\n"),

    # 4. said on the card
    ("the card is not told whether it merges", ACTIVITIES,
     '            text += "\\n\\n" + say(NARRATION, "job.re-reviewed.merges" if inp.merges\n'
     '                                 else "job.re-reviewed.holds", language)\n',
     '            text += "\\n\\n" + say(NARRATION, "job.re-reviewed.holds", language)\n'),

    ("the card is not told why nothing was read", ACTIVITIES,
     '                       why=" ".join(str(inp.reason or "").split())[:600])\n',
     '                       why="")\n'),

    ("a card that cannot be told is not said", ACTIVITIES,
     "            activity.logger.warning(\"BEEVERFORGE_TICKET_COMMENT_LOST %s#%s — the "
     "re-review's \"\n",
     "            activity.logger.debug(\"BEEVERFORGE_TICKET_COMMENT_LOST %s#%s — the "
     "re-review's \"\n"),

    # 5. the workflow
    # re-pinned 2026-12-12: the reading's outcome is `_the_reading_is_in`, the head reads' too
    ("the verdict is not said on the card", WORKFLOW,
     "        await self._say_the_re_review(params, pr_url, review=read.review, merges=merges)\n",
     "", WORKFLOW_TEST),

    ("a verdict the policy merges is not merged", WORKFLOW,
     "        if not merges:\n            return None\n",
     "        if True:\n            return None\n", WORKFLOW_TEST),

    ("why nothing was read is not said on the card", WORKFLOW,
     "                await self._say_the_re_review(params, pr_url, reason=why)\n",
     "", WORKFLOW_TEST),

    ("a refusal is not said on the card", WORKFLOW,
     "                    await self._say_the_re_review(params, pr_url, reason=refusal)\n",
     "", WORKFLOW_TEST),

    ("the reason is lost on the watch's next round", WORKFLOW,
     "                        said.append(self._re_review_said)\n",
     "                        pass\n", WORKFLOW_TEST),

    ("the next answer does not clear the reason", WORKFLOW,
     "            # THE NEXT ANSWER SAYS WHAT HAPPENS NOW (K8): the last re-review's reason has "
     "been read\n            self._re_review_said = \"\"\n",
     "", WORKFLOW_TEST),

    ("the re-review is not handed what the first decision read", WORKFLOW,
     "                                decided_from=result.decision_inputs() if decides else None),",
     "                                decided_from=None),", WORKFLOW_TEST),

    ("the arm is not behind a marker", WORKFLOW,
     '            decides = workflow.patched(f"{RE_REVIEW_DECIDES}-{self._review_passes + 1}")\n',
     "            decides = True\n", WORKFLOW_TEST),

    ("the marker is not the pass's", WORKFLOW,
     '            decides = workflow.patched(f"{RE_REVIEW_DECIDES}-{self._review_passes + 1}")\n',
     "            decides = workflow.patched(RE_REVIEW_DECIDES)\n", WORKFLOW_TEST),
]
