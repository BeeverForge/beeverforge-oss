"""The parked column has a new name and the old one still works; renaming it moves no card (#1491).

Run:  .venv/bin/python tools/mutate.py tools/mutations/1491_a_stage_has_two_names_and_a_rename_keeps_every_card.py

THE CLAIMS, each with a red twin below:

  1. **A board that still says Needs Action keeps working.** The old spelling is read as the same
     stage, and a deployment's own use of those words wins over it. Rows 1-2.
  2. **The rename moves no card and is safe to repeat.** The local board changes a name and not a
     key; a second run says it is already named; a name another column has is refused; Azure Boards
     changes the board column's name and nothing it maps. Rows 3-7.
  3. **The adapters find a board that has not been renamed yet.** Azure Boards asks for the new
     name and finds the old one. Row 8.
  4. **The operator's line works as written.** `-P name=…` reaches the act, whose runner takes the
     act's own name positionally; and the act says who ran it. Rows 10-11.
"""

TEST = "tests/test_the_needs_tech_intervention_column.py"

GITHUB = "beeverforge/adapters/tracker/github_project.py"
COLUMNS = "beeverforge/adapters/board/columns.py"
LOCAL = "beeverforge/adapters/board/local.py"
AZURE = "beeverforge/adapters/board/azure_devops.py"
ACTIONS = "beeverforge/actions/__init__.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # ── 1. the old name ─────────────────────────────────────────────────────────────────────────
    ("the old name is no longer read as the stage: a board that says Needs Action is unmapped",
     COLUMNS,
     "    if legacy and not hits:\n",
     "    if False:\n"),

    ("the old name beats a deployment's own use of those words",
     COLUMNS,
     "    if legacy and not hits:\n",
     "    if legacy:\n"),

    # ── 2. the rename ───────────────────────────────────────────────────────────────────────────
    ("HOSTILE: the local rename also sends every card to the backlog", LOCAL,
     '                conn.execute("UPDATE columns SET name = ? WHERE project = ? AND key = ?",\n'
     '                             (wanted, self.project, key))\n',
     '                conn.execute("UPDATE columns SET name = ? WHERE project = ? AND key = ?",\n'
     '                             (wanted, self.project, key))\n'
     '                conn.execute("UPDATE cards SET column_key = \'backlog\' WHERE project = ?",\n'
     '                             (self.project,))\n'),

    ("a column already called so is renamed again and says it changed", COLUMNS,
     "    if mine == wanted:\n        return None\n",
     "    if False:\n        return None\n"),

    ("a name another column already has is accepted", COLUMNS,
     "    if clash is not None:\n",
     "    if False:\n"),

    ("Azure Boards sends the column's state mapping away with the rename", AZURE,
     '        body = [{**c, "name": wanted} if',
     '        body = [{**c, "name": wanted, "stateMappings": {}} if'),

    ("Azure Boards renames every column, not the one asked", AZURE,
     '        body = [{**c, "name": wanted} if str(c.get("name") or "") == old else dict(c)\n',
     '        body = [{**c, "name": wanted} if True else dict(c)\n'),

    # ── 3. a board not yet renamed ──────────────────────────────────────────────────────────────
    ("Azure Boards asks for the new name only and finds no column on a board not yet renamed",
     AZURE,
     "            if match is None:\n                match = next((n for old in legacy_spellings(wanted) for n in known\n",
     "            if False:\n                match = next((n for old in legacy_spellings(wanted) for n in known\n"),

    ("GitHub Projects asks for the new name only and sends the park to the backlog", GITHUB,
     "            (self._option_ids[old] for old in legacy_spellings(name) if old in self._option_ids),\n",
     "            (None for old in legacy_spellings(name) if old in self._option_ids),\n"),

    # ── 4. the operator's line ──────────────────────────────────────────────────────────────────
    ("the runner takes the act's name by keyword, so `-P name=…` collides with it", ACTIONS,
     "async def perform(name: str, /, *, by: Actor, **params: object) -> Outcome:",
     "async def perform(name: str, *, by: Actor, **params: object) -> Outcome:"),

    ("the act does not say who renamed the column", CATALOG,
     "to {wanted!r} ({by}); \"\n",
     "to {wanted!r}; \"\n"),
]
