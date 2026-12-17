"""No reader is handed a description that does not match the code it reads — proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1460_no_reader_is_given_a_stale_description.py
"""

TEST = "tests/test_no_reader_is_given_a_stale_description.py"
VIEW = "beeverforge/knowledge/reader_view.py"
SIGHT = "beeverforge/product/sight.py"

MUTATIONS = [
    # ── the shared function ───────────────────────────────────────────────────────────────────
    ("a stale or missing description stays in the reader's copy", VIEW,
     "        removed = [f for f in out if _remove(root, f)]\n",
     "        removed = []\n"),
    ("the index still links a description that was left out", VIEW,
     "        if targets & gone:\n            continue\n",
     "        if False:\n            continue\n"),
    ("a description with no fingerprint is given as if it were checked", VIEW,
     "        if targets & unverified:\n",
     "        if False:\n"),
    ("a source the reader has no code for is given unchecked", VIEW,
     "            out = [f for f, c in concepts.items() if c.sources]\n",
     "            out = []\n"),
    ("a flow left out is still a row of flows.yaml", VIEW,
     "        _drop_flows(root, set(removed))\n", ""),
    ("the line does not say which folders' code to read", VIEW,
     "        areas = \", \".join(self.areas) or \"the code they cite\"\n",
     "        areas = \"the code they cite\"\n"),
    # ── the readers ───────────────────────────────────────────────────────────────────────────
    ("the product owner's own view is never pruned", SIGHT,
     "    if own and mounts is not None:\n", "    if False:\n"),
    ("the stale descriptions are still named one by one beside the line", SIGHT,
     "    for s in ([] if sight.pruned else sight.stale):\n",
     "    for s in sight.stale:\n"),
    ("the line is cut by the blind spots' bound", "beeverforge/product/role.py",
     "        lines += [f\"- {line}\" for line in withheld]\n", ""),
    ("the Tech Lead is handed the stale descriptions and no line",
     "beeverforge/techlead/conversation.py",
     "    gap = reader_view(got.path, report, source=repo).line()\n",
     "    gap = \"\"\n"),
    ("the builder is lent every description, matching or not",
     "beeverforge/runtime/product_material.py",
     "        material.knowledge = _only_what_matches(dest, code=code, source=run_source)\n", ""),
    # ── no way around it ──────────────────────────────────────────────────────────────────────
    ("a turn whose own view could not be made reads the shared directory, stale files and all",
     "beeverforge/product/module.py",
     "            return self._an_empty_view(turns, \"the view could not be made\", len(withheld))",
     "            return shared if shared is not None else str(docs)"),
    ("a folder of `.okf/repos/` no declared source owns stays whole in the view", SIGHT,
     "    for folder in _unclaimed(docs_root, sight.bundles):\n",
     "    for folder in ():\n"),
    ("a copy that is a link is pruned through, changing what it points at", VIEW,
     "    if root.is_symlink() or (root / _CONCEPTS).is_symlink():\n",
     "    if False:\n"),
]
