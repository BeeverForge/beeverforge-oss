"""A harness failure in the pre-flight is named as one and filed once (#247), proven by breaking
each claim.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/247_a_harness_that_fails_in_the_preflight.py
"""

TEST = "tests/test_a_harness_that_fails_in_the_preflight.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("a failed harness result falls through to unparseable verdict", ACTIVITIES,
     "        if not res.ok:\n"
     "            if res.pause_reason:\n"
     "                return unsized(f\"agent paused: {res.pause_reason}\")\n",
     "        if not res.ok and res.pause_reason:\n"
     "            return unsized(f\"agent paused: {res.pause_reason}\")\n"
     "        if False:\n",
     TEST),
    ("a harness failure degrades with the whole error instead of its first line", ACTIVITIES,
     "    for line in (_sizer_result_text(res) or getattr(res, \"summary\", \"\") or "
     "\"\").splitlines():\n"
     "        if line.strip():\n"
     "            return line.strip()[:300]\n",
     "    for line in (_sizer_result_text(res) or getattr(res, \"summary\", \"\") or "
     "\"\").splitlines():\n"
     "        if line.strip():\n"
     "            return (_sizer_result_text(res) or getattr(res, \"summary\", \"\"))[:300]\n",
     TEST),
    ("a harness failure files no deployment impediment", ACTIVITIES,
     "            _the_sizer_harness_could_not_run(project, error)\n",
     "            pass\n",
     TEST),
    ("the impediment does not name the role, binary and error", ACTIVITIES,
     "    impediment.report(project, impediment.HARNESS_CANNOT_RUN,\n"
     "                      f\"role sizer, {where}: {error}\")\n",
     "    impediment.report(project, impediment.HARNESS_CANNOT_RUN, error)\n",
     TEST),
    ("a successful sizing never closes the impediment", ACTIVITIES,
     "        _the_sizer_harness_worked(project)\n",
     "        pass\n",
     TEST),
]
