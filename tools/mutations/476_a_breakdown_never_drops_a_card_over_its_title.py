"""A break-down never drops a card over its title's length, and never cuts a title (#476).

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/476_a_breakdown_never_drops_a_card_over_its_title.py

Row 1 is the bound in the decomposition prompt. Rows 2-3 are the length carried out of
`vet_issue`: the floor's problem without the drafted title, and the refusal as a plain string.
Row 4 names a title still too long by the decomposition's title rather than the last one drafted.
Rows 5-6 put a cut back on a card's name: a title too long, and any other refusal. Row 7 is what
the review found dropped from the operators' notice. Row 8 says a value the sentence does not know
as nothing (from the review of #476).

RE-PINNED when a refused card went to who can mend it: a title still too long is its WRITER'S to
mend, so the person reads the card named whole and nothing about its length, and the operators
read its length, the limit and every other gap (`tests/test_a_card_only_its_writer_can_mend_is_
never_the_persons_task.py`, and its plan, prove the routing itself).

RETIRED BY #487: the two rows that cut the held sentence's base and title — a front on one not
filed is filed waiting on it now, and the held sentence is gone. The titles of the breakdown's
summary are proven whole by `487_a_refused_front_files_its_dependents_as_waiting.py`.
"""

TEST = "tests/test_a_break_down_never_drops_a_card_over_its_title.py"

ROLE = "beeverforge/product/role.py"
CARDS = "beeverforge/product/cards.py"
MOD = "beeverforge/product/module.py"
VOICE = "beeverforge/product/voice.py"

MUTATIONS = [
    ("the decomposition is no longer told the title bound", ROLE,
     "            _issues_schema(),\n        )",
     "            _ISSUES_SCHEMA,\n        )"),

    ("the floor's length problem no longer carries the drafted title", CARDS,
     "            length=len(draft.title), limit=TITLE_LIMIT, title=draft.title))",
     "            length=len(draft.title), limit=TITLE_LIMIT))"),

    ("`vet_issue` refuses an over-long title with a plain string", CARDS,
     '    return Problem(why, "title_too_long", **over.fields)',
     "    return why"),

    ("a title still too long is named by the decomposition's title, not the last one drafted", MOD,
     '    if isinstance(why, Problem) and why.kind == "title_too_long":',
     "    if False:"),

    ("a title still too long names the card by a cut of its last title", MOD,
     '        title = str(why.fields.get("title") or title).strip()\n',
     '        title = str(why.fields.get("title") or title).strip()[:80]\n'),

    # RETIRED 2026-12-02 (#487): the held sentence's base and title cut — the held sentence is
    # gone; `487_…` cuts the summary's titles

    ("a refused card is named by a cut", MOD,
     "    title = draft.title.strip()\n    if isinstance(why, Problem)",
     "    title = draft.title.strip()[:80]\n    if isinstance(why, Problem)"),

    ("the operators' notice loses what the review found", VOICE,
     '"rodada da quebra: {why}"),',
     '"rodada da quebra."),'),

    # RETIRED when a refused card went to who can mend it: "the length sentence answers even
    # beside other gaps" — the person is told no gap at all now, and the operators read `why`
    # whole in both branches of `_over_the_limit` (every gap, joined), so the cut changes nothing
    # anybody reads. `test_a_front_over_the_limit_with_other_gaps_is_told_to_the_operators_with_
    # every_gap` pins that every gap reaches the operators.

    ("a value the sentence does not know is said as nothing", VOICE,
     "    _only_known(values)\n",
     ""),
]
