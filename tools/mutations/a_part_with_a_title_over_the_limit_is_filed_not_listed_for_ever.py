"""A part with a title over the limit is filed, cut, with its whole title on it — proven by breaking
it.

THE CLAIMS, each held by
`tests/test_a_part_with_a_title_over_the_limit_is_filed_not_listed_for_ever.py` and
`tests/test_a_break_down_never_drops_a_card_over_its_title.py`:

  1. the cut fits the limit and falls at a word;
  2. a title the writer could not make fit is cut, whichever way the writer failed, and filed;
  3. the whole title is the first thing on the card;
  4. everything that asks which card carries a part by its title finds it by the whole one.
"""

TEST = "tests/test_a_part_with_a_title_over_the_limit_is_filed_not_listed_for_ever.py"
#: the rows about the card loop are held by the break-down's own test
LOOP = "tests/test_a_break_down_never_drops_a_card_over_its_title.py"

CARDS = "beeverforge/product/cards.py"
AUTHORING = "beeverforge/product/authoring.py"
WAITS = "beeverforge/product/unfiled_waits.py"
LACKING = "beeverforge/product/lacking.py"
BLOCKERS = "beeverforge/product/blockers.py"

MUTATIONS = [
    # ── 1. the cut ─────────────────────────────────────────────────────────────────────────────
    ("the cut leaves no room for its ellipsis", CARDS,
     "    room = limit - len(_ELLIPSIS)\n",
     "    room = limit\n"),
    ("a title is never cut", CARDS,
     "    if len(whole) <= limit:\n        return whole\n    room",
     "    if True:\n        return whole\n    room"),
    ("the cut falls inside a word", CARDS,
     "        if len(following) > room:\n            break\n        kept = following\n",
     "        kept = following\n"),

    # ── 2. the card is filed whichever way the writer failed ───────────────────────────────────
    ("a writer that kept it too long stops the card", CARDS,
     "        if exhausted and over_the_limit and not cut:\n",
     "        if False and exhausted and over_the_limit and not cut:\n", LOOP),
    ("a title over the limit beside another gap is refused for its length", CARDS,
     "        if exhausted and over_the_limit and not cut:\n",
     "        if exhausted and over_the_limit and only_length and not cut:\n", LOOP),
    ("a writer that answered nothing stops the card", CARDS,
     "            if over_the_limit and not cut:\n"
     "                cut, fields = True, _title_shortened(fields, project_name)\n"
     "                continue\n            break\n",
     "            break\n", LOOP),
    ("the whole title is lost in the cut", CARDS,
     "    return {**fields, \"title\": shortened(whole), \"title_whole\": whole}\n",
     "    return {**fields, \"title\": shortened(whole)}\n", LOOP),

    # ── 3. the whole title is on the card ──────────────────────────────────────────────────────
    ("the card does not say its whole title", AUTHORING,
     "             *([whole_title_section(draft.title_whole, TITLE_LIMIT)]\n"
     "               if getattr(draft, \"title_whole\", \"\") else []),\n",
     ""),

    # ── 4. everything that looks for the part by its title ─────────────────────────────────────
    ("the cards that wait do not find the part by its whole title", WAITS,
     "    names = [ticket.title, whole_title_in(getattr(ticket, \"body\", \"\") or \"\")]\n",
     "    names = [ticket.title]\n"),
    ("the breakdown does not find the part by its whole title", LACKING,
     "            if whole := whole_title_in(getattr(t, \"body\", \"\") or \"\"):\n",
     "            if False:\n"),
    ("the list asks for a part that has its card", BLOCKERS,
     "                or wanted in self._whole_titles)",
     "                or False)"),
]
