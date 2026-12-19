"""#497 — a harness-only change re-checks only the harness stations — proven by breaking it.

THE CLAIMS:

  1. A harness-only change with passing stations refreshes the proof in place instead of expiring.
  2. The re-check runs only the harness stations, keeping box/setup/validate/component findings.
  3. A failing harness station expires the proof naming the station and its remedy.
  4. Any other moved fact expires the whole proof without re-checking the harness.
  5. An unreadable harness version on either side is not read as moved.
  6. The re-check runs at most once per new harness version.
"""

TEST = "tests/test_a_harness_change_rechecks_only_the_harness_stations.py"

BOX = "beeverforge/box_prove.py"

MUTATIONS = [
    ("a harness-only change returns today's expiry without re-checking its stations", BOX,
     "    if recheck is None:\n        return today\n",
     "    if True:\n        return today\n"),

    ("a failing harness station leaves the refreshed proof ok", BOX,
     "    updated.ok = not updated.failures()\n",
     "    updated.ok = True\n"),

    ("the re-check drops the recorded box and gate findings", BOX,
     "    kept = [f for f in (proof.findings or []) if f.check not in _HARNESS_CHECKS]\n",
     "    kept = []\n"),

    ("a harness change together with a moved image digest is refreshed anyway", BOX,
     "        if harness_moved:\n            return Expired(\n",
     "        if False:\n            return Expired(\n"),

    ("an unreadable harness version is read as a changed one", BOX,
     "        if proof.harness and harness and proof.harness != harness:\n",
     "        if proof.harness != harness:\n"),

    ("the re-check runs on every tick for the same new harness version", BOX,
     "    if _harness_recheck_attempted(proof, new_harness):\n",
     "    if False:\n"),
]
