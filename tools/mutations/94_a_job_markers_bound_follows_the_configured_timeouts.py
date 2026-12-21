"""#94, proven by breaking it — a job's worktree marker outlasts the longest job the configured
timeouts allow.

Run:  .venv/bin/python tools/mutate.py tools/mutations/94_*.py

THE CLAIMS, each held by a row:
  1. **The bound follows the configured ceiling**, so a raised `BEEVERFORGE_AGENT_TIMEOUT` keeps a
     running job's marker holding; bounded by the default (a fixed day) is red, in the new tests
     and in the old guard.
  2. **A day is the floor, and the margin is above the ceiling.**
"""

TEST = "tests/test_a_job_markers_bound_follows_the_configured_timeouts.py"
GUARD = "tests/test_a_crashed_jobs_marker_stops_holding_the_cache_after_a_day.py"

MARKS = "beeverforge/adapters/gitworktrees.py"
TIMEOUTS = "beeverforge/adapters/sandbox/timeouts.py"

MUTATIONS = [
    ("M1 THE DEFECT ITSELF: the marker is bounded by a fixed day, not the configured one", MARKS,
     "JOB_MARKER_MAX_AGE = job_marker_max_age()\n",
     "JOB_MARKER_MAX_AGE = 24 * 60 * 60\n", TEST),
    ("M1, seen from the existing guard: a fixed day does not exceed the configured ceiling", MARKS,
     "JOB_MARKER_MAX_AGE = job_marker_max_age()\n",
     "JOB_MARKER_MAX_AGE = 24 * 60 * 60\n",
     GUARD + "::test_the_markers_bound_outlasts_the_longest_job_the_configured_timeouts_allow"),
    ("M2 the ceiling plus the margin is the ceiling alone", TIMEOUTS,
     "max(24 * 60 * 60, ceiling + JOB_MARKER_MARGIN)",
     "max(24 * 60 * 60, ceiling)", TEST),
    ("M3 the larger of the two is the smaller: the day floor is lost", TIMEOUTS,
     "max(24 * 60 * 60, ceiling + JOB_MARKER_MARGIN)",
     "min(24 * 60 * 60, ceiling + JOB_MARKER_MARGIN)", TEST),
    ("M4 the operations page says the cache is held at most a day again", "docs/operations.md",
     "hour, about 38 h at the defaults —", "hour, at most a day —", TEST),
    ("M5 the operations page's run flow says the cache is held at most a day again",
     "docs/operations.md", "about 38 h at the\n   defaults;", "about a\n   day at the defaults;",
     TEST),
    ("M6 the operations page drops the 36.5 h run limit", "docs/operations.md",
     "may last up to 36.5 hours at the defaults", "may last as long as its gates take", TEST),
    ("M7 the marker's comment says the default is a day again", MARKS,
     "With the defaults that is\n#: 38 h", "With the defaults that is a\n#: day", TEST),
]
