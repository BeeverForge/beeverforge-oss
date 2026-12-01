"""A break-down never drops a card over its title's length, and never cuts a title (#476).

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/476_a_breakdown_never_drops_a_card_over_its_title.py

Row 1 is the bound in the decomposition prompt. Rows 2-3 are the length carried out of
`vet_issue`: the floor's problem without the drafted title, and the refusal as a plain string.
Row 4 is `_file_one`'s choice of the length sentence. Rows 5-8 put a cut back on a front's name:
in the length sentence, in the held sentence's base and title, and in the review's sentence.
Row 9 is the limit dropped from the person's sentence. Row 10 answers the length sentence even
when the floor found other gaps beside it, and row 11 says a value the sentence does not know as
nothing (both from the review of #476).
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

    ("`_file_one` answers every refusal with the review's sentence", MOD,
     '    if isinstance(why, Problem) and why.kind == "title_too_long":',
     "    if False:"),

    ("the length sentence names the front by a cut of its title", MOD,
     '            "title_too_long", title=over["title"], length=over["length"], limit=over["limit"],',
     '            "title_too_long", title=over["title"][:80], length=over["length"], '
     'limit=over["limit"],'),

    ("the held sentence names the front it waits on by a cut", MOD,
     "                                   base=waits_on.title.strip(), language=lang),",
     "                                   base=waits_on.title.strip()[:80], language=lang),"),

    ("the held sentence names the held front by a cut", MOD,
     '                    breakdown_said("held", title=draft.title.strip(),',
     '                    breakdown_said("held", title=draft.title.strip()[:80],'),

    ("the review's sentence names the front by a cut", MOD,
     '                       detail=breakdown_said("not_vetted", title=draft.title.strip(), why=why,',
     '                       detail=breakdown_said("not_vetted", title=draft.title.strip()[:80], '
     'why=why,'),

    ("the person's sentence loses the limit", VOICE,
     '"limite é {limit}. Peça a quebra de novo',
     '"limite é curto. Peça a quebra de novo'),

    ("the length sentence answers even beside other gaps", CARDS,
     "    [over] = feedback if len(feedback) == 1 else [None]",
     "    over = next((p for p in feedback if getattr(p, 'kind', '') == 'title_too_long'), None)"),

    ("a value the sentence does not know is said as nothing", VOICE,
     "    _only_known(values)\n",
     ""),
]
