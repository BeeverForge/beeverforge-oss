"""A question about what needs a business review, or what needs tech intervention, is answered from
the facts of that list, whole: the count is the list's, every item has its line, the column is the
board's own and the operators' notices are never in it.

THE CHECK: the facts the turn hands the role carry every item of the list past the cut, or the
column's cards only, and an empty column is said empty.
"""

TEST = "tests/test_the_two_lists_are_answered_from_their_own_facts.py"
TOLD = "beeverforge/product/blockers_told.py"
INTENTS = "beeverforge/product/intents.py"

MUTATIONS = [
    ("the whole list is cut again at the first items of each group", TOLD,
     "*(_whole_line(i) for i in mine)]", "*(_whole_line(i) for i in mine[:TOLD])]"),
    ("the turn that asks for the column is answered with the list", TOLD,
     "    if asked == intents.TECH_INTERVENTION:\n        return _withheld(", 
     "    if False:\n        return _withheld("),
    ("a card of any column is said to need tech intervention", TOLD,
     'if stage == "needs_action" and board.kinds.get(ref) != "closed"',
     'if stage and board.kinds.get(ref) != "closed"'),
    ("an empty column is not said", TOLD,
     '        return lines + ["Say, in the person\'s language: " + _pick(_EMPTY, language)]\n',
     "        return lines\n"),
    ("the prompt calls the list Blocked again", TOLD,
     "the Needs Business Review list the product's page shows, \"",
     "the list the product's page shows as Blocked, \""),
    ("the old name of the list is not understood in a question", INTENTS,
     '    r"needs?[- ]action|(?:precisa|precisam)\\s+de\\s+a[çc][ãa]o|"\n', '    r"|"\n'),
    ("a question about a list still goes to the sweep", INTENTS,
     '        if name == "needs_action" and asks_what_needs(body):\n',
     '        if name == "needs_action" and False:\n'),
    ("a sentence that does not ask is read as a question", INTENTS,
     "        if not sentence.strip() or not (\n",
     "        if not sentence.strip() or False and not (\n"),
]
