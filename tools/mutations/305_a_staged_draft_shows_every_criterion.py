"""A staged requirement draft shows every criterion, and its approval token covers them all (#305).

Run:  .venv/bin/python tools/mutate.py tools/mutations/305_a_staged_draft_shows_every_criterion.py

Row 1 is the defect as it shipped: the criteria cut to the first eight. Row 2 drops the numbering
and joins them back on one line. Row 3 cuts the draft's body back to 800 characters.
"""

TEST = "tests/test_a_staged_draft_shows_every_criterion.py"

STAGING = "beeverforge/product/staging.py"

MUTATIONS = [
    ("TODAY'S DEFECT: the criteria are cut to the first eight", STAGING,
     "for n, c in enumerate(criteria, start=1))",
     "for n, c in enumerate(criteria[:8], start=1))"),

    ("the criteria lose their numbers and go back to one line joined by '; '", STAGING,
     '        parts.append(f"{said[\'criteria\']}:")\n'
     '        parts.extend(f"{n}. {c}" for n, c in enumerate(criteria, start=1))\n',
     '        parts.append(f"{said[\'criteria\']}: " + "; ".join(str(c) for c in criteria))\n'),

    ("the draft's body is cut to 800 characters again", STAGING,
     'parts.append(f"{said[\'content\']}: {body}")',
     'parts.append(f"{said[\'content\']}: {str(body)[:800]}")'),
]
