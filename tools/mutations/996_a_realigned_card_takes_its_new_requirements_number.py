"""An open card realigned to another requirement gets its `REQ-NNNN` title prefix changed
(#996).

Run:  .venv/bin/python tools/mutate.py tools/mutations/996_a_realigned_card_takes_its_new_requirements_number.py

The claims:

  · an open card whose title starts `REQ-NNNN` is renamed to the requirement it is realigned to,
    the rest of the title untouched, the number zero-padded to four digits;
  · the note says it once, naming the old number then the new one, in both languages, and asks
    nothing about it; a question the model asked about the title is left out once renamed, and
    named in the log, while a question that cites the old number about the content still reaches
    the card;
  · a closed card keeps its title and the note says nothing of one; a title without the prefix is
    left as it is; a tracker that cannot rename, or fails to, leaves the card as it is and the note
    claims no rename.
"""

TEST = ("tests/test_an_open_card_realigned_to_the_requirement_that_replaced_its_own_follows_its_"
        "number.py")

MOD = "beeverforge/product/module.py"
VOICE = "beeverforge/product/voice.py"

MUTATIONS = [
    ("the questions about the old title are asked anyway", MOD,
     "            answer[\"questions\"] = kept\n",
     "            pass\n"),

    ("a question citing the old number is dropped though it is not about the title", MOD,
     "                about_the_title = old.search(str(q)) and _TITLE_WORDS.search(str(q))\n",
     "                about_the_title = old.search(str(q))\n"),

    ("a question asked in Portuguese about the title is not recognised", MOD,
     '_TITLE_WORDS = re.compile(r"(?i)\\b(?:titles?|titled|t[ií]tulos?)\\b")',
     '_TITLE_WORDS = re.compile(r"(?i)\\b(?:titles?|titled)\\b")'),

    ("a question left out for the rename leaves no trace in the log", MOD,
     "            if moot:\n                log.info(",
     "            if False:\n                log.info("),

    ("a question about the title is dropped though the rename did not happen", MOD,
     "        if retitled[0]:\n            # The prompt shows",
     "        if True:\n            # The prompt shows"),

    ("the realignment never renames the card (the defect)", MOD,
     "        retitled = self._follow_the_requirement(tracker, card, requirement)\n",
     "        retitled = (\"\", \"\")\n"),

    ("the title is looked for anywhere but at its start", MOD,
     '_TITLE_PREFIX_RE = re.compile(r"^\\s*(REQ-\\d+)(?=\\s*[:—–-])")',
     '_TITLE_PREFIX_RE = re.compile(r"^\\s*(REQ-9999)(?=\\s*[:—–-])")'),

    ("a closed card is renamed too", MOD,
     '        if (card.state == "closed" or not found or rename is None',
     '        if (not found or rename is None'),

    ("a title with no prefix is renamed anyway", MOD,
     '        if (card.state == "closed" or not found or rename is None',
     '        if (card.state == "closed" or rename is None'),

    ("a card already on the new number is renamed and reported", MOD,
     "                or int(found[1][4:]) == requirement):",
     "                or False):"),

    ("the number is compared as text, so REQ-4 is not REQ-0004", MOD,
     "                or int(found[1][4:]) == requirement):",
     "                or found[1] == new):"),

    # a tracker with no `update_title` called anyway raises a TypeError the `except` below turns
    # into the same "nothing changed": the two guards are one behaviour, so no row cuts the first

    ("the new number is not padded to four digits", MOD,
     '        new = f"REQ-{requirement:04d}"',
     '        new = f"REQ-{requirement}"'),

    ("the rename drops the rest of the title", MOD,
     "card.title[:found.start(1)] + new + card.title[found.end(1):])",
     "card.title[:found.start(1)] + new)"),

    ("a rename that fails is still reported as done", MOD,
     '                        card.number, exc, found[1])\n            return "", ""\n',
     '                        card.number, exc, found[1])\n'),

    ("the note says the old and the new number the wrong way round", MOD,
     "        return found[1], new\n",
     "        return new, found[1]\n"),

    ("the note is not told the title changed", MOD,
     "agent_name=self._name(), retitled=retitled,",
     "agent_name=self._name(),"),

    ("the note never says the title changed", VOICE,
     "    if retitled[0]:\n        note += _pick(_ALIGN_RETITLED, language)",
     "    if False:\n        note += _pick(_ALIGN_RETITLED, language)"),

    ("the English sentence loses the new number", VOICE,
     '" I changed {old} to {new} in the title, the requirement the card now carries out.",',
     '" I changed {old} in the title, the requirement the card now carries out.",'),

    ("the Portuguese sentence loses the new number", VOICE,
     '" Troquei no título {old} por {new}, o requisito que o cartão agora executa.",',
     '" Troquei no título {old}, o requisito que o cartão agora executa.",'),

    ("the sentence asks the person about the title", VOICE,
     '" I changed {old} to {new} in the title, the requirement the card now carries out.",',
     '" I changed {old} to {new} in the title, the requirement the card now carries out. OK?",'),
]
