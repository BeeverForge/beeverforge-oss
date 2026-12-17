"""A question that calls Needs Business Review by its old name is handed the facts that say so.

THE CHECK: the facts say that the old name is the same list, in the product's language, and tell
the role to give the list as the facts group it.
"""

TEST = "tests/test_the_two_lists_are_answered_from_their_own_facts.py"
TOLD = "beeverforge/product/blockers_told.py"
INTENTS = "beeverforge/product/intents.py"
_OLD = ("    return asks_what_needs(text) == BUSINESS_REVIEW and "
        "bool(_OLD_BUSINESS_NAME.search(str(text)))\n")

MUTATIONS = [
    ("the old name is never recognised", INTENTS,
     _OLD,
     "    return False\n"),
    ("a new name is taken for an old one", INTENTS,
     _OLD,
     "    return asks_what_needs(text) == BUSINESS_REVIEW\n"),
    ("the note is always the English one", TOLD,
     "        said += [_pick(_OLD_NAME, getattr(module.project, \"language\", None)), \"\"]\n",
     "        said += [_OLD_NAME[\"en\"], \"\"]\n"),
    ("the role may regroup the list", TOLD,
     "never regroup them by kind, by card or by who moves them: ",
     ""),
]
