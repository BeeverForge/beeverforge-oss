"""What a person reads about a notice to the operators follows the language of their own message,
not the project's: the Tech Lead's answer to a comment hands the comment's language down to the
notice.

THE CHECK: `conversation.tell_the_operators` and the comment's call of `conversation.answer`.
"""

TEST = "tests/test_a_person_reads_each_platform_line_once_in_their_language.py"
CONVERSATION = "beeverforge/techlead/conversation.py"
COMMENTS = "beeverforge/techlead/comments.py"

MUTATIONS = [
    ("the notice is told in the project's language", CONVERSATION,
     "    # card are the asker's; the project's is only what nobody said\n"
     "    language = language or getattr(project, \"language\", None)\n",
     "    # card are the asker's; the project's is only what nobody said\n"
     "    language = getattr(project, \"language\", None)\n"),
    ("the answer does not hand its language to the notice", CONVERSATION,
     "    text, told = tell_the_operators(project, text, question=question, thread=thread,\n"
     "                                    language=language)\n",
     "    text, told = tell_the_operators(project, text, question=question, thread=thread)\n"),
    ("the comment's answer does not say the comment's language", COMMENTS,
     "        given = ask(project, prompt, can=can, in_its_own_room=True,\n"
     "                    about_card=_ABOUT.get(), language=language or None)\n",
     "        given = ask(project, prompt, can=can, in_its_own_room=True,\n"
     "                    about_card=_ABOUT.get())\n"),
    ("the answer drops the language before it reaches its own room", CONVERSATION,
     "        return _answer(project, question, cap=cap, can=tuple(can), thread=thread,\n"
     "                       about_card=about_card, language=language)\n"
     "    with _ANSWER_SEM:\n",
     "        return _answer(project, question, cap=cap, can=tuple(can), thread=thread,\n"
     "                       about_card=about_card)\n"
     "    with _ANSWER_SEM:\n"),
]
