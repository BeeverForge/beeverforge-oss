"""A section heading is never counted, filed or checked as an acceptance criterion.

THE CHECK: the one rule (`contracts.criteria.is_a_heading`) recognises each heading style, and the
requirement reader, the requirement draft, the card draft and the card parser all ask it.
"""

TEST = "tests/test_a_heading_is_never_counted_as_a_criterion.py"
RULE = "beeverforge/contracts/criteria.py"

MUTATIONS = [
    ("a heading is never one", RULE,
     "    return bool(_HEADING.match(said)) or (colon and bool(_INTRODUCES.match(said)))\n",
     "    return False\n"),
    ("a line ending in a colon is a criterion", RULE,
     "    return bool(_HEADING.match(said)) or (colon and bool(_INTRODUCES.match(said)))\n",
     "    return bool(_HEADING.match(said))\n"),
    ("a Markdown heading is a criterion", RULE,
     "    r\"^\\s*(?:#{1,6}(?:\\s|$)\"",
     "    r\"^\\s*(?:(?!)\""),
    ("a bold title is a criterion", RULE,
     "    r\"|(?:\\*\\*|__)(?!\\s)[^*_\\n]*?(?:\\*\\*|__)\\s*:?\\s*$\"",
     "    r\"|(?!)\""),
    ("the requirement reader keeps its headings", "beeverforge/product/authoring.py",
     "    return without_headings(items, colon=False)\n", "    return items\n"),
    ("the requirement draft keeps its headings", "beeverforge/product/role.py",
     "        return without_headings(v)\n", "        return v\n"),
    ("a card draft files its headings", "beeverforge/product/role.py",
     "        gone = {i for i, c in enumerate(self.acceptance_criteria)\n"
     "                if is_a_heading(c, colon=False)}\n",
     "        gone = set()\n"),
    ("a card's proofs stay behind when a heading goes", "beeverforge/product/role.py",
     "            self.proves_with = keep(self.proves_with)\n", ""),
    ("a card's needs stay behind when a heading goes", "beeverforge/product/role.py",
     "            self.needs = keep(self.needs)\n", ""),
    ("a card body checks its bulleted headings", "beeverforge/adapters/tracker/parse.py",
     "        elif bulleted and is_a_heading(said, colon=False):\n", "        elif False:\n"),
]
