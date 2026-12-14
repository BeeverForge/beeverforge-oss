"""#1145, proven by breaking it — one project hold instead of N parks for a red base.

THE CLAIMS (each cut below must turn a test red):

  1. `prove_the_box` re-checks the hold after a proof of the base, under the PROJECT's key (the one
     the hold is stored under), and never after a proof of a branch.
  2. The proof it reads is the one just run — never the file's, where a run that measured nothing
     leaves an earlier red set.
  3. A test leaves the hold only when the proof measured ITS GATE, on a commit other than the one it
     was seen red on, and found it green: a proof of the same commit clears nothing, an unmeasured
     (renamed) gate clears nothing, a gate's set is never another gate's.
  4. The hold's file is written only when its content changes, so no join of a card moves anything
     a clearing prove reads.
  5. The gate a base-red test failed in is kept, from the comparison to the file.
  6. A card parked before the hold, whose test id the gate tail cut, is still listed; one whose test
     only starts alike is not.

Run: `python tools/mutate.py tools/mutations/1145_one_project_hold_for_a_red_base.py`
"""

TEST = "tests/test_one_project_hold_for_a_red_base.py"
PROVE = "beeverforge/box_prove.py"
HOLD = "beeverforge/orchestrator/base_red_hold.py"
BASE = "beeverforge/orchestrator/base_red.py"

MUTATIONS = [
    ("`prove_the_box` does not re-check the hold at all",
     PROVE,
     "    if not ref:\n        _re_check_the_hold(key, proof)\n",
     "    if not ref:\n        pass\n"),

    ("a proof of a branch re-checks the hold too",
     PROVE,
     "    if not ref:\n        _re_check_the_hold(key, proof)\n",
     "    if True:\n        _re_check_the_hold(key, proof)\n"),

    ("the hold is re-checked under another key than the project's",
     PROVE,
     "        _re_check_the_hold(key, proof)\n",
     "        _re_check_the_hold(repo or 'other', proof)\n"),

    ("the hold is re-checked against the proof ON FILE, where an earlier red set is kept",
     PROVE,
     "        _re_check_the_hold(key, proof)\n",
     "        _re_check_the_hold(key, load(key) or proof)\n"),

    ("a prove of the very commit the test was seen red on clears it",
     HOLD,
     "                if r.base == at or r.gate not in measured:\n",
     "                if r.gate not in measured:\n"),

    ("a gate the proof did not measure is read as green",
     HOLD,
     "                if r.base == at or r.gate not in measured:\n"
     "                    kept.append(r)  # this proof says nothing of it\n"
     "                elif r.test in measured[r.gate]:\n",
     "                if r.base == at:\n"
     "                    kept.append(r)  # this proof says nothing of it\n"
     "                elif r.test in measured.get(r.gate, ()):\n"),

    ("any gate's red set answers for the test's gate",
     HOLD,
     "                elif r.test in measured[r.gate]:\n",
     "                elif any(r.test in ids for ids in measured.values()):\n"),

    ("a test still red is dropped from the hold",
     HOLD,
     "                elif r.test in measured[r.gate]:\n                    kept.append(Red(",
     "                elif False:\n                    kept.append(Red("),

    ("a test still red is never moved to the newer base it was seen on",
     HOLD,
     "kept.append(Red(r.gate, r.test, at))  # still red",
     "kept.append(r)  # still red"),

    ("the hold is rewritten on every card, changed or not",
     HOLD,
     "            if hold != before:\n                _write(path, hold)\n",
     "            _write(path, hold)\n"),

    ("a prove rewrites the hold when it changed nothing",
     HOLD,
     "            if tuple(kept) == hold.reds:\n                return hold\n",
     "            if False:\n                return hold\n"),

    ("a test already on the hold is added again by the next card",
     HOLD,
     "(g, t) not in have)",
     "True)"),

    ("a hold with no test left stays on file",
     HOLD,
     "            if not kept:\n                with contextlib.suppress(FileNotFoundError):\n"
     "                    path.unlink()\n                return None\n",
     "            if not kept:\n                return None\n"),

    ("the gate a base-red test failed in is not kept",
     BASE,
     "by_gate.add((gate_key(gate.name, gate.command), test_id(*t)))",
     "by_gate.add((\"\", test_id(*t)))"),

    ("a card whose test id the gate tail cut is not listed",
     HOLD,
     "    if len(line) < _GATE_LINE_CHARS:\n        return False\n",
     "    if True:\n        return False\n"),

    ("a card whose test only starts like the wanted one is listed",
     HOLD,
     "    if len(line) < _GATE_LINE_CHARS:\n        return False\n",
     "    if False:\n        return False\n"),

    ("a card that is no longer parked is listed as parked before",
     HOLD,
     "if not states or states[-1].get(\"message\") != \"on_hold\":",
     "if not states:"),
]
