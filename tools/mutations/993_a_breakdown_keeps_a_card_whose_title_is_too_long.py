"""A title over the limit no longer stops a breakdown, and the summary says what is on the board
(#993).

Run:  .venv/bin/python tools/mutate.py tools/mutations/993_a_breakdown_keeps_a_card_whose_title_is_too_long.py

The claims:

  · the bound given to the model counts the whole title, a `REQ-NNNN: ` prefix included;
  · a title still too long is sent back up to `TITLE_REDRAFTS` times and never cut — the loop
    runs `TITLE_REDRAFTS + 1` drafts, so a first rewrite that still carries the prefix is not the
    last;
  · only a floor whose every problem is the title's length gets those tries; any other problem
    keeps `ATTEMPTS`;
  · the breakdown's summary, when some fronts were on the board already, opens with what the board
    holds now, then how many were just opened and how many were already there — in both languages.

The existing plan `476_a_breakdown_never_drops_a_card_over_its_title.py` still covers the length
carried out of the floor and the review's sentence; this one holds what #993 added.
"""

TEST = "tests/test_a_break_down_never_drops_a_card_over_its_title.py"

ROLE = "beeverforge/product/role.py"
CARDS = "beeverforge/product/cards.py"
VOICE = "beeverforge/product/voice.py"
CONFIRM = "beeverforge/product/confirm.py"

MUTATIONS = [
    ("the bound given to the model no longer says the REQ prefix counts", ROLE,
     "counting \"\n            \"everything in it, a `REQ-NNNN: ` prefix included: \"\n",
     "counting \"\n            \"everything in it: \"\n"),

    ("the loop gives a title only one rewrite again", CARDS,
     "    for attempt in range(1, TITLE_REDRAFTS + 3):",
     "    for attempt in range(1, ATTEMPTS + 1):"),

    ("the bound on the title's rewrites is gone, the floor's other bound stays", CARDS,
     "        exhausted = attempt >= (TITLE_REDRAFTS + 1 if only_length else ATTEMPTS) "
     "or redraft is None\n",
     "        exhausted = attempt >= (TITLE_REDRAFTS + 1 if only_length else ATTEMPTS) + 5 "
     "or redraft is None\n"),

    ("the number of rewrites a title gets drops to one", CARDS,
     "TITLE_REDRAFTS = 3\n", "TITLE_REDRAFTS = 1\n"),

    ("the number of rewrites a title gets is two", CARDS,
     "TITLE_REDRAFTS = 3\n", "TITLE_REDRAFTS = 2\n"),

    ("a length problem never earns the extra rewrites", CARDS,
     "        only_length = bool(problems) and all(",
     "        only_length = False and all("),

    ("every floor problem earns the extra rewrites, not only the length", CARDS,
     "            isinstance(f, Problem) and f.kind == \"title_too_long\" for f in feedback)",
     "            True for f in feedback)"),

    ("the summary head never counts what was on the board already", VOICE,
     "           if already else said(\"head\")",
     "           if False else said(\"head\")"),

    ("the board's count leaves out the cards that were there", VOICE,
     "head_with_existing\").format(board=filed + len(already),",
     "head_with_existing\").format(board=filed,"),

    ("the cards just opened are said as the ones already there", VOICE,
     "                                             filed=filed, existing=len(already),",
     "                                             filed=len(already), existing=len(already),"),

    ("the English head says filed, not what is on the board", VOICE,
     "\"en\": \"{board} of {total} on the board now: {filed} {opened}, {existing} {there} "
     "({refs}).\",",
     "\"en\": \"{filed} of {total} filed.\","),

    ("the Portuguese head loses what was already there", VOICE,
     "{filed} {opened}, {existing} {there} \"\n                  \"({refs}).\"",
     "{filed} {opened}.\"\n                  \"\""),

    ("the refs of the cards already there are said after what was not filed, not in the head", VOICE,
     "                                             refs=_joined([ref_label(r) for r in already],\n"
     "                                                          said(\"and\")))",
     "                                             refs=\"\")"),

    ("the English head names no refs", VOICE,
     "{existing} {there} ({refs}).\",\n    },",
     "{existing} {there}.\",\n    },"),

    ("the Portuguese head says one opened card in the plural", VOICE,
     "language)[filed != 1],", "language)[True],"),

    ("the Portuguese head says one card already there in the plural", VOICE,
     "language)[len(already) != 1],", "language)[True],"),

    ("the Portuguese head says many opened cards in the singular", VOICE,
     "language)[filed != 1],", "language)[False],"),

    ("the Portuguese head says many cards already there in the singular", VOICE,
     "language)[len(already) != 1],", "language)[False],"),

    ("a card that was there is named again in the list of what became", CONFIRM,
     "    made = fresh or landed\n", "    made = landed\n"),

    ("the count of what became includes a card that was there", CONFIRM,
     "    noun = said[\"task\"][0 if len(made) == 1 else 1]",
     "    noun = said[\"task\"][0 if len(landed) == 1 else 1]"),

    ("a breakdown of only cards that were there says it made none", CONFIRM,
     "    made = fresh or landed\n", "    made = fresh\n"),

    # ── the notice never states the limit, whatever its id holds (#1337) ────────────────────
    ("the operators' notice states the limit in characters", VOICE,
     "\"rodada da quebra: {why}\"),", "\"rodada da quebra: {why} (80 caracteres)\"),"),

    ("the operators' notice states the limit as a bare number", VOICE,
     "\"rodada da quebra: {why}\"),", "\"rodada da quebra: {why} (no máximo 80)\"),"),

    ("the limit is looked for in the notice's id again, so a day decides the suite", TEST,
     "    return text.replace(its_id, \"\")\n", "    return text\n"),
]
