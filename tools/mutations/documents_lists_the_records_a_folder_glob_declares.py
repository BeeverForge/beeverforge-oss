"""Documents lists the design records an unmoved project's manifest declares with a folder glob —
proven by breaking it.

THE CLAIMS, each held by `tests/test_documents_lists_the_records_a_folder_glob_declares.py`:

  1. **One resolver of `docs.constraints`** (`records.declared`): a glob ending in `**`, or a
     folder, names the files under it — for the builder, Documents and the conformance check alike.
  2. **The live shape is listed**: a manifest saying `docs/adr/**` lists its records as design
     records, found by number, opened by id, linked from the role's answer.
  3. **Nothing found is said**: a glob that names no record is a gap in words, in the project's
     language, and a classed log line — never an empty list.
"""

TEST = "tests/test_documents_lists_the_records_a_folder_glob_declares.py"

RECORDS = "beeverforge/product/records.py"
DESIGN = "beeverforge/product/design_records.py"
CONTEXT = "beeverforge/orchestrator/context.py"
CONFORMANCE = "beeverforge/policy/conformance.py"
VIEW = "beeverforge/product/documents_view.py"

MUTATIONS = [
    # ── 1. one resolver ────────────────────────────────────────────────────────────────────────
    ("a glob ending in ** is globbed as written — folders only on 3.12", RECORDS,
     "    if pattern.endswith(\"/**\") or pattern == \"**\":\n        pattern += \"/*\"\n",
     "    if False:\n        pattern += \"/*\"\n"),

    ("a glob that is a folder names nothing under it", RECORDS,
     "    elif not _GLOB_SIGNS & set(pattern) and (Path(root) / pattern).is_dir():\n",
     "    elif False:\n"),

    ("Documents globs the manifest's pattern on its own", DESIGN,
     "    named = [p for p in records.declared(source.root, source.glob)\n",
     "    named = [p for p in sorted(x for x in source.root.glob(source.glob) if x.is_file())\n"),

    ("the builder's reader globs the manifest's pattern on its own", CONTEXT,
     "    return [p for p in declared(repo, glob) if p.suffix == \".md\"]\n",
     "    return [p for p in sorted(repo.glob(glob)) if p.is_file() and p.suffix == \".md\"]\n"),

    ("the conformance check takes a bare folder for a record", CONFORMANCE,
     "        found = declared(repo_root, glob) if role == \"constraints\" else (\n",
     "        found = any(repo_root.glob(glob)) if role == \"constraints\" and glob else (\n"),

    # ── 3. nothing found is said ───────────────────────────────────────────────────────────────
    ("a glob that names no record answers an empty list", DESIGN,
     "    if not files:\n        gaps.append(",
     "    if False:\n        gaps.append("),

    ("declared and none found leaves no log line", DESIGN,
     "        if source is not None and not rows:\n",
     "        if False:\n"),

    ("the gap is said in English to every project", DESIGN,
     "    language = getattr(project, \"language\", None)\n    key = _key(project)\n",
     "    language = None\n    key = _key(project)\n"),

    ("the listing's gaps never reach the Documents row", VIEW,
     "    listed, said = records if records is not None else ([], [])\n    gaps += said\n",
     "    listed, said = records if records is not None else ([], [])\n"),

    # ── links, and what the folder holds ───────────────────────────────────────────────────────
    ("a record that is a link is read", DESIGN,
     "    files = [p for p in named if not p.is_symlink()]\n",
     "    files = named\n"),

    ("a record that is a link is dropped in silence", DESIGN,
     "    gaps += [_said(\"link\", language, path=p.relative_to(source.root).as_posix())\n"
     "             for p in named if p.is_symlink()][:records.RECORDS_MAX]\n",
     ""),

    ("the gap does not say what the folder holds that the glob misses", DESIGN,
     "                    + _beside(source, language))\n",
     ")\n"),
]
