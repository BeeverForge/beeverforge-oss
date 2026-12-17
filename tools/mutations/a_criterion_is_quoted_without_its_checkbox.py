"""A criterion is read without its checkbox, once, where the card is parsed, and the writers that
put the box back give a card back unchanged — proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_criterion_is_quoted_without_its_checkbox.py

The claims, each a row:

  1. the parser reads a criterion, and a scenario's opening line, without its box;
  2. the bar a person saves keeps each box as the card wrote it — ticked or not — gives a new
     criterion of a boxed card the card's box, writes none on a card that had none, and never
     boxes twice a criterion handed back with its box;
  3. the listed bar ends at its last criterion.
"""

TEST = "tests/test_a_criterion_is_quoted_without_its_checkbox.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
MODULE = "beeverforge/product/module.py"

MUTATIONS = [
    # 1. the parser
    ("a criterion keeps its box", PARSE,
     '    bare = _BOX.sub("", text, count=1)\n',
     "    bare = text\n"),
    ("a scenario's opening line keeps its box", PARSE,
     '        return "scenario", bare, bulleted\n',
     '        return "scenario", text, bulleted\n'),

    # 2. the bar
    # re-pinned 2026-12-14: a criterion the card holds is written as the card wrote it
    ("a criterion that stays is written again as a new one", MODULE,
     "                out.append(mine.lines)\n",
     "                out.append(f\"- {box} {said[n]}\" if box else f\"- {said[n]}\")\n"),
    ("each step of a scenario handed back a line each is a criterion", MODULE,
     "            took = next((k for k in (1, len(mine.text.splitlines())) if _as_said(mine.text)\n",
     "            took = next((k for k in (1,) if _as_said(mine.text)\n"),
    ("one written twice keeps the first one's tick for both", MODULE,
     "                held.remove(mine)\n", ""),
    ("a card written with no box is given boxes", MODULE,
     '    listed = _bar_lines(old, criteria, box="[ ]" if boxed else "")\n',
     '    listed = _bar_lines(old, criteria, box="[ ]")\n'),
    ("a criterion handed back with its box is boxed twice", MODULE,
     '    said = [_WRITTEN_BOX.sub("", str(c), count=1) for c in criteria]\n',
     "    said = [str(c) for c in criteria]\n"),
    ("the form is handed the criteria without their boxes", PARSE,
     '        "criteria": [f"{c.box} {c.text}" if c.box else c.text\n',
     '        "criteria": [c.text\n'),

    # 3. the listed bar
    ("the listed bar adds a blank line the card was not written with", MODULE,
     '    return _with_section(body, "Acceptance criteria", f"## {heading}\\n\\n{listed}")\n',
     '    return _with_section(body, "Acceptance criteria", f"## {heading}\\n\\n{listed}\\n")\n'),
]
