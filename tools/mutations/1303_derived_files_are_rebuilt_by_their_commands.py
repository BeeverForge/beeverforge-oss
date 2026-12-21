"""A conflict only in files a command writes is settled by the command, with no model call (#1303)
— proven by breaking it.

THE CLAIMS. Only a conflict wholly in declared files is the commands', each command runs once, and
no model is called. What a command does not settle (it fails, it writes a file nobody named, it
leaves a marker, a gate is red) is put back and goes to the builder, and the hold says it was tried.
The scans that read every change made after a verdict read this one.
"""

TEST = "tests/test_a_conflict_in_derived_files_is_settled_by_their_commands.py"

MACHINE = "beeverforge/orchestrator/machine.py"
DERIVED = "beeverforge/orchestrator/derived_files.py"
MANIFEST = "beeverforge/contracts/manifest.py"

MUTATIONS = [
    ("derived files get a builder pass like any other", MACHINE,
     "        if started.ok and (commands := derived_files.commands_for(\n"
     "                self.manifest.derived_files, started.files)):\n",
     "        if False and (commands := derived_files.commands_for(\n"
     "                self.manifest.derived_files, started.files)):\n"),

    ("a file nobody declared is left to the commands", DERIVED,
     "    if not files or any(_row_of(declared, f) is None for f in files):\n",
     "    if not files:\n"),

    ("a command named by two rows runs twice", DERIVED,
     "    return list(dict.fromkeys(cmd for pattern, cmd in declared.items() if pattern in used))\n",
     "    return [cmd for pattern, cmd in declared.items() if pattern in used]\n"),

    ("a command that failed is taken for one that ran", DERIVED,
     "        if rc != 0:\n            ended =", "        if False:\n            ended ="),

    ("a command that wrote nothing is taken for one that rebuilt", DERIVED,
     "        return said or \"the commands wrote nothing\"\n", "        return said\n"),

    ("what else the commands changed is committed", DERIVED,
     "    if not said and others:\n", "    if False:\n"),

    ("a new file the commands wrote stays for the next commit", DERIVED,
     "        if wrote:  # the caller's reset", "        if False:  # the caller's reset"),

    ("a marker the command wrote is committed", DERIVED,
     "    return \"; \".join(merge_conflict.what_is_left(sandbox, ws, started.files))\n",
     "    return \"\"\n"),

    ("a red gate on the rebuilt merge is not asked about", DERIVED,
     "    if not _all_passed(validations):\n", "    if False:\n"),

    ("the green gates of the rebuilt merge are not kept on the result, so the merge is held as "
     "unvalidated", DERIVED,
     "    result.validations = validations\n", ""),

    ("the rebuild is read by nobody, guards included", MACHINE,
     "            if (written or self._derived_rebuilt) and (held :=",
     "            if written and (held :="),

    ("the rebuild is reviewed by a model", MACHINE,
     "f\"after {written[-1].kind}\", pr) if written else None\n",
     "\"after a rebuild\", pr)\n"),

    ("the builder is sent into the tree the commands left", MACHINE,
     "            if not merge_conflict.put_back(self.sandbox, ws, tip):\n"
     "                return hold(\"the branch could not be put back between the two.\")\n"
     "            started = merge_conflict.start(self.sandbox, ws, base=base,\n"
     "                                           remote_url=self.forge.push_remote(),\n"
     "                                           as_the_bot=_as_the_bot(self.bot))\n",
     ""),

    ("the hold does not say the commands were tried", MACHINE,
     "            tried = (f\"What was tried: the derived files rebuilt by {ran} ({why}), then the latest \"\n"
     "                     f\"`{base}` merged into the branch for a builder pass — \")\n",
     ""),

    ("a row may name every file", MANIFEST,
     "            if not pattern.strip(\" */?.\"):\n", "            if False:\n"),
]
