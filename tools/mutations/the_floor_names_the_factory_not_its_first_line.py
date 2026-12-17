"""The whole floor's headline does not name the first stopped line by its name.

Each cut restores the defect from one side: a line's stop leading the factory again (by its
rung, by the sort, by blocking Armed), the counted sentence going missing, swallowing a
deployment of one line, or counting its kinds wrong. A line's own floor needs no cut of its own:
its scope is one line, so it falls under "a deployment of one line" (a guard `not project` once
stood there, and a cut of it survived because it was dead).
"""

TEST = "tests/test_the_floor_names_the_factory_not_the_first_line_by_name.py"
LADDER = "beeverforge/floor/ladder.py"

MUTATIONS = [
    ("a line's stop leads the whole floor again while another line takes cards", LADDER,
     "            for c in line_stops:\n                c.demoted = True\n",
     "            pass\n"),

    ("a demoted stop still wins the sort, first by name", LADDER,
     "key=lambda c: (c.demoted, c.rung, c.project))",
     "key=lambda c: (c.rung, c.project))"),

    ("a demoted stop still keeps the rest of the floor from saying Armed", LADDER,
     "    blocked = any(c.rung < 8 and not c.demoted for c in out)\n",
     "    blocked = any(c.rung < 8 for c in out)\n"),

    ("every line off, and nothing says so once", LADDER,
     "        elif len(rows) > 1:\n            out.append(_lines_stopped(line_stops, len(rows)))\n",
     ""),

    ("a deployment of one line loses the name of its line", LADDER,
     "        elif len(rows) > 1:\n",
     "        elif len(rows) >= 1:\n"),

    ("every line off, and the lines are demoted under nothing", LADDER,
     "        if len({c.project for c in line_stops}) < len(rows):\n",
     "        if len({c.project for c in line_stops}) <= len(rows):\n"),

    ("the counted sentence counts every stop as a pickup that is off", LADDER,
     '    pickup = sum(1 for c in line_stops if c.cause == "pickup_off")\n',
     "    pickup = len(line_stops)\n"),
]
