"""The card of 2026-12-12, proven by breaking it — the Tech Lead's reply to a comment on a held card
says what holds it, who releases it and with which words, and whether it frees itself.

THE CLAIMS, each held by `tests/test_a_reply_on_a_held_card_says_what_holds_it.py`.
"""

TEST = "tests/test_a_reply_on_a_held_card_says_what_holds_it.py"

COMMENTS = "beeverforge/techlead/comments.py"

MUTATIONS = [
    ("the fixed sentence is said again", COMMENTS,
     "    return Reply(f\"{read} {held}\", \"held\")\n",
     "    return Reply(\"the job reads your comment when it is answered\", \"held\")\n"),

    ("the gate is never read", COMMENTS,
     "        gate = world.gate_of(pending.card)\n", "        gate = None\n"),

    ("the review's reason is not said", COMMENTS,
     "                                     why=_the_reviews_reason(gate.get(\"review\"), words))",
     "                                     why=words[\"review_merge\"])"),

    ("a person is asked to merge what the factory merges by itself", COMMENTS,
     "    if str(gate.get(\"state\") or \"\") == \"merging\" or (",
     "    if False and (str(gate.get(\"state\") or \"\") == \"merging\") or False and ("),

    ("the merge's words are not said", COMMENTS,
     "        return \" \".join((held, words[\"who_merge\"].format(ref=ref), words[\"frees_not\"]))",
     "        return \" \".join((held, words[\"frees_not\"]))"),

    ("the question the job asked is not said", COMMENTS,
     "                                                  question=str(asked.get(\"question\") or note)),",
     "                                                  question=note),"),

    ("a usage limit is not said to free itself", COMMENTS,
     "                         words[\"who_rate_limit\"].format(ref=ref), words[\"frees_rate_limit\"]))",
     "                         words[\"who_rate_limit\"].format(ref=ref), words[\"frees_not\"]))"),

    ("a stopped job's note is not said", COMMENTS,
     "        card=shown, why=note or (said_waiting_on(waiting_on, language) if waiting_on else \"-\")),",
     "        card=shown, why=(said_waiting_on(waiting_on, language) if waiting_on else \"-\")),"),

    ("a gate that could not be read says nothing of the words", COMMENTS,
     "                         words[\"who_merge\"].format(ref=ref) if \"merge\" in waiting_on\n",
     "                         \"\" if \"merge\" in waiting_on\n"),
]
