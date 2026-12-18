"""The commit leaves the outbox out whether or not the repository ignores it.

THE CHECK: `_leaving_the_outbox_out` stages with the caller's add and then takes the outbox out of
the index with `git reset`, instead of an exclude pathspec that git refuses for an ignored path;
and a refusal of the commit says the END of what git said.
"""

TEST = "tests/test_a_commit_leaves_the_outbox_out_whether_or_not_git_ignores_it.py"
MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    ("the outbox is excluded from the add again, which git refuses when it is ignored", MACHINE,
     "    return f\"{add} && git reset -q -- {shlex.quote(OUTBOX)}\"\n",
     "    outbox = shlex.quote(f\":(exclude){OUTBOX}\")\n"
     "    return f\"{add} {outbox}\" if \" -- . \" in add else f\"git add -A -- . {outbox}\"\n"),
    ("the outbox is not taken out of the index at all", MACHINE,
     "    return f\"{add} && git reset -q -- {shlex.quote(OUTBOX)}\"\n",
     "    return add\n"),
    ("the reset names the wrong path", MACHINE,
     "    return f\"{add} && git reset -q -- {shlex.quote(OUTBOX)}\"\n",
     "    return f\"{add} && git reset -q -- {shlex.quote(OUTBOX + '-other')}\"\n"),
    ("a refusal says the front of what git said", MACHINE,
     "        words = ((\"…\" + said[-1500:]) if len(said) > 1500 else said) or \"no output\"\n",
     "        words = said[:300] or \"no output\"\n"),
]
