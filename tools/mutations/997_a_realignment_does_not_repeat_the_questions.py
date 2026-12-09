"""A realignment posts only the questions the card does not already carry (#997).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/997_a_realignment_does_not_repeat_the_questions.py

The claims:

  · `align_card` reads the card's earlier comments and the open-questions section the NEW body still carries, and
    hands both to the note as what is already written;
  · a question one of those texts already says as a `- ` line is not listed again, whether it
    differs in case, in spacing, or in a closing stop, question mark or other stop;
  · the questions that are new are listed; with none earlier the note is as it was;
  · the note says how many earlier questions are still open, above, in the singular and the plural,
    and says nothing when there are none.
"""

TEST = "tests/test_a_realignment_does_not_repeat_the_questions_already_on_the_card.py"

MOD = "beeverforge/product/module.py"
VOICE = "beeverforge/product/voice.py"

MUTATIONS = [
    ("the realignment does not read the card's earlier comments (the defect)", MOD,
     "            earlier = [c.body for c in thread]",
     "            earlier = []"),

    ("the note is not told what is written", MOD,
     "                agent_name=self._name(), retitled=retitled,\n"
     "                written=(*earlier, _section_of(body, \"Open questions\"))))",
     "                agent_name=self._name(), retitled=retitled))"),

    ("the section the new body no longer has is counted as written (the vanished question)", MOD,
     "written=(*earlier, _section_of(body, \"Open questions\"))))",
     "written=(*earlier, _section_of(card.body or \"\", \"Open questions\"))))"),

    ("a thread answered with None is read as an empty one, silently", MOD,
     "            thread = tracker.comments(f\"#{number}\")\n"
     "            if thread is None:\n"
     "                raise RuntimeError(\"the tracker answered None: the thread could not be read\")\n",
     "            thread = tracker.comments(f\"#{number}\") or []\n"),

    ("a * bullet is not read as a question already written", VOICE,
     '_BULLETS = ("- ", "* ", "• ")', '_BULLETS = ("- ", "• ")'),

    ("a • bullet is not read as a question already written", VOICE,
     '_BULLETS = ("- ", "* ", "• ")', '_BULLETS = ("- ", "* ")'),

    ("a thread that cannot be read stops the realignment from posting", MOD,
     "        except Exception as exc:  # noqa: BLE001 — an unread thread repeats, it never blocks",
     "        except ZeroDivisionError as exc:  # noqa: BLE001"),

    ("a question's case makes it another question", VOICE,
     '    return " ".join(text.casefold().split()).rstrip(" .?!:;")',
     '    return " ".join(text.split()).rstrip(" .?!:;")'),

    ("a question's spacing makes it another question", VOICE,
     '    return " ".join(text.casefold().split()).rstrip(" .?!:;")',
     '    return text.casefold().rstrip(" .?!:;")'),

    ("a question's closing stop makes it another question", VOICE,
     '    return " ".join(text.casefold().split()).rstrip(" .?!:;")',
     '    return " ".join(text.casefold().split())'),

    ("only a closing question mark is ignored, not other stops", VOICE,
     '    return " ".join(text.casefold().split()).rstrip(" .?!:;")',
     '    return " ".join(text.casefold().split()).rstrip(" ?")'),

    ("an earlier line without its bullet is read as a question", VOICE,
     "if line.startswith(_BULLETS)}",
     "}"),

    ("an earlier question is compared with its bullet on", VOICE,
     "    known = {_same_question(line[2:]) for text in written",
     "    known = {_same_question(line) for text in written"),

    ("every question is listed again, earlier or not", VOICE,
     "    new = [q for q in questions if _same_question(q) not in known]",
     "    new = list(questions)"),

    ("every question is dropped, new ones too", VOICE,
     "    new = [q for q in questions if _same_question(q) not in known]",
     "    new = [q for q in questions if _same_question(q) in known]"),

    ("the note never says how many questions are still open", VOICE,
     "    if open_above:\n        note += _pick(_STILL_OPEN_ABOVE",
     "    if False:\n        note += _pick(_STILL_OPEN_ABOVE"),

    ("the count of questions still open counts the new ones", VOICE,
     "    open_above = len(questions) - len(new)",
     "    open_above = len(questions)"),

    ("one earlier question is said in the plural", VOICE,
     "[open_above == 1].format(n=open_above)",
     "[False].format(n=open_above)"),

    ("two earlier questions are said in the singular", VOICE,
     "[open_above == 1].format(n=open_above)",
     "[True].format(n=open_above)"),

    ("the English count loses 'above'", VOICE,
     '"\\n\\n{n} earlier questions are still open, above.",',
     '"\\n\\n{n} earlier questions are still open.",'),
]
