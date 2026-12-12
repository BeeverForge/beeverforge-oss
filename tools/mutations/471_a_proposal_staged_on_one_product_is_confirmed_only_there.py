"""A proposal staged on one product is confirmed only on that product (#471).

Run:  .venv/bin/python tools/mutate.py tools/mutations/471_a_proposal_staged_on_one_product_is_confirmed_only_there.py

One person's key is the same on every product's page, so this process's copy of the staged
proposals (`staging._PENDING`) crossed products: B's proposal was read, confirmed and performed
with A's module on A's page. One row per guard: the stamp `remember` writes, the visibility filter
`pending_for` reads through, the slot a read never touches when it is another product's, the
foreign copy `consume` treats as absent, the pop that leaves a foreign copy in place, the scan
behind `find_waiting`, the displacement notice, and `engine.offer` reading for its product.
"""

TEST = "tests/test_a_proposal_staged_on_one_product_is_confirmed_only_there.py"

ENGINE = "beeverforge/product/engine.py"
STAGING = "beeverforge/product/staging.py"

MUTATIONS = [
    ("a staged entry records no product", STAGING,
     '        entry["product"] = product\n',
     "        pass\n"),

    ("pending_for believes another product's copy", STAGING,
     "    return (local if own else None), own\n",
     "    return local, own\n"),

    ("a read overwrites or ages out another product's copy", STAGING,
     "    if not own:\n        return\n",
     "    if False:\n        return\n"),

    ("consume takes another product's copy as this product's", STAGING,
     "        current, _own = _own_copy(key, project)\n",
     "        current = _PENDING.get(key)\n"),

    ("consume pops the slot after taking its own entry from the store", STAGING,
     "        _pop_if(key, verified)\n    # A QUESTION THE PERSON DECLINES",
     "        _PENDING.pop(key, None)\n    # A QUESTION THE PERSON DECLINES"),

    ("the scan behind find_waiting keeps another product's copies", STAGING,
     "for k, e in _PENDING.items() if _belongs(e, product)]",
     "for k, e in _PENDING.items()]"),

    ("staging on another product sets the first product's proposal aside", STAGING,
     '            and _belongs(previous, str(entry.get("product") or "")))\n',
     "            )\n"),

    ("offer reads the slot without its product", ENGINE,
     "    entry = pending_for(key, project=project)\n"
     "    if entry is None:\n"
     "        return text\n",
     "    entry = pending_for(key)\n"
     "    if entry is None:\n"
     "        return text\n"),
]
