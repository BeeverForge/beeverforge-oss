"""#792, proven by breaking it — a dependency written bare in a card's front matter is one dependency.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/792_a_dependency_written_bare_is_one_dependency.py

THE CLAIMS, each held by a row:
  1. **A bare string is one ref**: `depends_on: '#7'` reads as `['#7']`, not as its characters.
  2. **Any other shape reads as no dependency**: `depends_on: 7` does not reach `list(...)`, so
     the parser does not raise and the card stays readable.
  3. **The other shape is warned about**, not dropped in silence.
  4. **The warning names the card**, so a person knows which card to fix.
  5. **The warning names the value**, so a person knows what to rewrite.
  6. **A falsy value of another shape is warned about too**: `depends_on: 0`, `false` or `{}`
     is not read as an empty list in silence.
"""

TEST = "tests/test_a_dependency_written_bare_is_one_dependency.py"

PARSE = "beeverforge/adapters/tracker/parse.py"

MUTATIONS = [
    ("M1 a bare string is not read as one ref", PARSE,
     "    if isinstance(deps, str):\n        # `depends_on: none` is a person's \"it waits for nothing\" "
     "(#1025), never a card named none\n"
     "        return [deps] if deps and deps.strip().lower() != _NOTHING else []\n",
     "",
     f"{TEST}::test_a_bare_string_is_read_as_one_dependency"),
    ("M2 any other shape reaches list(...)", PARSE,
     "    if isinstance(deps, list):\n        # `none` IS NEVER A CARD CALLED NONE, in a list as in the bare word\n        return [d for d in deps if str(d).strip().lower() != _NOTHING]\n",
     "    return list(deps)\n",
     f"{TEST}::test_a_bare_number_reads_as_no_dependency_and_warns"),
    ("M3 the other shape is dropped with no warning", PARSE,
     "    log.warning(\"the card %s writes depends_on as %s",
     "    log.debug(\"the card %s writes depends_on as %s",
     f"{TEST}::test_a_bare_number_reads_as_no_dependency_and_warns"),
    ("M4 the warning does not name the card", PARSE,
     "\"(depends_on: [\\\"#7\\\", \\\"#8\\\"])\", card_id, repr(deps)[:120])",
     "\"(depends_on: [\\\"#7\\\", \\\"#8\\\"])\", \"a card\", repr(deps)[:120])",
     f"{TEST}::test_a_bare_number_reads_as_no_dependency_and_warns"),
    ("M5 the warning does not name the value", PARSE,
     "\"(depends_on: [\\\"#7\\\", \\\"#8\\\"])\", card_id, repr(deps)[:120])",
     "\"(depends_on: [\\\"#7\\\", \\\"#8\\\"])\", card_id, \"a value\")",
     f"{TEST}::test_a_bare_number_reads_as_no_dependency_and_warns"),
    ("M6 a falsy value of another shape is read as nothing in silence", PARSE,
     "    if deps is None:\n        return []\n",
     "    if not deps:\n        return []\n",
     f"{TEST}::test_a_falsy_value_of_another_shape_warns_too"),
]
