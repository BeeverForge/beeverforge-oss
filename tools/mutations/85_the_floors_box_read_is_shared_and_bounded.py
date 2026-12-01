"""#85: the floor's box read is shared by concurrent readers and bounded by a deadline.

One row per check: nobody joins the read in flight, the wait is unbounded, a read that ran out of
time is reported as no projects, the deadline is not the deployment's to set, a bad value is not
refused, and the ladder stops saying the boxes were not read in time.
"""

TEST = "tests/test_the_floors_box_read_is_shared_and_bounded.py"
READING = "beeverforge/floor/reading.py"
LADDER = "beeverforge/floor/ladder.py"

MUTATIONS = [
    ("nobody joins a box read in flight — ten floor reads are ten reads", READING,
     "_projects_read.shared(lambda flight: _read_projects()), deadline)",
     "_read_projects(), deadline)"),

    ("the wait is unbounded, so a forge that hangs holds the floor", READING,
     "_projects_read.shared(lambda flight: _read_projects()), deadline)",
     "_projects_read.shared(lambda flight: _read_projects()), None)"),

    ("a box read that ran out of time claims there are no projects", READING,
     "        return None, True\n",
     "        return [], True\n"),

    ("the deadline is not the deployment's to set", READING,
     '        wanted = float(os.environ.get("BEEVERFORGE_PROJECTS_DEADLINE", "")\n'
     "                       or _PROJECTS_DEADLINE_S)",
     "        wanted = _PROJECTS_DEADLINE_S"),

    ("a deadline that is not positive is taken as it is", READING,
     "    if wanted > 0:\n        return wanted",
     "    if True:\n        return wanted"),

    ("the ladder no longer says the boxes could not be read in time", LADDER,
     '"which projects exist, because their boxes could not be read in time"',
     '"which projects exist and whether their boxes are proven"'),

    ("the deadline is read again for the warning, so a bad value is warned about twice",
     "beeverforge/floor/reading.py",
     '                    "reporting the projects unread. The read itself is still running.", deadline)',
     '                    "reporting the projects unread. The read itself is still running.",\n'
     '                    projects_deadline())'),
]
