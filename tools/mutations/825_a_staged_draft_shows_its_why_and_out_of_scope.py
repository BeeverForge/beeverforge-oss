"""A staged draft shows its why and its out-of-scope, and each criterion reads as one entry (#825).

Run:  .venv/bin/python tools/mutate.py tools/mutations/825_a_staged_draft_shows_its_why_and_out_of_scope.py

Row 1 drops the `why` line and row 2 the out-of-scope block, the defect as it shipped: a person
approved what they never read, and the token did not cover it. Row 3 writes each listed item raw
again, so a criterion holding a newline spreads over two lines. Row 4 prints a row's text without
indenting its later lines, so `product pending` puts its criteria at column 0.
"""

TEST = "tests/test_a_staged_draft_shows_its_why_and_out_of_scope.py"

STAGING = "beeverforge/product/staging.py"
CLI = "beeverforge/cli.py"

MUTATIONS = [
    ("TODAY'S DEFECT: the summary does not show why the requirement exists", STAGING,
     "        parts.append(f\"{said['why']}: {why}\")\n",
     "        pass\n"),

    ("TODAY'S DEFECT: the summary does not show what the requirement leaves out", STAGING,
     "    if left_out:\n",
     "    if False:\n"),

    ("each listed item is written raw, line breaks and all", STAGING,
     '    return re.sub(r"\\s*[\\r\\n]+\\s*", " ", str(item))\n',
     "    return str(item)\n"),

    ("product pending prints a row's later lines at column 0", CLI,
     'text = str(row.get("text", "")).replace("\\n", "\\n             ")',
     'text = str(row.get("text", ""))'),
]
