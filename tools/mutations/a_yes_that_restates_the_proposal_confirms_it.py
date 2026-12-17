"""The call of 2026-12-12, proven by breaking it — a yes that restates the proposal confirms it,
and a yes that changes it is proposed again with only what changed.

THE CLAIMS, each held by `tests/test_a_yes_that_restates_the_proposal_confirms_it.py`.
"""

TEST = "tests/test_a_yes_that_restates_the_proposal_confirms_it.py"

RESTATED = "beeverforge/product/restated.py"
ENGINE = "beeverforge/product/engine.py"
ASSENT = "beeverforge/language/assent.py"
ACTS = "beeverforge/product/acts.py"

MUTATIONS = [
    ("a restatement goes to the judge again", ENGINE,
     "        judged_yes = True\n    elif (staged_last",
     "        judged_yes = False\n    elif (staged_last"),

    ("a message with no yes at its head is a restatement", RESTATED,
     "    if not assent.asserts_assent(opening):\n        return False\n",
     ""),

    ("a question is a restatement", RESTATED,
     '    if not entry or not body or "?" in body:', "    if not entry or not body:"),

    ("another card is a restatement", RESTATED,
     "    if not named <= _cards(entry):\n        return False\n", ""),

    ("a contrast is a restatement", RESTATED,
     "    if any(w in rest.split() or (\" \" in w and w in rest) for w in assent.changes()):",
     "    if False:"),

    ("the decision said differently is a restatement", RESTATED,
     "    if _dictated(entry) and _a_text_of_its_own(rest, entry):",
     "    if False:"),

    ("a batch's cards are not the proposal's", RESTATED,
     "    for item in [entry, *[i for i in entry.get(\"items\") or [] if isinstance(i, dict)]]:\n"
     "        for key in (\"number\", \"in_favour_of\", \"for_card\"):",
     "    for item in [entry]:\n        for key in (\"number\", \"in_favour_of\", \"for_card\"):"),

    ("\"but\" no longer changes a yes", ASSENT,
     '    "en": ("but", "however",', '    "en": ("however",'),

    ("a changed proposal is said whole again", ENGINE,
     "    return _only_what_changed(ex, answer, offered)\n", "    return offered\n"),

    ("a changed line is said whole, twice", ENGINE,
     "            changed.append((label, *_what_moved(was.get(label, \"\"), value)))",
     "            changed.append((label, was.get(label, \"\"), value))"),

    ("the grammar no longer says a decision's authorised act is the act", ACTS,
     "\"sentence. A decision with the act they authorise IS that act, in their words: never a \"\n"
     "        \"suggestion of yours. A BARE YES",
     "\"sentence. A BARE YES"),
]
