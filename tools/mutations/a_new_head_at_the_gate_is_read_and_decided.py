"""A new head at a person's merge gate is read, and the merge decided on it — proven by breaking it.

THE CLAIMS:

  1. **One path for every head change** (`tests/test_a_new_head_at_the_gate_is_read_and_decided
     .py`): an adjust or a repair that pushed while a person holds the merge is followed by a read
     of the new head, with the pass's own gates; the verdict replaces the out-of-date one and is
     said; the same policy merges or holds. A pass that pushed nothing reads nothing; a job the
     machine merges by itself is not read; the arm is behind a marker of each read.
  2. **About the current head** (`tests/test_a_re_review_decides_the_merge_again_and_says_so.py`):
     a protected path or a suppression the head adds holds; what an older head touched does not.
"""

TEST = "tests/test_a_new_head_at_the_gate_is_read_and_decided.py"
MACHINE_TEST = "tests/test_a_re_review_decides_the_merge_again_and_says_so.py"

WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    ("an adjust that pushed at the gate reads nothing", WORKFLOW,
     "        if passed.code_changed is True:\n"
     "            pushed = _the_head_a_pass_pushed(passed)\n"
     "            if pushed:\n"
     "                result.merge_head = pushed\n"
     "                self._the_factory_moved_the_head = False\n"
     "            else:\n"
     "                self._the_factory_moved_the_head = True\n"
     "            self._it_moves_soon()\n"
     "            answered = await self._a_new_head_is_read(params, result, pr_url,\n",
     "        if False:\n"
     "            pushed = _the_head_a_pass_pushed(passed)\n"
     "            if pushed:\n"
     "                result.merge_head = pushed\n"
     "                self._the_factory_moved_the_head = False\n"
     "            else:\n"
     "                self._the_factory_moved_the_head = True\n"
     "            self._it_moves_soon()\n"
     "            answered = await self._a_new_head_is_read(params, result, pr_url,\n"),

    ("an adjust that pushed nothing reads", WORKFLOW,
     "        if passed.code_changed is True:\n"
     "            pushed = _the_head_a_pass_pushed(passed)\n"
     "            if pushed:\n"
     "                result.merge_head = pushed\n"
     "                self._the_factory_moved_the_head = False\n"
     "            else:\n"
     "                self._the_factory_moved_the_head = True\n"
     "            self._it_moves_soon()\n"
     "            answered = await self._a_new_head_is_read(params, result, pr_url,\n",
     "        if True:\n"
     "            pushed = _the_head_a_pass_pushed(passed)\n"
     "            if pushed:\n"
     "                result.merge_head = pushed\n"
     "                self._the_factory_moved_the_head = False\n"
     "            else:\n"
     "                self._the_factory_moved_the_head = True\n"
     "            self._it_moves_soon()\n"
     "            answered = await self._a_new_head_is_read(params, result, pr_url,\n"),

    ("a repair that pushed on a person's pull request reads nothing", WORKFLOW,
     "                if rep.code_changed:\n"
     "                    pushed = _the_head_a_pass_pushed(rep)\n"
     "                    if pushed:\n"
     "                        result.merge_head = pushed\n"
     "                        self._the_factory_moved_the_head = False\n"
     "                    else:\n"
     "                        self._the_factory_moved_the_head = True\n"
     "                    self._it_moves_soon()\n"
     "                    answered = await self._a_new_head_is_read(\n",
     "                if False:\n"
     "                    pushed = _the_head_a_pass_pushed(rep)\n"
     "                    if pushed:\n"
     "                        result.merge_head = pushed\n"
     "                        self._the_factory_moved_the_head = False\n"
     "                    else:\n"
     "                        self._the_factory_moved_the_head = True\n"
     "                    self._it_moves_soon()\n"
     "                    answered = await self._a_new_head_is_read(\n"),

    ("the new head is decided on the old head's gates", WORKFLOW,
     "            result.validations = list(gates)\n",
     "            pass\n"),

    ("a job the machine merges by itself is read as a person's gate", WORKFLOW,
     "        if result.auto_merge or not params.review:\n            return None\n"
     "        self._head_reads += 1\n",
     "        if not params.review:\n            return None\n"
     "        self._head_reads += 1\n"),

    ("the new head is read and nothing is decided or said", WORKFLOW,
     "        return await self._the_reading_is_in(params, result, pr_url, read, decides=True)\n",
     "        return await self._the_reading_is_in(params, result, pr_url, read, decides=False)\n"),

    ("the new head's read is not behind a marker", WORKFLOW,
     '        if not workflow.patched(f"{A_NEW_HEAD_IS_READ}-{self._head_reads}"):\n',
     "        if False:\n"),

    ("a protected path the head touches does not hold", MACHINE,
     '                "protected_hits": list(hits[:protected_policy.MAX_SHOWN]),\n',
     '                "protected_hits": [],\n', MACHINE_TEST),

    ("a suppression the head adds does not hold", MACHINE,
     '                "added_suppressions": _added_suppressions(diff),\n',
     '                "added_suppressions": [],\n', MACHINE_TEST),

    ("what an older head touched holds the current one", MACHINE,
     '        again = first.model_copy(update={**head, "review": review})\n',
     '        again = first.model_copy(update={**{k: v for k, v in head.items() if k not in (\n'
     '            "protected_hits", "protected_count", "added_suppressions")}, "review": review})\n',
     MACHINE_TEST),
]
