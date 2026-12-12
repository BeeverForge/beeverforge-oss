# ruff: noqa: E501
"""Every reader of the start check asks which verdicts are conclusive, and reads the answer.

Run:  .venv/bin/python tools/mutate.py tools/mutations/every_reader_of_the_start_check_asks_what_it_judged.py

Rows 1 to 7 plant, in the production code, each way a reader can ignore the set: the queue request
and the board read stop asking for it, each of them asks and never reads it, the Tech Lead's pack
is rendered without it, and the pack and the watch stop asking the seam that hands it through.
Rows 8 to 11 cut the guard itself, which its own planted readers then catch: it stops asking for
the set, accepts a set nobody reads, stops looking at what says "ready", and stops holding the
readers of the blocked cards.
"""

TEST = "tests/test_every_reader_of_the_start_check_asks_what_it_judged.py"

CATALOG = "beeverforge/actions/catalog.py"
VIEW = "beeverforge/product/board_view.py"
CONVERSATION = "beeverforge/techlead/conversation.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("the queue request does not ask what the check judged", CATALOG,
     "                                   siblings=[*self.todo(), card], judged=judged)",
     "                                   siblings=[*self.todo(), card])"),

    ("the queue request asks what the check judged and never reads it", CATALOG,
     "        if not asked or ref not in found or ref not in judged:",
     "        if not asked or ref not in found:"),

    ("the board read does not ask what the check judged", VIEW,
     "                                  siblings=[*todo, *cards], judged=judged)",
     "                                  siblings=[*todo, *cards])"),

    ("the board read asks what the check judged and never reads it", VIEW,
     "    unjudged = sorted(set(verdicts) - judged)\n    if unjudged:\n"
     "        gaps.append(f\"{len(unjudged)} backlog card(s) were not checked: the project's checks \"\n"
     "                    f\"could not be read\")\n"
     "    verdicts = {ref: verdict for ref, verdict in verdicts.items() if ref in judged}\n",
     ""),

    ("the pack is rendered without what the check judged", CONVERSATION,
     "        sees = {\"queue.md\": sight.render_queue(cards, verdicts, why=why, verdict_asked=asked,\n"
     "                                               judged=judged),",
     "        sees = {\"queue.md\": sight.render_queue(cards, verdicts, why=why, verdict_asked=asked),"),

    ("the pack does not ask which cards the check judged", CONVERSATION,
     "                                          language=language, judged=judged) if cards else []",
     "                                          language=language) if cards else []"),

    ("the watch does not ask which cards the check judged", ACTIVITIES,
     "                                      language=str(getattr(project, \"language\", \"\") or \"\"),\n"
     "                                      judged=judged)\n",
     "                                      language=str(getattr(project, \"language\", \"\") or \"\"))\n"),

    ("the guard does not ask a reader for the set", TEST,
     "    if handed is None:\n        return [f\"{where} is called without `{THE_SET}=`\"]\n", ""),

    ("the guard accepts a set nobody reads", TEST,
     "    return [] if read else [f\"{where} is handed `{handed.id}`, which is never read after it\"]",
     "    return []"),

    ("the guard does not look at what says ready of every card not blocked", TEST,
     "HELD = (*CHECKS, SAYS_READY)",
     "HELD = CHECKS"),

    ("the guard does not hold the readers of the blocked cards", TEST,
     "CHECKS, SAYS_READY = (\"judge\", \"queue_not_ready\"), \"render_queue\"",
     "CHECKS, SAYS_READY = (\"judge\",), \"render_queue\""),
]
