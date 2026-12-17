"""A short Portuguese command is answered in Portuguese, and a message whose words do not say is
answered in its person's language before the project's.

THE CHECK: the reader's claimed words and Portuguese's article before a card (`spoken._articles`),
and `language.of_the_turn` reading the person's other conversations (`transcript.said_by`) before
the project's language.
"""

TEST = "tests/test_a_short_portuguese_command_is_answered_in_portuguese.py"
SPOKEN = "beeverforge/language/spoken.py"
LANGUAGE = "beeverforge/product/language.py"
TRANSCRIPT = "beeverforge/memory/transcript.py"

MUTATIONS = [
    ("the article before a card is no evidence", SPOKEN,
     "    score[\"pt\"] += _articles(text) + len(_THE_HEAD.findall(text.strip()))\n",
     "    score[\"pt\"] += len(_THE_HEAD.findall(text.strip()))\n"),
    ("an article after a card counts too", SPOKEN,
     "               if not text[:m.start()].rstrip()[-1:].isdigit())\n",
     "               if True)\n"),
    ("the words of a short Portuguese command are not claimed", SPOKEN,
     "        faz fim põe pôr começa comece começar aprova aprove aprovar primeiro\n",
     "        põe pôr\n"),
    ("the words of a short English command are not claimed", SPOKEN,
     "        i've put first after before approve wait drop end last next\"\"\".split()),\n",
     "        i've\"\"\".split()),\n"),
    ("the person's other conversations are never read", LANGUAGE,
     "    if not any(spoken.read(said) for said in earlier):\n",
     "    if False:\n"),
    ("anybody's words are taken for the person's", TRANSCRIPT,
     "            and str((r.get(\"extra\") or {}).get(\"actor\", \"\")) == actor\n",
     "            and True\n"),
    ("the oldest words the person wrote decide", TRANSCRIPT,
     "    mine.sort(key=lambda r: str(r.get(\"ts\", \"\")), reverse=True)\n",
     "    mine.sort(key=lambda r: str(r.get(\"ts\", \"\")))\n"),
]
