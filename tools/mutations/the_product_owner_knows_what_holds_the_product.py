"""A request somebody outside had to answer is still told to the product owner once it is marked
done: when it was recorded and by whom, when it was closed and by whom.

THE CHECK: the ledger's history holds closed requests with who closed them and when; the prompt
lists the last closed ones; a reply to a question about a card carries what was asked outside.
"""

TEST = "tests/test_the_product_owner_knows_what_holds_the_product.py"
OUTSIDE = "beeverforge/product/outside.py"
TOLD = "beeverforge/product/blockers_told.py"
ENGINE = "beeverforge/product/engine.py"

MUTATIONS = [
    ("a closed request is read as if it was never there", OUTSIDE,
     "    found = [x for x in fold(store.read(name, strict=True) if rows is None else rows)\n"
     "             if x.kind == OUTSIDE and x.owner == OWNER]\n",
     "    found = [x for x in fold(store.read(name, strict=True) if rows is None else rows)\n"
     "             if x.kind == OUTSIDE and x.owner == OWNER and x.waiting]\n"),
    ("who closed it is not read back", OUTSIDE,
     '"requirement", "by", "done_by",\n' + " " * 58 + '"done_at")})',
     '"requirement", "by")})'),
    ("the prompt carries no closed request", TOLD,
     "    lines += _closed_outside(module, read)\n", ""),
    ("the reply to a question about a card carries nothing asked outside", ENGINE,
     "    lines += [x for x in _what_was_asked_outside(ex) if x not in said]\n", ""),
]
