"""#1126 (part of #1122): the park's guards — the match is per test and by the path, the panel flags
the state, the card says to push before Resume, and the patch fits the tracker's comment."""

TEST = "tests/test_a_card_whose_fix_needs_a_workflow_is_handed_over.py"
MACHINE = "beeverforge/orchestrator/machine.py"
READS = "beeverforge/orchestrator/dropped_reads.py"

MUTATIONS = [
    ("one failing test that reads the workflow is enough to park", MACHINE,
     "        return all(reads_a_dropped_path(sources[f], name, dropped) for f, name in",
     "        return any(reads_a_dropped_path(sources[f], name, dropped) for f, name in"),

    ("the whole file is the unit again: any test of it counts", MACHINE,
     "reads_a_dropped_path(sources[f], name, dropped) for f, name",
     "reads_a_dropped_path(sources[f], \"\", dropped) or 'test' in sources[f] for f, name"),

    ("a file name alone is a read of the dropped path", READS,
     '    if clean == dropped or clean.endswith("/" + dropped):',
     '    if clean == dropped or clean.endswith(dropped.rsplit("/", 1)[-1]):'),

    ("a path built from segments is no longer followed", READS,
     "        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):",
     "        if False:"),

    ("a name the test uses is no longer followed to its module-level definition", READS,
     "            if isinstance(node, ast.Name) and node.id in module.defs:\n"
     "                queue.append(module.defs[node.id])\n",
     ""),

    ("the panel stops flagging the park", "beeverforge/runtime/temporal/vocabulary.py",
     '    "needs_workflow_change",  # a person', '    # "needs_workflow_change",  # a person'),

    ("the card no longer says to push before Resume", MACHINE,
     "and only then \"\n                \"press Resume:", "and then \"\n                \"Resume:"),

    ("the patch ignores what the tracker accepts", MACHINE,
     "    limit = min(limit, _MAX_PATCH_CHARS)\n", "    limit = _MAX_PATCH_CHARS\n"),
]
