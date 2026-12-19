"""A pull request that went to people can be sent back for a pass, and a wrong resume choice says
so (#746).

Run:  .venv/bin/python tools/mutate.py tools/mutations/746_a_pull_request_that_went_to_people_can_be_sent_back.py

A job whose pull request went to people parks in the merge watch on a person's question (resume /
skip) when a check only a person settles holds it. `adjust` did not reach it, and a resume with a
wrong choice was refused as "not parked". One row per guard: the typed refusal and its arm in the
catalog, its wording, the remedy that names `adjust` only where it is heard, the seam's doorway
into the park and its budget, the handler that stores the answer, the park that wakes for it with
its own act, the payload that says it hears one, and each call site that passes the loop's marker.
"""

TEST = "tests/test_a_pull_request_that_went_to_people_can_be_sent_back.py"
ENGINE = "tests/test_a_person_gated_pull_request_hears_an_adjust.py"

VIEW = "beeverforge/runtime/temporal/view.py"
CATALOG = "beeverforge/actions/catalog.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    ("the catalog folds a wrong answer to a parked question into 'not parked'", CATALOG,
     "    if isinstance(exc, tv.NotThisParksAnswer):\n",
     "    if isinstance(exc, tv.GateDeaf):\n"),

    ("a wrong choice is a plain RuntimeError again", VIEW,
     "            raise NotThisParksAnswer(\n"
     "                f\"{choice!r} is not one of this park's options:",
     "            raise RuntimeError(\n"
     "                f\"{choice!r} is not one of this park's options:"),

    ("a bare resume on a question is a plain RuntimeError again", VIEW,
     "            raise NotThisParksAnswer(\n"
     "                \"this park asks a question",
     "            raise RuntimeError(\n"
     "                \"this park asks a question"),

    ("the wrong choice is said in the old parenthesis", VIEW,
     "{choice!r} is not one of this park's options: {', '.join(options)} — ",
     "{choice!r} is not one of this park's options ({', '.join(options)}) — "),

    ("the remedy never names adjust", VIEW,
     '    if parked.get("hears_adjust") is not True or parked.get("adjusts_left") == 0:\n'
     '        return ""\n',
     '    return ""\n'),

    ("the remedy names adjust on a park that would refuse it", VIEW,
     '    if parked.get("hears_adjust") is not True or parked.get("adjusts_left") == 0:\n',
     '    if False:\n'),

    ("the seam never looks for a park that hears adjust", VIEW,
     '    if gate or answer not in ("adjust", "merge"):\n',
     '    if True:\n'),

    ("the seam takes any park for one that hears adjust", VIEW,
     '    if not isinstance(parked, dict) or parked.get("hears_adjust") is not True:\n',
     '    if not isinstance(parked, dict):\n'),

    ("the seam delivers an adjust past the budget to the park", VIEW,
     '    if answer in ("adjust", "address") and gate.get("adjusts_left") == 0:\n',
     '    if answer == "address" and gate.get("adjusts_left") == 0:\n'),

    ("the handler drops an adjust at a park that hears it", WORKFLOW,
     '        return (answer in ("adjust", "merge")\n'
     '                and (self._paused or {}).get(f"hears_{answer}") is True)\n',
     '        return False\n'),

    ("the handler stores any answer at a park that hears adjust", WORKFLOW,
     '        return (answer in ("adjust", "merge")\n'
     '                and (self._paused or {}).get(f"hears_{answer}") is True)\n',
     '        return (self._paused or {}).get("hears_adjust") is True\n'),

    ("the park does not wake for a stored adjust", WORKFLOW,
     "        return self._action is not None or (bool(hears) and self._gate is not None)\n",
     "        return self._action is not None\n",
     ENGINE),

    ("the woken park returns its default, skip, and the job is discarded", WORKFLOW,
     '        return "merge" if hears.get("hears_merge") else "adjust" if hears else default\n',
     "        return default\n",
     ENGINE),

    ("the park does not publish that it hears adjust", WORKFLOW,
     '        if not (heard and workflow.patched("a-pull-request-that-went-to-people-hears-adjust")):\n',
     "        if True:\n",
     ENGINE),

    ("the park publishes the passes left without the ones spent", WORKFLOW,
     '                "adjusts_left": max(0, params.adjust_passes - self._adjust_passes)}\n',
     '                "adjusts_left": params.adjust_passes}\n',
     ENGINE),

    ("the check park is not told the loop can hear an answer", WORKFLOW,
     '                    params, result, "check", asked=asked, heard=heard)\n',
     '                    params, result, "check", asked=asked)\n',
     ENGINE),

    ("the behind park is not told the loop can hear an answer", WORKFLOW,
     '                            params, result, "behind", heard=heard)\n',
     '                            params, result, "behind")\n',
     ENGINE),

    ("the dirty park is not told the loop can hear an answer", WORKFLOW,
     '                        params, result, "dirty", heard=heard, met=met)\n',
     '                        params, result, "dirty", met=met)\n',
     ENGINE),

    ("an adjust at the behind park is read as a choice to merge now", WORKFLOW,
     '                        if choice == "merge":  # human chose: force it in now\n',
     '                        if choice == "merge" or act == "adjust":\n',
     ENGINE),
]
