"""What holds a merge is said as what holds it, proven by breaking it — the why counts the criteria
as the pull request's comment does and names the one a person verifies by hand, never the policy.

THE CLAIMS, each held by `tests/test_the_why_of_a_merge_held_by_hand_counts_the_criteria.py`.
"""

TEST = "tests/test_the_why_of_a_merge_held_by_hand_counts_the_criteria.py"

COMMENTS = "beeverforge/techlead/comments.py"
VERDICT = "beeverforge/review/verdict.py"

MUTATIONS = [
    ("a criterion by hand is not looked for: the policy is said",
     COMMENTS,
     "    by_hand = tally.get(\"by_hand_at\") or []\n",
     "    by_hand = []\n"),

    ("the criteria are not counted",
     COMMENTS,
     "        return words[\"by_hand_many\" if head else \"by_hand_one\"].format(\n"
     "            passed=tally[\"passed\"], total=total, numbers=numbers)",
     "        return words[\"by_hand_many\" if head else \"by_hand_one\"].format(\n"
     "            passed=total, total=total, numbers=numbers)"),

    ("several criteria by hand are said as one",
     COMMENTS,
     "        return words[\"by_hand_many\" if head else \"by_hand_one\"].format(",
     "        return words[\"by_hand_one\"].format("),

    ("the number of the criterion is not named",
     VERDICT,
     "            by_hand_at.append(at)\n",
     "            by_hand_at.append(1)\n"),

    ("a criterion by hand is said before a failed one",
     COMMENTS,
     "    if total and tally[\"failed\"]:\n        return words[\"rejected\"]",
     "    if total and tally[\"failed\"] and not tally.get(\"by_hand_at\"):\n"
     "        return words[\"rejected\"]"),

    ("the Portuguese says the English",
     COMMENTS,
     "\"by_hand_one\": (\"{passed} de {total} critérios passaram; o critério {numbers} espera",
     "\"by_hand_one\": (\"{passed} of {total} criteria passed; criterion {numbers} waits"),
]
