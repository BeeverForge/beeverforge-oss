"""A NEW project keeps its design records in its product's context repository, and `records where`
says where every project's live.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_new_project_keeps_its_design_records_in_the_context_repository.py

Rows 1-4 are the starter and `project init`: the context-aware block ignored, never asked for, the
registry's context repository not read, the seed without the folder that switches a record card
over. Rows 5-9 are `onboard`: no `records: context` proposed, one proposed for a project with no
context repository, the context half never told, always told, and the folder made over one that is
there. Rows 10-16 are `records where`: a clone that failed read as none, a manifest that failed
read as none, the index counted as a record, a context repository nobody could count in read as
zero, a command printed for a project with nothing to move, an unreadable project exiting 0.
"""

TEST = "tests/test_a_new_project_keeps_its_design_records_in_the_context_repository.py"
WHERE_TEST = "tests/test_beeverforge_records_where_says_where_every_projects_records_live.py"

STARTER = "beeverforge/onboarding/starter.py"
CATALOG = "beeverforge/actions/catalog.py"
SEED = "beeverforge/product/onboard.py"
ONBOARD = "beeverforge/onboarding/onboard.py"
WHERE = "beeverforge/onboarding/records_where.py"
CLI = "beeverforge/cli.py"

MUTATIONS = [
    ("the starter writes the code-repository records block whatever the project has", STARTER,
     "(_DOCS_IN_CONTEXT if records_in_context else _DOCS_IN_CODE)",
     "(_DOCS_IN_CODE)"),

    ("`project init` never says the project has a context repository", CATALOG,
     "                                     records_in_context=has_context).replace(",
     "                                     records_in_context=False).replace("),

    ("`project init` reads only its own local context, never the registry's", CATALOG,
     '        has_context = local or bool((getattr(getattr(project, "product", None), "docs_repo", "")\n'
     '                                     or "").strip())',
     "        has_context = local"),

    ("the context repository is seeded without the design-records folder", SEED,
     '        (Path(tmp) / RECORDS_DIR).mkdir(exist_ok=True)\n'
     '        (Path(tmp) / RECORDS_DIR / ".gitkeep").write_text("", encoding="utf-8")\n',
     ""),

    ("`onboard` proposes a manifest that does not say where the records are", ONBOARD,
     '                document["docs"] = {"records": "context"}\n',
     ""),

    ("`onboard` says every project has a context repository, however it was asked", ONBOARD,
     "            if context_expected:\n                document[",
     "            if True:\n                document["),

    ("the context half is never told the manifest put the records there", ONBOARD,
     "records_folder=records_in_context, abandoned=abandoned,\n",
     "records_folder=False, abandoned=abandoned,\n"),

    ("the context half always proposes the folder, even to a project whose records are in its code",
     ONBOARD,
     "records_folder=records_in_context, abandoned=abandoned,\n",
     "records_folder=True, abandoned=abandoned,\n"),

    ("the folder is made over one that is there", ONBOARD,
     "    target = docs_clone / folder\n    if target.exists():\n        return False\n    target.mkdir(parents=True)",
     "    target = docs_clone / folder\n    target.mkdir(parents=True, exist_ok=True)"),

    ("a code repository that does not clone is read as no records", WHERE,
     '                return Where(project=name, state=UNREAD, code_repo=code_repo, context_repo=docs,',
     '                return Where(project=name, state=NONE, code_repo=code_repo, context_repo=docs,'),

    ("a manifest that cannot be read is read as no records", WHERE,
     "        found.why = f\"its manifest could not be read ({_first_line(exc)})\"\n        return found",
     "        found.state = NONE\n        return found"),

    ("the folder's own index is counted as a record", WHERE,
     "    records = [p for p in files\n               if not _not_a_record(p.name, rec.number_of(p.name))]",
     "    records = list(files)"),

    ("a context repository nobody could clone is counted as holding no records", WHERE,
     '        if context is None:\n            found.why = why_no_context or "the context repository could not be cloned"\n            return found',
     "        if context is None:\n            found.count = 0\n            return found"),

    ("a project with no context repository is told to run a command that refuses", WHERE,
     "                if self.state == CODE and self.context_repo else \"\")",
     "                if self.state == CODE else \"\")"),

    ("a project nobody could read leaves the exit code clean", CLI,
     "    if any(w.state == records_where.UNREAD for w in found):\n        raise typer.Exit(1)",
     "    return"),

    ("records declared in the code win over `records: context`", WHERE,
     '    if manifest.docs.records == "context":',
     '    if manifest.docs.records == "context" and not manifest.docs.constraints:'),
]

# rows against the listing's tests
MUTATIONS = [m if m[1] != WHERE and m[1] != CLI else (*m, WHERE_TEST) for m in MUTATIONS]
