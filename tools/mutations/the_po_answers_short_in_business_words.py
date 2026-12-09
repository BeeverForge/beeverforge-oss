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
     "- Answer in three to five sentences, about eighty words.",
     "- Answer fully."),

    ("the rule allows a list of questions", VOICE,
     "- Ask at most ONE question,", "- Ask as many questions as needed,"),

    ("the old length line is back", ROLE,
     "a few sentences and one \"\n            \"question at most;",
     "be concise and concrete; \"\n            \"no preamble;"),

    ("a decision's label is told to be short again, which strips what makes it readable", ROLE,
     "The label may be as long as it needs",
     "Keep the label to a few words",
     "tests/test_decision_loop.py"),

    ("the source code is cited again", ROLE,
     "Say what the product does, never the file or the repository it is in: ",
     "Cite the file you read, and the repository it is in: "),

    ("the default role orders a file and line", MD,
     "a requirement number or a\ncard number, which the person can open;",
     "a requirement number, a file and line, an issue number;"),

    ("technical detail goes to everybody", VOICE,
     "- An engineer or a product admin who explicitly asks for technical detail may be given it.\n"
     "  Everybody else gets the business register, whatever you read.\n",
     "- Give technical detail whenever it helps.\n"),
]
