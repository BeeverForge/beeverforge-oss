"""Proven by breaking it — a criterion the review reads as not met gets one builder pass in
advisory mode too (#1300).

  1. In advisory mode a review with a failed acceptance criterion runs one builder pass carrying
     the reviewer's finding, then re-runs the gates and re-reviews; a review that satisfies it
     opens the pull request as an advisory comment.
  2. Advisory review keeps its meaning for findings that are not criteria: a rejected review with
     no failed criterion still triggers no repair pass.
  3. What is still not met after the bounded pass opens for the Tech Lead's pass, not a merge;
     the pass is still bounded by `review_repair_max_attempts`.
"""

TEST = "tests/test_a_criterion_read_as_not_met_gets_a_pass.py"

MACHINE = "beeverforge/orchestrator/machine.py"
SETTLES = "beeverforge/review/settles.py"

MUTATIONS = [
    ("an advisory criterion read as not met is not repaired", MACHINE,
     "    if _failed_criteria(review):\n        return True\n",
     "    if not advisory and _failed_criteria(review):\n        return True\n"),
    ("advisory repairs any rejection, not only a failed criterion", MACHINE,
     "    if advisory:\n        return False\n",
     '    if advisory:\n        return review.decision == "rejected"\n'),
    ("the builder brief leaves out the criterion not met", MACHINE,
     "    for c in _failed_criteria(review):\n",
     "    for c in ():\n"),
    ("one advisory criterion gets more than one builder pass", MACHINE,
     "                    and rev_attempts < self.manifest.review_repair_max_attempts\n",
     "                    and rev_attempts <= self.manifest.review_repair_max_attempts\n"),
    ("what is still unmet after the pass is not offered to the Tech Lead", SETTLES,
     '    if any(c.settled_by != "pass" for c in failed):\n        return None\n',
     "    if any(True for _ in failed):\n        return None\n"),
]
