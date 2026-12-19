"""#451, proven by breaking it — each of the three things a person gives a run reaches every pass of
it, and a repair marks a comment by its author's standing as the first pass does.

The comment's own row, for the first pass, is in `what_lifted_the_hold_reaches_the_builder.py`.
"""

TEST = "tests/test_a_repair_pass_reads_what_a_person_gave_the_run.py"

MACHINE = "beeverforge/orchestrator/machine.py"

SAID = ("        ctx.said_since = _said_since(getattr(self, \"_said_since\", []))  "
        "# since its last run (K7)\n")

MUTATIONS = [
    ("THE DEFECT ITSELF: no pass is given the comments", MACHINE, SAID, ""),

    ("the option a person chose is dropped", MACHINE,
     "        ctx.decision = getattr(self, \"_decision\", \"\")  # a resolved human choice\n", ""),

    ("what is still wrong with the last change is dropped", MACHINE,
     "        ctx.another_pass = getattr(self, \"_another_pass\", \"\")  "
     "# what is still wrong (#448)\n", ""),

    ("a runner that was given nothing raises", MACHINE, SAID,
     "        ctx.said_since = _said_since(self._said_since)\n"),

    ("the comment's credential is not withheld", "beeverforge/product/board.py",
     "        kept.append({\"author\": author, \"body\": scrub_credentials(body),\n",
     "        kept.append({\"author\": author, \"body\": body,\n"),
]
