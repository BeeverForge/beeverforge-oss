"""#497 — a harness-only change re-checks only the harness stations — proven by breaking it.

THE CLAIMS:

  1. A harness-only change with passing stations refreshes the proof in place instead of expiring.
  2. The re-check runs only the harness stations, keeping box/setup/validate/component findings.
  3. A failing harness station expires the proof naming the station and its remedy, and records
     nothing: the worker proves the box again, as it does today.
  4. Any other moved fact expires the whole proof without re-checking the harness; a rebuild that
     leaves the image's toolchain is not one.
  5. An unreadable harness version on either side is not read as moved.
  6. The re-check runs at most once per new harness version, and a proof that is running is not
     an attempt.
  7. Only the poller and the attended driver re-check; a reader says what the poller will do.
  8. A proof recorded while the stations ran is not saved over.
"""

TEST = "tests/test_a_harness_change_rechecks_only_the_harness_stations.py"

BOX = "beeverforge/box_prove.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CLI = "beeverforge/cli.py"

MUTATIONS = [
    ("a harness-only change returns today's expiry without re-checking its stations", BOX,
     "        updated = recheck(proof)\n    except ProveBusy:",
     "        updated = None\n    except ProveBusy:"),

    ("a failing harness station leaves the refreshed proof ok", BOX,
     "    updated.ok = not updated.failures()\n",
     "    updated.ok = True\n"),

    ("the re-check drops the recorded box and gate findings", BOX,
     "    kept = [f for f in (proof.findings or []) if f.check not in _HARNESS_CHECKS]\n",
     "    kept = []\n"),

    ("a harness change together with a moved toolchain is re-checked anyway", BOX,
     "            return Expired(\n"
     "                f\"the harness changed ({_one_harness_line(old_harness)} → \"\n"
     "                f\"{_one_harness_line(new_harness)}) and the image {proof.image} changed \"\n"
     "                f\"({proof.digest[:19]}… → {digest[:19]}…) — {run_it}\")\n",
     "            pass\n"),

    ("a rebuild that leaves the toolchain expires a harness change", BOX,
     "        if now and proof.toolchain and now == proof.toolchain:\n",
     "        if False:\n"),

    ("an unreadable harness version is read as a changed one", BOX,
     "        if proof.harness and harness and proof.harness != harness:\n",
     "        if proof.harness != harness:\n"),

    ("the re-check runs on every tick for the same new harness version", BOX,
     "    if _harness_recheck_attempted(proof, new_harness):\n",
     "    if False:\n"),

    ("a proof that is running counts as the attempt", BOX,
     "        _forget_the_harness_recheck(proof)\n        log.info(\"a proof of %s is running",
     "        log.info(\"a proof of %s is running"),

    ("a failed re-check is recorded as the proof", BOX,
     "    if not updated.ok:\n",
     "    if not updated.ok:\n        _copy_the_proof(proof, updated)\n        save(proof)\n"),

    ("a reader opens the box and spends the attempt", BOX,
     "proof=current)) if may_recheck else None)",
     "proof=current)) if True else None)"),

    ("a reader is told the whole box is to be proven and nothing more", BOX,
     "    if recheck is None:\n        # A READER'S ANSWER",
     "    if False:\n        # A READER'S ANSWER"),

    ("a proof recorded while the stations ran is saved over", BOX,
     "            if recorded is None or recorded.at != proof.at:\n",
     "            if False:\n"),

    ("the poller's gate does not re-check", ACTIVITIES,
     "gate_reason(project, sandbox=default_sandbox(), may_recheck=True,",
     "gate_reason(project, sandbox=default_sandbox(),"),

    ("the attended driver's gate does not re-check", CLI,
     "    default_held = gate_reason(project, sandbox=box, may_recheck=True)\n",
     "    default_held = gate_reason(project, sandbox=box)\n"),
]
