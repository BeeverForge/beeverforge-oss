"""The time spent in the conversation with the product role is measured (#1017, 2026-12-09).

Each cut breaks one claim `tests/test_the_time_spent_in_the_conversation_is_measured.py` makes
against conversations whose times are written in the test: the two durations on the rows (the
answer's, the person's, the first message's `null`, a person's own previous line), the pause rule
(never a pause, a pause counted as time, the boundary moved, the default and a bad setting), the
periods (the week starting on Sunday, the `until` day left out), the attribution (a room's answers
to nobody, a stopped turn's two lines counted as two answers), unknown rows read as measured zeros,
the reader's access, the CSV's formula guard, the stated rule, and the frames that carry `took_s`.
"""

TEST = "tests/test_the_time_spent_in_the_conversation_is_measured.py"

TRANSCRIPT = "beeverforge/memory/transcript.py"
SPENT = "beeverforge/product/time_spent.py"
ENGINE = "beeverforge/product/engine.py"
CHAT = "beeverforge/api/product_chat.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("an answer's row does not say how long it took",
     TRANSCRIPT,
     "        return {TOOK_MARK: took}\n",
     "        return {}\n"),

    ("a person's line after a person's own line is given a wait, as if the PO had answered",
     TRANSCRIPT,
     "    if previous is None or str(previous[1].get(\"role\", \"\")) != \"agent\":\n",
     "    if previous is None:\n"),

    ("the line before a message is found at or after it, so a retried message waits on itself",
     TRANSCRIPT,
     "        if when is None or when >= said or not str(",
     "        if when is None or when > said or not str("),

    ("the reply is written without the moment of the message it answers, so it has no duration",
     ENGINE,
     # re-pinned 2026-12-11: the line also says what it asks (K2)
     "                      kind=_reply_kind(reply), at=moment.isoformat(), received=received,\n",
     "                      kind=_reply_kind(reply), at=moment.isoformat(), received=\"\",\n"),

    ("a stopped turn's lines are written without the moment of the message they answer",
     ENGINE,
     "                              at=moment.isoformat(), received=received)\n            took.append(",
     "                              at=moment.isoformat(), received=\"\")\n            took.append("),

    ("a gap over the threshold is never a pause",
     SPENT,
     "            if line.seconds > pause_s:\n",
     "            if line.seconds > pause_s * 1e9:\n"),

    ("a gap exactly at the threshold is a pause",
     SPENT,
     "            if line.seconds > pause_s:\n",
     "            if line.seconds >= pause_s:\n"),

    ("a paused message's gap is still counted as the person's time",
     SPENT,
     "            if line.seconds > pause_s:\n                figures[\"paused\"] += 1\n"
     "            else:\n                figures[\"person_time_s\"] += line.seconds\n",
     "            if line.seconds > pause_s:\n                figures[\"paused\"] += 1\n"
     "            figures[\"person_time_s\"] += line.seconds\n"),

    ("a row written before the durations is read as a message measured at zero seconds",
     SPENT,
     "            messages.append(Line(_when(row), who, None, unknown=True))\n",
     "            messages.append(Line(_when(row), who, 0.0))\n"),

    ("the week starts on Sunday",
     SPENT,
     "(day - timedelta(days=day.weekday()) if period == \"week\" else day)",
     "(day - timedelta(days=(day.weekday() + 1) % 7) if period == \"week\" else day)"),

    ("an `until` date leaves its own day out",
     SPENT,
     "        return day + timedelta(days=1) if end else day\n",
     "        return day\n"),

    ("an answer in a room is attributed to nobody, only a private key names its person",
     SPENT,
     "        who = owner.get((ticket, answered)) or person_of(ticket)\n",
     "        who = person_of(ticket)\n"),

    ("a stopped turn's two lines are two answers",
     SPENT,
     "        last[(str(row.get(\"ticket\", \"\")), str(extra[\"in_reply_to\"]))] = row\n",
     "        last[(str(row.get(\"ticket\", \"\")), str(extra[\"in_reply_to\"]) + str(row.get(\"ts\", \"\")))] = row\n"),

    ("the rule says nothing",
     SPENT,
     "                     \"says\": voice.time_rule(minutes=minutes, language=language)},\n",
     "                     \"says\": \"\"},\n"),

    ("no setting means a pause of no minutes",
     SPENT,
     "    if not raw:\n        return DEFAULT_PAUSE_MINUTES\n",
     "    if not raw:\n        return 0\n"),

    ("a setting that is not a positive whole number is taken at its word",
     SPENT,
     "    if minutes < 1:\n",
     "    if minutes < 0:\n"),

    ("a formula in a name is written to the CSV as a formula",
     SPENT,
     "    return \"'\" + text if text[:1] in (\"=\", \"+\", \"-\", \"@\", \"\\t\", \"\\r\", \"\\n\") else text\n",
     "    return text\n"),

    ("a person who is not an admin reads everybody",
     CATALOG,
     "        person=str(person or \"\").strip(), only=None if admin else by.id,\n",
     "        person=str(person or \"\").strip(), only=None,\n"),

    ("the reply frame drops how long the answer took",
     CHAT,
     # re-pinned 2026-12-11: the frame carries what the answer filed after it (K3)
     "                    \"took_s\": _seconds(reply.get(\"took_s\")),\n",
     "                    \"took_s\": None,\n"),

    ("the history's turns drop how long the answer took",
     CHAT,
     "             \"overheard\": not t.addressed, \"took_s\": t.took_s,\n",
     "             \"overheard\": not t.addressed,\n"),

    ("a leading tab or carriage return is written as it is in the export", SPENT,
     '("=", "+", "-", "@", "\\t", "\\r", "\\n")', '("=", "+", "-", "@")'),

    ("the rule says nothing of a wait in a room", "beeverforge/product/voice.py",
     '"nothing. In a room, the time after a reply is counted to whoever writes next."),',
     '"nothing."),'),

    ("the Brazilian rule says nothing of a wait in a room", "beeverforge/product/voice.py",
     '"não é trabalho, e não conta. Numa sala, o tempo depois de uma resposta conta "\n              "para quem escrever a seguir."),',
     '"não é trabalho, e não conta."),'),

    ("the Portuguese rule says nothing of a wait in a room", "beeverforge/product/voice.py",
     '"trabalho, e não conta. Numa sala, o tempo depois de uma resposta conta para "\n              "quem escrever a seguir."),',
     '"trabalho, e não conta."),'),
]
