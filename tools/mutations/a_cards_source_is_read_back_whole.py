"""A card's Source section is read back whole, proven by breaking it.

THE CLAIMS, each held by `tests/test_the_builder_has_the_products_material.py`:

  1. **The card's own Source line is the one read**: the last one, never a line quoted from
     another card above it.
  2. **The requirement is read from the tree it is given**: at the path the card names, else at
     the one file numbered as it is; past `REQUIREMENT_INLINE_MAX` it is counted and not carried.
  3. **A name that leaves the tree is never read**: the path the card names, and a numbered file
     that links outside.
"""

TEST = "tests/test_the_builder_has_the_products_material.py"

MATERIAL = "beeverforge/runtime/product_material.py"

MUTATIONS = [
    ("the first Source line is read, not the card's own", MATERIAL,
     'found = next(reversed(list(_SOURCE.finditer(raw or ""))), None)',
     'found = next(iter(list(_SOURCE.finditer(raw or ""))), None)'),

    ("a requirement the path misses is never looked for by its number", MATERIAL,
     "            target = numbered[0]\n",
     "            target = None\n"),

    ("a requirement too long to inline is inlined anyway", MATERIAL,
     '    material.requirement_text = text if len(text) <= REQUIREMENT_INLINE_MAX else ""\n',
     "    material.requirement_text = text\n"),

    ("the path the card names may leave the tree", MATERIAL,
     "    target = _inside(root, rel) if rel else None\n",
     "    target = (root / rel) if rel else None\n"),

    ("a numbered file that links outside the tree is read", MATERIAL,
     "                          if p.is_file() and _inside(root, p.relative_to(root).as_posix()))",
     "                          if p.is_file())"),
]
