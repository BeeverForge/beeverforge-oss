"""Every sentence a person reads is in the conversation's language (a sandbox check of 2026-12-13).

Each cut puts back one way a reason, an answer or an announcement in the project's language reached
somebody who was speaking another, or lets the record follow the person.
"""

TEST = "tests/test_every_sentence_a_person_reads_is_in_the_conversations_language.py"
ACTS = "beeverforge/runtime/temporal/activities.py"
CONFIRM = "beeverforge/product/confirm.py"
EVENTS = "beeverforge/product/events.py"
LANGUAGE = "beeverforge/product/language.py"
SESSIONS = "beeverforge/product/action_sessions.py"
SHARED = "beeverforge/product/shared_files.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("THE DEFECT: the breakdown's worker composes its reasons in the project's language", ACTS,
     "    return speaking_in(project, spoken), inp.model_copy(update={\"language\": spoken or \"\"})\n",
     "    return project, inp\n"),

    ("a breakdown whose starter named no language speaks the project's", ACTS,
     "    spoken = inp.language or (await asyncio.to_thread(of_the_conversation, project,\n"
     "                                                      inp.conversation)\n"
     "                              if inp.conversation else \"\")\n",
     "    spoken = inp.language\n"),

    ("the note on a reused card follows the person instead of the record",
     "beeverforge/product/module.py",
     "                _pick(_ALSO_SERVES, recorded(self.project)).format(\n",
     "                _pick(_ALSO_SERVES, self.project.language).format(\n"),

    ("a click is answered in the project's language", CONFIRM,
     "    project, module = held_where(project, conversation_of(key, entry, person=user), module)\n",
     ""),

    ("the click's own recorded word makes an English conversation Portuguese", LANGUAGE,
     "        return ([t for t in said if t.strip() != CLICKED_YES] or said)[:_EARLIER]\n",
     "        return said[:_EARLIER]\n"),

    ("the module keeps the project's language while the click speaks the conversation's", LANGUAGE,
     "            module.project = seen\n",
     "            pass\n"),

    ("an event is told in the project's language", EVENTS,
     "    return of_the_conversation(project, conversation or room_of(project)) or None\n",
     "    return project.language\n"),

    ("an event reads the room's language for a private conversation", EVENTS,
     "    return conversation, say(language_of(project, conversation))\n",
     "    return conversation, say(language_of(project, \"elsewhere\"))\n"),

    ("a delivery is announced in the project's language", "beeverforge/lifecycle/loops.py",
     "                language = events.language_of(project, where)\n",
     "                language = project.language\n"),

    ("the reminder of a question is in the project's language", ACTS,
     "                      agent_name=name, language=events.language_of(\n"
     "                          project, str((loop.context or {}).get(\"conversation\") or \"\"))))]\n",
     "                      agent_name=name, language=project.language))]\n"),

    ("the invitation after a deploy is in the project's language", ACTS,
     "                                       language=events.language_of(project))\n"
     "        _product_post(",
     "                                       language=project.language)\n"
     "        _product_post("),

    ("a needs-action conversation is closed in the caller's language", SESSIONS,
     "    return language if language and spoken == recorded(project) else (spoken or language)\n",
     "    return language\n"),

    ("the Tech Lead answers the product owner in the project's language", SHARED,
     "                                   language=str(language or \"\")))\n",
     "                                   ))\n"),

    ("the Tech Lead's world ignores the asker's language", CATALOG,
     "        self.language = str(language or \"\") or self.records\n",
     "        self.language = self.records\n"),

    ("the start door's reason is quoted to somebody who reads another language", CATALOG,
     '                        reason=(answer.said if self.language == self.records\n                                else ready.said_in(self.proj, ref, answer, self.language)),\n',
     '                        reason=answer.said,\n'),

    ("a refused move is said with the action's English inside", CATALOG,
     "        if out.ok or self.language.partition(\"-\")[0] == \"en\":\n",
     "        if True:\n"),

    ("a Tech Lead that could not be asked is said in English", SHARED,
     "        return Written(ok=False, why=write_why(\"unasked\", language=language))\n",
     "        return Written(ok=False, why=\"the Tech Lead could not be asked just now\")\n"),

    ("a card that could not be read is said in English", SHARED,
     "write_why(\"unread\", card=ref, language=language))",
     "f\"{ref} could not be read just now\")"),

    ("a card that could not be written is said in English", SHARED,
     "write_why(\"unwritten\", card=ref, language=language))",
     "f\"{ref} could not be written just now\")"),

    ("where a question was settled is said in English", SESSIONS,
     "    return settled_where(str(item.about.get(\"settled_where\") or \"conversation\"), "
     "language=language)\n",
     "    return settled_where(str(item.about.get(\"settled_where\") or \"conversation\"), "
     "language=\"en\")\n"),

    ("an answer with nowhere to go is refused in English", SESSIONS,
     "        return Given(False, detail=tl_answer_said(\"no_session\", language=language))\n",
     "        return Given(False, detail=\"there is no conversation for this answer, and it is "
     "lost.\")\n"),
]
