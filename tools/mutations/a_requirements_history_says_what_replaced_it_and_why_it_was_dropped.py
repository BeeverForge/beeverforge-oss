"""A requirement's History says what replaced it and why it was dropped, proven by breaking it.

THREE CLAIMS:

  1. **The corpus reads the drop's own line.** `- **Dropped by:** who on day — reason` is what
     `_set_status_dropped` writes; the reader ignored it, so the reason lived only in the file.
  2. **The row carries it.** `superseded_by` and `dropped_reason`, so a surface draws the History
     without opening a file.
  3. **A strange line costs nothing.** No line, or an odd one, reads as empty fields.

The guard under test is `tests/test_a_requirements_history_says_what_replaced_it_and_why_it_was_dropped.py`.
"""

TEST = "tests/test_a_requirements_history_says_what_replaced_it_and_why_it_was_dropped.py"

CORPUS = "beeverforge/product/corpus.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("the reason is never read, so a dropped requirement's History cannot say why", CORPUS,
     '''    return d.group("by").strip(), d.group("day"), (d.group("reason") or "").strip()\n''',
     '''    return d.group("by").strip(), d.group("day"), ""\n'''),

    ("the line is searched under the wrong field name, so nothing is ever found", CORPUS,
     '_DROPPED_BY_RE = _field_re("Dropped by")\n',
     '_DROPPED_BY_RE = _field_re("Dropped")\n'),

    ("who and when are lost: the line is read as if it had no `on <day>`", CORPUS,
     '    return d.group("by").strip(), d.group("day"), (d.group("reason")',
     '    return "", "", (d.group("reason")'),

    ("a line that is not the writer's shape raises instead of reading as empty", CORPUS,
     '    if not d:\n        return "", "", ""\n',
     '    if not d:\n        raise ValueError(head)\n'),

    ("the read drops the parsed fields on the floor, so a requirement never carries them", CORPUS,
     "        dropped_by=dropped_by, dropped_on=dropped_on, dropped_reason=dropped_reason,\n",
     ""),

    ("the row leaves out what replaced the requirement", CATALOG,
     '"superseded_by": r.superseded_by, "dropped_reason": r.dropped_reason,',
     '"dropped_reason": r.dropped_reason,'),

    ("the row leaves out why it was dropped", CATALOG,
     '"superseded_by": r.superseded_by, "dropped_reason": r.dropped_reason,',
     '"superseded_by": r.superseded_by,'),

    ("the row sends the replaced requirement's number as an empty string, not null", CATALOG,
     '"superseded_by": r.superseded_by,',
     '"superseded_by": r.superseded_by or "",'),
]
