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
  6. **Every other gate re-run asks the same question** (review findings 2-4 on PR 1154): the
     suppression repair does not park a base-red card; the adjust pass spends no repair on a
     base-red test, cuts it from its brief, pushes, and leaves the merge to a person; a gate tail
     that names fewer failures than it counts is no reading.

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

    ("the suppression repair parks a card whose only red tests are base-red",
     MACHINE,
     "                if not _all_passed(validations) and not (compared and compared.settled):\n"
     "                    reason = (f\"suppression-repair {supp_attempts} broke a gate",
     "                if not _all_passed(validations):\n"
     "                    reason = (f\"suppression-repair {supp_attempts} broke a gate"),

    ("the adjust pass's repair loop spends its budget on base-red tests",
     MACHINE,
     "            and not _never_ran(validations)\n"
     "            and not (compared and compared.settled)\n",
     "            and not _never_ran(validations)\n"),

    ("the adjust pass holds a change red only on base-red tests",
     MACHINE,
     "        if compared and compared.settled:\n"
     "            return validations, None, fixes, compared.base_red\n",
     ""),

    ("an adjust repair brief still carries the base-red tests",
     MACHINE,
     "                               _gates_brief(validations, compared))\n"
     "            for action in fix.actions:\n",
     "                               _gates_brief(validations))\n"
     "            for action in fix.actions:\n"),

    ("an adjust pass red on the base arms the merge like a green one",
     MACHINE,
     "                auto_merge=not red_on_base, review=review, validations=validations,\n",
     "                auto_merge=True, review=review, validations=validations,\n"),

    ("an adjust pass red on the base leaves a merge armed before it standing",
     MACHINE,
     "                if pr_url:\n"
     "                    self.forge.disable_auto_merge(pr=pr_url)  # before the stop is asked, as "
     "above\n"
     '                    self._unless_stopped("request_reviewers on a red base")\n'
     "                    self.forge.request_reviewers(pr=pr_url, "
     "reviewers=self.manifest.reviewers)\n"
     "                self._emit(ticket, \"note\",\n"
     "                           \"red on the base too, so the merge is a person's: \"\n",
     "                self._emit(ticket, \"note\",\n"
     "                           \"red on the base too, so the merge is a person's: \"\n"),

    ("a gate tail naming fewer failures than it counts is read as the whole of them",
     MACHINE,
     "    if not named or counted == 0 or len(named) < counted:\n",
     "    if not named:\n"),
]
