"""#792, proven by breaking it — a dependency written bare in a card's front matter is one dependency.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/792_a_dependency_written_bare_is_one_dependency.py

THE CLAIMS, each held by a row:
  1. **A bare string is one ref**: `depends_on: '#7'` reads as `['#7']`, not as its characters.
  2. **Any other shape reads as no dependency**: `depends_on: 7` does not reach `list(...)`, so
     the parser does not raise and the card stays readable.
  3. **The other shape is warned about**, not dropped in silence.
  4. **The warning names the card**, so a person knows which card to fix.
"""

TEST = "tests/test_a_dependency_written_bare_is_one_dependency.py"

PARSE = "beeverforge/adapters/tracker/parse.py"

MUTATIONS = [
    ("M1 a bare string is not read as one ref", PARSE,
     "    if isinstance(deps, str):\n        return [deps]\n",
     "",
     f"{TEST}::test_a_bare_string_is_read_as_one_dependency"),
    ("M2 any other shape reaches list(...)", PARSE,
     "    if isinstance(deps, list):\n        return list(deps)\n",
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
]
