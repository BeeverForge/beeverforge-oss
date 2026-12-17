"""What the roles cite carries a link only when it can be opened, and no door of Documents writes a
record read from the code — proven by breaking it.

THE CLAIMS, each held by a named test:

  1. **A number that is not a card is left as written**: a pull request, a run, a colour, a rank
     (`test_a_number_that_is_not_a_card_is_left_as_written`); a card still is linked.
  2. **Code of any shape is never rewritten**: a span of two backticks, a tilde fence, a fence that
     is never closed (`test_code_of_any_shape_is_never_rewritten`).
  3. **A design record read from the code repository is read only**: the delete and the audience
     doors refuse it, and say why.
  4. **The announcement of a delivery names the document** its card delivered, from the board as
     the board is read.
"""

TEST = "tests/test_whatever_the_roles_cite_can_be_opened.py"
LINKS_TEST = "tests/test_whatever_the_roles_cite_can_be_opened.py"
DOCUMENTS_TEST = "tests/test_the_product_has_a_documents_area.py"
LOOPS_TEST = "tests/test_the_announcement_of_a_delivery_names_the_document_its_card_delivered.py"

LINKS = "beeverforge/product/links.py"
CATALOG = "beeverforge/actions/catalog.py"
LOOPS = "beeverforge/lifecycle/loops.py"

MUTATIONS = [
    ("a number after `PR`, `run` or `nº` is linked as a card", LINKS,
     "        if (_NOT_A_CARD_AFTER.search(m.string[:m.start()])\n"
     "                or _A_RANK.match(m.string, m.end())):\n",
     "        if _A_RANK.match(m.string, m.end()):\n", LINKS_TEST),

    ("a rank is linked as a card", LINKS,
     "        if (_NOT_A_CARD_AFTER.search(m.string[:m.start()])\n"
     "                or _A_RANK.match(m.string, m.end())):\n",
     "        if _NOT_A_CARD_AFTER.search(m.string[:m.start()]):\n", LINKS_TEST),

    ("a span of two backticks is rewritten", LINKS,
     "|``[^\\n]*?``|", "|", LINKS_TEST),

    ("a tilde fence is rewritten", LINKS,
     "|~~~.*?~~~|~~~.*\\Z", "", LINKS_TEST),

    ("a fence that is never closed is rewritten", LINKS,
     "|```.*\\Z|", "|", LINKS_TEST),

    ("a record read from the code is deleted by the documents door", CATALOG,
     "    if (read_only := _a_record_of_the_code(id)) is not None:\n        return read_only\n"
     "    try:\n        one = await",
     "    try:\n        one = await", DOCUMENTS_TEST),

    ("a record read from the code changes audience by the documents door", CATALOG,
     "    if (read_only := _a_record_of_the_code(id)) is not None:\n        return read_only\n"
     "    path, _line, why",
     "    path, _line, why", DOCUMENTS_TEST),

    ("the board's cards are keyed by an id the board does not have", LOOPS,
     "by_ref = {canonical_ref(t.number): t for t in tickets or []}",
     "by_ref = {str(getattr(t, \"id\", \"\")): t for t in tickets or []}", LOOPS_TEST),

    ("a card of the board is read as the pipeline's, with no parse", LOOPS,
     "ticket = _as_the_pipeline_reads_it(by_ref.get(canonical_ref(ref)))",
     "ticket = by_ref.get(canonical_ref(ref))", LOOPS_TEST),
]
