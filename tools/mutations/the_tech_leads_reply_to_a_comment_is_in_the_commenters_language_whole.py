"""The Tech Lead's reply to a comment is in the commenter's language and the project's variant,
every sentence of it: the acts done on the comment speak it, and what a held job waits on is said
in it."""

TEST = "tests/test_the_tech_leads_reply_to_a_comment_is_in_the_commenters_language_whole.py"
COMMENTS = "beeverforge/techlead/comments.py"
STATE = "beeverforge/runtime/card_state.py"

MUTATIONS = [
    ("a comment in the project's language is answered in the reader's variant, not the project's",
     COMMENTS,
     "    return declared if same and \"-\" in declared else found\n",
     "    return found\n"),
    ("the queue asked on the comment answers in the project's language", COMMENTS,
     "                                      language=language)\n"
     "            return await techlead_asks.ask_queue(world, card, by=by)\n",
     "                                      language=\"\")\n"
     "            return await techlead_asks.ask_queue(world, card, by=by)\n"),
    ("the change sent back on the comment answers in the project's language", COMMENTS,
     "        return ProductModule(spoken, via=\"card\")\n",
     "        return ProductModule(project, via=\"card\")\n"),
    ("a held job's wait is said in English inside the reply", COMMENTS,
     "                                                on=said_waiting_on(waiting_on, language)),\n",
     "                                                on=waiting_on or \"a person\"),\n"),
    ("a card's state says its wait in English", STATE,
     "                                    on=said_waiting_on(state.waiting_on, language))",
     "                                    on=state.waiting_on or \"a person\")"),
    ("a wait nobody has a sentence for is said as a person", STATE,
     "    return _pick(_WAITS_SAID, language).get(kind, phrase) if kind else phrase\n",
     "    return _pick(_WAITS_SAID, language).get(kind or \"person\", phrase)\n"),
]
