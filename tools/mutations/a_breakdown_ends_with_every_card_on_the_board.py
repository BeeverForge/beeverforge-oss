"""A requirement's breakdown can be finished, and a card waits for a card, never for a title —
proven by breaking it.

THE CLAIMS, each held by `tests/test_a_breakdown_ends_with_every_card_on_the_board.py`:

  1. a draft is not refused for the name it gives a known proof, nor for a card a criterion needs
     and it did not list — and words that name no proof are still none;
  2. a part with no card is a wait every reader sees, until a person decides otherwise;
  3. the next breakdown is told the parts with no card and why each was refused, and the number of
     what it files is written on every card that waited, once, never over a person's decision;
  4. what nobody can place is said as such and never called ready;
  5. the repair of a board writes nothing before it is told to, and guesses nothing.
"""

TEST = "tests/test_a_breakdown_ends_with_every_card_on_the_board.py"

CRITERIA = "beeverforge/contracts/criteria.py"
CARDS = "beeverforge/product/cards.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
AUTHORING = "beeverforge/product/authoring.py"
MODULE = "beeverforge/product/module.py"
ROLE = "beeverforge/product/role.py"
WAITS = "beeverforge/product/unfiled_waits.py"
UNFILED = "beeverforge/product/unfiled.py"
BOARD = "beeverforge/product/board_view.py"
VOICE = "beeverforge/product/voice.py"
MODEL = "beeverforge/product/model.py"

MUTATIONS = [
    # ── 1. a draft is not refused for a word ───────────────────────────────────────────────────
    ("a proof under another name is written as its writer said it", ROLE,
     "                                         else as_a_card_says_it(str(item))) for item in v]",
     "                                         else str(item).strip()) for item in v]"),
    ("a test its writer adds is written as one that is there", CRITERIA,
     "    if proof.kind == TEST and proof.what and _ADDED.match(first):\n",
     "    if False:\n"),
    ("a sentence that holds the word review is a reading", CRITERIA,
     "    r\"|(?:a\\s+)?revis[ãa]o(?:\\s+(?:independente|do\\s+documento))?)$\", re.IGNORECASE)",
     "    r\"|(?:a\\s+)?revis[ãa]o(?:\\s+(?:independente|do\\s+documento))?)\", re.IGNORECASE)"),
    ("a card a criterion needs is left out of what the card waits for", CARDS,
     "    added = [ref_label(n) for n in dict.fromkeys(needed) if n and n.casefold() not in have]\n",
     "    added = []\n"),

    # ── 2. a part with no card is a wait ───────────────────────────────────────────────────────
    ("the title of a part with no card is read by nobody", PARSE,
     "    if title and title not in words and (\n",
     "    if False and (\n"),
    ("a person's decision does not end the wait on a title", PARSE,
     "            decided is None or decided.by in (TECH_LEAD, PRODUCT_OWNER)):\n",
     "            True):\n"),
    ("the section outlives the decision", AUTHORING,
     "    rest = _without_the_waiting(rest)\n", ""),
    ("the waits still in words are lost when one is settled", AUTHORING,
     "    left = [w for w in card.waits_unread if w != words]\n",
     "    left = []\n"),

    # ── 3. the next breakdown ──────────────────────────────────────────────────────────────────
    ("the breakdown is not told what has no card", MODULE,
     "    if missing and _takes(issues_for, \"missing\"):\n",
     "    if False:\n"),
    ("the breakdown is told a part some card carries already", MODULE,
     "    return [found for key, found in out.items() if key not in there\n"
     "            and as_titled(found[0]) not in there]\n",
     "    return list(out.values())\n"),
    ("the cards that wait are given no number", MODULE,
     "        unfiled_waits.settle(module.project, tickets, named,",
     "        (lambda *a, **k: None)(module.project, tickets, named,"),
    ("a front that completes a part nobody listed is believed", MODULE,
     "        if completes and completes not in asked:\n",
     "        if False:\n"),
    ("the title a front was drafted under is forgotten once it is rewritten", MODULE,
     "        for key in {as_titled(title), as_titled(front.title), completes} - {\"\"}:\n",
     "        for key in {completes} - {\"\"}:\n"),
    ("a card decided while the breakdown ran is written over", WAITS,
     "    if title not in card.waits_unread:\n",
     "    if False:\n"),
    ("what the checks found is not kept", MODULE,
     "    return WriteResult(ok=False, refusal=NOT_VALID, notice=told.id, found=str(why),\n",
     "    return WriteResult(ok=False, refusal=NOT_VALID, notice=told.id,\n"),
    ("the requirement does not show what the checks found", UNFILED,
     "            **({\"found\": found} if found else {}),\n", ""),

    # ── 4. nobody calls it ready ───────────────────────────────────────────────────────────────
    # re-pinned: what a card waits for is read by the one reading of whether it can start
    ("the board calls a card waiting on a title ready", "beeverforge/runtime/startable.py",
     "    front = reading_.fronts.get(ref)\n", "    front = None\n"),
    ("a wait in other words is called ready", BOARD,
     "                card[\"ready\"], card[\"reason\"] = None, "
     "\"; \".join(w.said for w in held)\n",
     "                card[\"reason\"] = \"; \".join(w.said for w in held)\n"),
    ("the role does not read which part has no card", ROLE,
     "            if lacks:\n                said.append(\"INCOMPLETE",
     "            if False:\n                said.append(\"INCOMPLETE"),
    ("a card asked for by hand is told its work is in the cards", VOICE,
     "                \"incomplete\" if missing else \"cards\"]\n",
     "                \"cards\"]\n"),

    # ── 5. the repair ──────────────────────────────────────────────────────────────────────────
    ("the dry run writes", WAITS,
     "    if not apply_it:\n        return found\n    if tracker is None:\n",
     "    if tracker is None:\n"),
    ("one of two cards with the title is chosen", WAITS,
     "part.matches if len(part.matches) == 1 else ()\n",
     "part.matches[:1]\n"),
    ("a card closed without delivery is taken as the part", WAITS,
     "        if found is None or withdrawn(found):\n",
     "        if found is None:\n"),
    ("a board that cannot be read is a board where nobody waits", WAITS,
     "        raise NotRepaired(f\"the board could not be read: {error}\")\n",
     "        return []\n"),

    # ── 6. the text a person's decision replaced ───────────────────────────────────────────────
    ("the role is shown the old text beside the decision that replaced it", MODEL,
     "    return (without(body) if _replaced_title(card) else body) or ",
     "    return body or "),
    ("the old text is taken out while the platform's own decision still holds the card", MODEL,
     '    return "" if parsed.waits_decided is None or title in parsed.waits_unread else title\n',
     "    return title\n"),
]
