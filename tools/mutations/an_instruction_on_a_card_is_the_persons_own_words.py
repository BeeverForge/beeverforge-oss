"""An instruction written on a card is the person's own words, and every reader gets them —
proven by breaking it.

THE CLAIMS, each held by `tests/test_an_instruction_on_a_card_is_the_persons_own_words.py`:

  1. **Their own words**: a yes that points at the person's previous message writes that message,
     read from the conversation — theirs, before the one being answered; a pointer to nothing
     writes nothing; a bare yes writes the text they confirmed; line breaks are kept.
  2. **Never empty**: an empty act is said and never staged; the executor and the door each refuse
     an empty instruction, and nothing says it was written.
  3. **Said**: the reply quotes what was written.
  4. **Theirs for every reader**: the door's comment carries the words, and it is read as the
     person's — the next run is handed it (K7).
"""

TEST = "tests/test_an_instruction_on_a_card_is_the_persons_own_words.py"

ENGINE = "beeverforge/product/engine.py"
CONFIRM = "beeverforge/product/confirm.py"
SHARED = "beeverforge/product/shared_files.py"
BOARD = "beeverforge/product/board.py"

MUTATIONS = [
    ("a yes that points back writes the role's rendering", ENGINE,
     '        if waiting.get("kind") == "instruct" and points_at_their_previous_message(text):\n',
     "        if False:\n"),

    ("the previous message may be somebody else's", ENGINE,
     '              and str((r.get("extra") or {}).get("actor") or "") == str(speaker or "")]\n',
     "              ]\n"),

    ("the previous message is the one being answered", ENGINE,
     '    return theirs[-2].text if len(theirs) >= 2 else ""\n',
     '    return theirs[-1].text if theirs else ""\n'),

    ("a pointer to a message that is not there still writes", ENGINE,
     "            if not restated.strip():\n",
     "            if False:\n"),

    ("Portuguese pointing back is not recognised", ENGINE,
     '_POINTS_BACK = re.compile(r"\\b(?:" + "|".join(_THEIR_PREVIOUS_MESSAGE.values()) + r")\\b",\n',
     '_POINTS_BACK = re.compile(r"\\b(?:" + _THEIR_PREVIOUS_MESSAGE["en"] + r")\\b",\n'),

    ("an empty act of the role is left to its prose", ENGINE,
     "        if not words:\n            # AN EMPTY INSTRUCTION IS SAID, never staged",
     "        if False:\n            # AN EMPTY INSTRUCTION IS SAID, never staged"),

    ("what the person's message said is not what is written", CONFIRM,
     '        performed = {**performed, "instruction": restated}\n',
     "        pass\n"),

    ("the executor writes an empty instruction", CONFIRM,
     "    if not text.strip():\n        # NEVER A HEADER WITH NOTHING UNDER IT",
     "    if False:\n        # NEVER A HEADER WITH NOTHING UNDER IT"),

    ("the reply does not say what was written", CONFIRM,
     "    return instruction_written(card=card, written=True, queued=queued.ok, first=text,\n",
     '    return instruction_written(card=card, written=True, queued=queued.ok, first="",\n'),

    ("the door writes an empty instruction", SHARED,
     "    if not words:\n"
     "        return Written(ok=False, why=write_why(\"empty\", language=getattr(\n"
     "            project, \"language\", None)))\n",
     ""),

    ("the person's line breaks are flattened", SHARED,
     '    words = "\\n".join(line.rstrip() for line in str(text or "").strip().splitlines()).strip()\n',
     '    words = " ".join(str(text or "").split())\n'),

    ("the comment is a header with nothing under it", SHARED,
     '    note = instruction_note(who=by, words=words, language=getattr(project, "language", None))\n',
     '    note = instruction_note(who=by, language=getattr(project, "language", None))\n'),

    ("the person's instruction is not read as theirs", BOARD,
     "        theirs = instruction_said_by(body)\n",
     "        theirs = None\n"),
]
