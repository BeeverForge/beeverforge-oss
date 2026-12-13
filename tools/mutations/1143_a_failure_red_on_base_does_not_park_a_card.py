"""#1143, proven by breaking it — a failure red on the base spends no repair and parks nothing.

THE CLAIMS:

  1. **The repair loop does not run for a gate red only on the base's own failures** (`not
     (compared and compared.settled)`), on the first pass and on the review-repair pass.
  2. **A repair brief for a mixed failure names only what the card owes** (the cut in
     `_gates_brief`).
  3. **The base checkout goes in a `finally`**: on success, failure and timeout alike.
  4. **A gate that `cd`s first reruns from that directory in the base checkout**, and the checkout
     is one per project and job.
  5. **The rerun is given strictly less time than its gate.**

Run: `python tools/mutate.py tools/mutations/1143_a_failure_red_on_base_does_not_park_a_card.py`
"""

TEST = "tests/test_a_failure_already_red_on_base_does_not_park_a_card.py"
MACHINE = "beeverforge/orchestrator/machine.py"
BASE = "beeverforge/orchestrator/base_red.py"

MUTATIONS = [
    ("the repair loop ignores a settled comparison: base-red failures spend the budget",
     MACHINE,
     "                and not (compared and compared.settled)\n",
     ""),

    ("the park after the loop ignores a settled comparison: a base-red card is held",
     MACHINE,
     "            if not result.all_passed and not (compared and compared.settled):\n",
     "            if not result.all_passed:\n"),

    ("the review-repair pass parks a card whose only red tests are base-red",
     MACHINE,
     "                    if not _all_passed(validations) and "
     "not (compared and compared.settled):\n",
     "                    if not _all_passed(validations):\n"),

    ("a repair brief still carries the base-red tests' tracebacks",
     MACHINE,
     "        words = base_red.without(words, compared.base_red_pairs)\n",
     "        pass\n"),

    ("the base checkout is removed only when the rerun went well, not in a `finally`",
     BASE,
     "    finally:\n        try:\n            box.run(workspace=ws, command=drop, timeout=60)\n"
     "        except Exception as exc:  # logged: the sibling is the only thing left\n"
     "            log.warning(\"could not remove the base checkout %s (%s)\", where, "
     "str(exc)[:160])\n",
     "    else:\n        pass\n"),

    ("the rerun ignores the directory the gate changed into",
     BASE,
     "        workdir = workdir_of(gate.command)\n",
     "        workdir = \"\"\n"),

    ("the checkout directory ignores the project and the job",
     BASE,
     'digest = hashlib.sha256(f"{scope}\\0{branch}\\0{ref}".encode()).hexdigest()[:16]',
     'digest = hashlib.sha256(f"{branch}\\0{ref}".encode()).hexdigest()[:16]'),

    ("the rerun is given as long as the gate itself",
     BASE,
     "    return max(1, min(RERUN_TIMEOUT, (gate_seconds - 1) // 2))",
     "    return gate_seconds"),
]
