"""A card's Source section is read back whole, proven by breaking it.

THE CLAIMS, each held by `tests/test_the_builder_has_the_products_material.py`, one row or more
for every "Done when" line of the change:

  1. **The Source line is read back whole**: the requirement, the repository written plain or as
     a link, the path and the pin, and a line that pins nothing; a card with no Source line has
     no source.
  2. **The card's own Source line is the one read**: the last one, never a line quoted from
     another card above it.
  3. **The requirement is read from the tree it is given**: at the path the card names first,
     else at a file numbered as it is, and nothing when no such file is there; past
     `REQUIREMENT_INLINE_MAX` it is counted and not carried.
  4. **A name that leaves the tree is never read**: the path the card names, and a numbered file
     that links outside.
"""

TEST = "tests/test_the_builder_has_the_products_material.py"

MATERIAL = "beeverforge/runtime/product_material.py"

MUTATIONS = [
    # ── 1. the Source line, read back whole ──────────────────────────────────────────────────────
    ("a repository written plain is not read", MATERIAL,
     "|`(?P<plain>[^`\\n]+)`) — \"",
     "|(?P<plain>(?!))) — \""),

    ("a repository written as a link is not read", MATERIAL,
     "(?:\\[(?P<linked>[^\\]\\n]+)\\]\\([^\\s)]*\\)|",
     "(?:(?P<linked>(?!))|"),

    ("the pin is not read", MATERIAL,
     'commit=(found.group("commit") or "").lower())',
     'commit="")'),

    ("a Source line that pins nothing is not read", MATERIAL,
     "`)?\")\n",
     "`)\")\n"),

    ("a card with no Source line is given an empty one", MATERIAL,
     "    if found is None:\n        return None\n",
     '    if found is None:\n        return CardSource(requirement=None, docs_repo="", path="")\n'),

    # ── 2. the card's own line ───────────────────────────────────────────────────────────────────
    ("the first Source line is read, not the card's own", MATERIAL,
     'found = next(reversed(list(_SOURCE.finditer(raw or ""))), None)',
     'found = next(iter(list(_SOURCE.finditer(raw or ""))), None)'),

    # ── 3. the requirement, read from the tree ───────────────────────────────────────────────────
    ("the path the card names is never read, only the first numbered file", MATERIAL,
     "    target = _inside(root, rel) if rel else None\n",
     "    target = None\n"),

    # RE-PINNED: a requirement is looked for by its number only where requirements live
    ("any requirement is taken for the one the card executes", MATERIAL,
     'for p in (root / folder).rglob(f"{number:04d}-*.md")',
     'for p in (root / folder).rglob("*.md")'),

    ("a requirement the path misses is never looked for by its number", MATERIAL,
     "            target = numbered[0]\n",
     "            target = None\n"),

    # RE-PINNED: the requirement at the pin is bounded by the same line, so the anchor names the
    # tree's read, by the lines before it
    ("a requirement too long to inline is inlined anyway", MATERIAL,
     "    material.requirement_path = rel\n    material.requirement_found = True\n"
     "    material.requirement_chars = len(text)\n"
     '    material.requirement_text = text if len(text) <= REQUIREMENT_INLINE_MAX else ""\n',
     "    material.requirement_path = rel\n    material.requirement_found = True\n"
     "    material.requirement_chars = len(text)\n"
     "    material.requirement_text = text\n"),

    # ── 4. never outside the tree ────────────────────────────────────────────────────────────────
    ("the path the card names may leave the tree", MATERIAL,
     "    target = _inside(root, rel) if rel else None\n",
     "    target = (root / rel) if rel else None\n"),

    # RE-PINNED: the numbered files are looked for in the requirements' folders
    ("a numbered file that links outside the tree is read", MATERIAL,
     "                           if p.is_file() and _inside(root, p.relative_to(root).as_posix())})",
     "                           if p.is_file()})"),
]
