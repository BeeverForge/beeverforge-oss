"""A document filed after a card was written reaches the builder; the role can say what a run was
lent — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_document_filed_after_the_card_reaches_the_builder.py`:

  1. **The head's tree is lent**, so a document filed after the card's pin is there.
  2. **The requirement at the pin is the authority**: its text in the brief, the brief says when the
     tree's file moved on, and a long one is lent at the pin beside the tree.
  3. **Readiness asks the same tree**; the start door still compares the requirement at the pin.
  4. **What a run was lent is recorded**, bounded, and the role's view of the card says it.
"""

TEST = "tests/test_a_document_filed_after_the_card_reaches_the_builder.py"

PM = "beeverforge/runtime/product_material.py"
BASE = "beeverforge/adapters/agent/base.py"
MODEL = "beeverforge/product/model.py"

MUTATIONS = [
    ("the run is lent the pin's tree again", PM,
     "        commit = _tree_to_lend(served)\n"
     "        if at and",
     "        commit = _requirement_commit(served, material.pinned)[0]\n"
     "        if at and"),

    ("the requirement is read at the head, not the pin", PM,
     "        if material.at_the_pin and at_the_pin != commit:\n",
     "        if False:\n"),

    ("the brief never says the file moved on", BASE,
     "    if moved:\n        lines += [\"\", moved]\n",
     ""),

    ("a long requirement that moved on is not lent at the pin", PM,
     "    if material.requirement_moved and not material.requirement_text:\n        copy = ",
     "    if False:\n        copy = "),

    ("readiness asks the pin's tree", PM,
     "        del ticket\n        commit = _tree_to_lend(served)\n",
     "        source = card_source(getattr(ticket, \"raw\", \"\") or \"\") if ticket is not None "
     "else None\n        commit = _requirement_commit(served, _pinned_here(source, docs))[0]\n"),

    ("the start door compares the requirement at the head", PM,
     # re-pinned 2026-12-11 (merged with the door before the lane): the requirement's text is
     # read by one helper, which the door asks too
     "    commit, _at_the_pin = _requirement_commit(served, _pinned_here(source, docs))\n"
     "    if not commit:\n        return \"\"\n    text = _requirement_at(",
     "    commit = _tree_to_lend(served)\n    if not commit:\n        return \"\"\n"
     "    text = _requirement_at("),

    ("what the run was lent is not recorded", PM,
     "    record_lent(project, card, commit=commit, pinned=material.pinned,\n",
     "    (lambda *_a, **_k: None)(project, card, commit=commit, pinned=material.pinned,\n"),

    ("what is recorded has no bound", PM,
     "            for old in list(cards)[:-LENT_KEPT]:\n                cards.pop(old)\n",
     ""),

    ("the role's view of the card says nothing of what was lent", MODEL,
     "    if not lent or not lent.get(\"commit\"):\n        return \"\"\n",
     "    return \"\"\n"),

    ("the role's view of the card never reads what was lent", MODEL,
     "            card[\"lent\"] = lent\n",
     "            pass\n"),
]
