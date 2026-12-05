"""#929 — the engine's web UI is a release a current browser can open, and every way it can go back
to a blank page is red.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/929_the_engines_ui_opens_in_current_browsers.py

Five cuts. The first three put back a tag the guard must refuse: the release this file pinned
before #929 (its page is blank in Chrome 158 and later), the release one below the fix, and a
floating tag no floor can be held under. The last two cut the guard itself: a floor that fell back
to the old release, and a comparison made on text, where "2.100.0" sorts below "2.58.1".
"""

TEST = "tests/test_the_engines_ui_opens_in_current_browsers.py"

COMPOSE = "docker-compose.yml"

MUTATIONS = [
    # ── a tag the guard must refuse ─────────────────────────────────────────────────────────────
    ("the engine's UI goes back to the release whose page is blank in Chrome 158",
     COMPOSE,
     "    image: temporalio/ui:2.59.0",
     "    image: temporalio/ui:2.31.2"),

    ("the engine's UI is one release below the fix, which still asks for 'strict-dynamic'",
     COMPOSE,
     "    image: temporalio/ui:2.59.0",
     "    image: temporalio/ui:2.58.0"),

    ("the engine's UI floats on `latest`, so a release can blank it with no change here",
     COMPOSE,
     "    image: temporalio/ui:2.59.0",
     "    image: temporalio/ui:latest"),

    # ── the guard itself ────────────────────────────────────────────────────────────────────────
    ("the floor falls back to the release whose page is blank, so the guard admits it",
     TEST,
     "FIRST_RELEASE_THAT_OPENS = (2, 58, 1)",
     "FIRST_RELEASE_THAT_OPENS = (2, 31, 2)"),

    ("a release is compared as text, so 2.100.0 sorts below the fix",
     TEST,
     "    return release is not None and release >= FIRST_RELEASE_THAT_OPENS",
     "    return (release is not None and \".\".join(map(str, release))\n"
     "            >= \".\".join(map(str, FIRST_RELEASE_THAT_OPENS)))"),
]
