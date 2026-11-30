"""A scaffolded manifest can be proven on the shipped image (#690) — one cut per new check.

ROW 1 IS THE SECURITY GATE WRITTEN BACK: the scaffold names semgrep, which the image lacks.
ROW 2 IS A STANDARD-LIBRARY REPOSITORY SENT TO pytest: unittest tests are no longer recognised.
ROW 3 IS THE PLACEHOLDER COMMENT DROPPED from a guess.
ROW 4 IS AN ADVISORY GATE THAT COULD NOT RUN FAILING THE PROOF again.
ROW 5 IS A REQUIRED GATE THAT COULD NOT RUN NOT SAYING SO.
ROW 6 IS THE UNCOMMENTED COMMAND THE IMAGE LACKS going unseen: the Dockerfile reading finds nothing.
"""

TEST = "tests/test_a_scaffolded_manifest_can_be_proven_on_the_shipped_image.py"

MUTATIONS = [
    ("the scaffold writes the semgrep security gate uncommented again",
     "beeverforge/onboarding/starter.py",
     '  # security:\n  #   command: "semgrep --config=auto --error --quiet ."\n'
     '  #   advisory: true\n  #   timeout_minutes: 20\n',
     '  security:\n    command: "semgrep --config=auto --error --quiet ."\n'
     '    advisory: true\n    timeout_minutes: 20\n'),

    ("unittest tests are not recognised — every repository is sent to pytest",
     "beeverforge/onboarding/starter.py",
     '    if imports_unittest and not imports_pytest and not _pytest_configured(root):',
     '    if False:'),

    ("a guess is written without the placeholder comment",
     "beeverforge/onboarding/starter.py",
     '    test_block = (f"  {note}\\n" if note else "")',
     '    test_block = ""'),

    # RETIRED 2026-11-30: "an advisory gate that could not run fails the proof again" — it does,
    # by the rule kept from `an_advisory_gate_cannot_hold_a_pickup` (a command the box cannot run
    # is not advisory), which that plan's exception row holds.
    ("a gate that could not run is said as an exit code, not as could-not-run",
     "beeverforge/box_prove.py",
     "        if _cannot_run(rc, out) and not timed_out(rc, out):",
     "        if False:"),

    ("the Dockerfile reading finds no installed tool, so the image check proves nothing",
     "tests/test_a_scaffolded_manifest_can_be_proven_on_the_shipped_image.py",
     "            words.update(re.findall(r\"[A-Za-z0-9][A-Za-z0-9._+-]*\", run))",
     "            words.update(re.findall(r\"[A-Za-z0-9][A-Za-z0-9._+-]*\", run) + ['semgrep'])"),

    # ── the review of #816 ──
    ("unittest is run bare wherever the tests are, so a tests/ with no __init__.py runs none",
     "beeverforge/onboarding/starter.py",
     "        return (setup, found, \"\") if found else (setup, \"python -m unittest\", _PLACEHOLDER)",
     "        return setup, \"python -m unittest\", \"\""),
    ("tests in directories discovery does not reach are said to be reached",
     "beeverforge/onboarding/starter.py",
     "            unreached.add(\"/\".join(parts[:-1]))\n",
     "            reached_somewhere = True\n"),

    # ── the second review of #816 ──
    ("one unreached directory is discovered alone though other tests are reached",
     "beeverforge/onboarding/starter.py",
     "    if len(unreached) == 1 and not reached_somewhere:\n",
     "    if len(unreached) == 1:\n"),
    ("any test-named file is taken for a unittest test", "beeverforge/onboarding/starter.py",
     "        if \"import unittest\" not in text and \"from unittest\" not in text:\n",
     "        if False:\n"),
    ("pytest from a requirements file that does not install it is written as certain",
     "beeverforge/onboarding/starter.py",
     "        return setup, \"pytest -q\", \"\" if installs else _PLACEHOLDER",
     "        return setup, \"pytest -q\", \"\""),

    # ── the third review of #816 ──
    ("a test file unittest does not discover is taken as certain", "beeverforge/onboarding/starter.py",
     "        if not path.name.startswith(\"test\") or not _TESTCASE.search(text):\n",
     "        if False or not _TESTCASE.search(text):\n"),
    ("a file with no TestCase is taken as certain", "beeverforge/onboarding/starter.py",
     "        if not path.name.startswith(\"test\") or not _TESTCASE.search(text):\n",
     "        if not path.name.startswith(\"test\") or False:\n"),
    # RETIRED 2026-11-30: "module-level test functions are taken as unittest's" — the check it cut
    # moved ahead of the unittest-only ones (the fifth review of #816); the row "a file of plain
    # test functions that imports nothing is ignored" cuts it there.
    ("a file of plain test functions that imports nothing is ignored",
     "beeverforge/onboarding/starter.py",
     "        if _MODULE_TEST.search(text) or _PLAIN_TEST_CLASS.search(text):\n",
     "        if _PLAIN_TEST_CLASS.search(text):\n"),

    # ── the fifth review of #816 ──
    ("a pytest-style Test class is taken as unittest's", "beeverforge/onboarding/starter.py",
     "        if _MODULE_TEST.search(text) or _PLAIN_TEST_CLASS.search(text):\n",
     "        if _MODULE_TEST.search(text):\n"),
]
