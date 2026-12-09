"""The PO answers in a few sentences, in business words (#76525).

Run:  .venv/bin/python tools/mutate.py tools/mutations/the_po_answers_short_in_business_words.py

Rows 1 to 5 put back what made the answers long and technical: no chat rule, no one-question rule,
the old "be concise" line, the label rule, the file citations. Rows 6 and 7 are the
default role ordering a file and line again, and the technical detail given to everybody.
"""

TEST = "tests/test_the_po_answers_short_in_business_words.py"

ROLE = "beeverforge/product/role.py"
VOICE = "beeverforge/product/voice.py"
MD = "beeverforge/org_defaults/roles/product.md"

MUTATIONS = [
    ("the answer prompt carries no rule for a chat answer", ROLE,
     "                parts += [\"\", ANSWER_REGISTER]\n", "                pass\n"),

    ("the rule stops saying how long an answer is", VOICE,
     "- Answer in at most three sentences, about sixty words.",
     "- Answer fully."),

    ("the rule allows a list of questions", VOICE,
     "- Ask at most ONE question,", "- Ask as many questions as needed,"),

    ("the old length line is back", "beeverforge/product/acts.py",
     "a few sentences and one \"\n            \"question at most;",
     "be concise and concrete; \"\n            \"no preamble;"),

    ("a decision's label is told to be short again, which strips what makes it readable", "beeverforge/product/acts.py",
     "The label may be as long as it needs",
     "Keep the label to a few words",
     "tests/test_decision_loop.py"),

    # re-pinned 2026-12-09 (lot 6, slice 2): the line the lean answer carries
    ("the source code is cited again", ROLE,
     '                         "understand, and say what the product does, never the file or the "\n',
     '                         "understand, and cite the file you read and the repository it is in, "\n'),

    ("the default role orders a file and line", MD,
     "a requirement number or a\ncard number, which the person can open;",
     "a requirement number, a file and line, an issue number;"),

    ("technical detail goes to everybody", VOICE,
     "- An engineer or a product admin who explicitly asks for technical detail may be given it, and\n"
     "  so may one who asks how the factory works. Everybody else gets the business register,\n"
     "  whatever you read.\n",
     "- Give technical detail whenever it helps.\n"),

    # ── 2026-12-09: shorter, and no factory internals in a status answer ───────────────────────
    ("a list may be as long as the answer needs", VOICE,
     "- A list has at most three items and says how many more there are (\"and four more\"). Give more\n"
     "  only when the person asks for detail, and then only the part they asked for.\n",
     "- A list may be as long as the answer needs.\n"),

    ("the rule no longer keeps the factory's insides from a status answer", VOICE,
     "- Asked what is being done, say it in business words, and only these:\n"
     "  what is being built, what waits for whom, what is delivered. Never mention the engine, the\n"
     "  poller, versions of the factory, who operates it, or column names in capitals. If nothing is\n"
     "  being built because the factory is paused, say \"nothing is being built right now; the factory\n"
     "  is paused\" and stop there.\n",
     ""),

    ("a paused factory is told with its insides", VOICE,
     "If nothing is\n  being built because the factory is paused, say \"nothing is being built right now; the factory\n"
     "  is paused\" and stop there.",
     "If nothing is\n  being built because the factory is paused, explain how the engine is configured."),

    ("the briefing no longer says the situation in business words", ROLE,
     "\"Say the situation in business words: what is being built, what waits for whom, \"",
     "\"Say the situation: what is being built, what waits for whom, \"",
     "tests/test_the_po_answers_short_in_business_words.py::"
     "test_the_briefing_tells_the_role_to_say_the_situation_in_business_words"),

    ("the briefing lets the engine and the poller through", ROLE,
     "\"what is delivered — never the engine, the poller, a version of the factory, who \"\n"
     "                 \"operates it, or a column's name in capitals. If nothing is being built because \"",
     "\"what is delivered. If nothing is being built because \"",
     "tests/test_the_po_answers_short_in_business_words.py::"
     "test_the_briefing_tells_the_role_to_say_the_situation_in_business_words"),

    ("the role no longer follows the person on length", VOICE,
     "- Follow the person on length: \"summarise\", \"shorter\", \"too long\" get a shorter answer, and \"show\n"
     "  everything\" or \"more detail\" get the long one.\n", ""),
]
