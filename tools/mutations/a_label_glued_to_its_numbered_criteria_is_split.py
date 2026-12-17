"""A group label glued to its numbered criteria in ONE list item is those criteria, never lost.

THE RULE (`contracts/criteria.py::numbered_under_a_label`, read through `without_headings`): an
item that opens with a label — Markdown heading, bold title, or words ending in a colon — and then
numbers its criteria is the numbered criteria, one item each, in order, without the label or the
markers. A heading alone is dropped, a criterion that only contains a colon or a number is
untouched, and a requirement draft keeps every criterion.
"""

TEST = "tests/test_a_heading_is_never_counted_as_a_criterion.py"
CRITERIA = "beeverforge/contracts/criteria.py"
ROLE = "beeverforge/product/role.py"

MUTATIONS = [
    ("the glued item is dropped whole as a heading, with its criteria", CRITERIA,
     "        if split:\n            kept.extend(split)\n        elif not",
     "        if False:\n            kept.extend(split)\n        elif not"),
    ("any text before a number is a label", CRITERIA,
     "    if not is_a_heading(label, colon=colon) or re.fullmatch",
     "    if re.fullmatch"),
    ("a numbered heading is split into a criterion", CRITERIA,
     "    if not is_a_heading(label, colon=colon) or re.fullmatch(r\"#{1,6}\", label):\n",
     "    if not is_a_heading(label, colon=colon):\n"),
    ("a number that does not count on cuts the sentence", CRITERIA,
     "        if int(m.group(1)) == expected:\n",
     "        if True:\n"),
    ("words ending in a colon are a label even inside one line", CRITERIA,
     "    if not _HEADING.match(label) and \"\\n\" not in said[:found.start()]:\n",
     "    if False:\n"),
    ("a colon label is split where the colon is not a heading", CRITERIA,
     "    if not is_a_heading(label, colon=colon) or",
     "    if not is_a_heading(label) or"),
    ("the last criterion of a group is lost", CRITERIA,
     "    ends = [m.start() for m in marks[1:]] + [len(said)]\n",
     "    ends = [m.start() for m in marks[1:]] + [len(said)]\n    marks = marks[:-1]\n"),
    ("the requirement draft drops a glued item by the heading rule alone", ROLE,
     "        return without_headings(v)\n",
     "        from beeverforge.contracts.criteria import is_a_heading\n\n"
     "        return [c for c in v if not is_a_heading(c)]\n"),
]
