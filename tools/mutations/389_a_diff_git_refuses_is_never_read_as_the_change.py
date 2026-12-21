"""#389, proven by breaking it — a `git diff` git refused is never read as the change.

The run's five reads of the job's own diff threw git's exit code away, so "fatal: detected dubious
ownership" was the change: the reviewer read it and a pull request was opened on it.

ROW 1 IS THE DEFECT. ROWS 2-6 ARE EACH READ going back to dropping the hold it is handed. ROWS 7-8
are a hold that loses the work or its cause, ROW 9 the workflow listing, and ROW 10 cuts the other
way: an empty diff git answered with exit 0 read as a refusal.
"""

TEST = "tests/test_a_diff_git_refuses_is_never_read_as_the_change.py"

MACHINE = "beeverforge/orchestrator/machine.py"

_ANSWERED = "        if rc == 0:\n            return diff, None\n"
_ONE = ("        diff, unread = self._the_change_or_a_hold(ticket, owner, ws, base, branch, result)\n"
        "        if unread is not None:\n            return unread\n")

MUTATIONS = [
    ("THE DEFECT ITSELF: git's error text is handed on as the change", MACHINE,
     _ANSWERED, "        if True:\n            return diff, None\n"),

    ("the read after the gates goes on with no diff", MACHINE,
     "            if unread is not None:\n                return unread\n"
     "            # AN EMPTY DIFF IS AN ANSWER",
     "            # AN EMPTY DIFF IS AN ANSWER"),

    ("the read after a suppression repair goes on with no diff", MACHINE,
     "                if unread is not None:\n                    return unread\n"
     "                _what_the_diff_holds(result, diff)\n"
     "            if result.added_suppressions:",
     "                _what_the_diff_holds(result, diff)\n"
     "            if result.added_suppressions:"),

    ("the read after a review repair goes on with no diff", MACHINE,
     "                    if unread is not None:\n                        return unread\n"
     "                    _what_the_diff_holds(result, diff)\n",
     "                    _what_the_diff_holds(result, diff)\n"),

    ("the read after a proof repair goes on with no diff", MACHINE,
     _ONE + "        _what_the_diff_holds(result, diff)\n",
     _ONE.split("        if unread")[0] + "        _what_the_diff_holds(result, diff)\n"),

    ("a reading left out is read again on no diff", MACHINE,
     _ONE + "        return self._read_again(ticket, owner, ws, branch, result, diff,\n"
     "                                \"a reading it left out",
     _ONE.split("        if unread")[0]
     + "        return self._read_again(ticket, owner, ws, branch, result, diff,\n"
     "                                \"a reading it left out"),

    ("the hold keeps nothing of the work, so a Resume starts from the base", MACHINE,
     "        handle = self._preserve_for_hold(ticket, ws, None)\n"
     "        where = _where_the_work_is(",
     "        handle, self._preserve_outcome, self._preserve_refusal = None, \"pushed\", \"\"\n"
     "        where = _where_the_work_is("),

    ("the hold declares no cause, so git's words are classified as prose", MACHINE,
     "            validations=result.validations, review=result.review, hold_cause=ENVIRONMENT)\n",
     "            validations=result.validations, review=result.review)\n"),

    ("the hold drops the review the repair was made for", MACHINE,
     "            validations=result.validations, review=result.review, hold_cause=ENVIRONMENT)\n",
     "            validations=result.validations, hold_cause=ENVIRONMENT)\n"),

    ("a hold is not charged for what the run had spent", MACHINE,
     "        return self._charged(  # the spend before the park\n            RunResult(",
     "        return (  # the spend before the park\n            RunResult("),

    ("the workflow listing reads git's refusal as a file name again", MACHINE,
     "        if rc != 0:\n            # GIT'S WORDS ARE NOT A LIST OF FILES",
     "        if False:\n            # GIT'S WORDS ARE NOT A LIST OF FILES"),

    ("THE REVERSE CUT: an empty diff git answered with exit 0 is read as a refusal", MACHINE,
     _ANSWERED, "        if rc == 0 and diff.strip():\n            return diff, None\n"),
]
