"""A part that cards wait on is of the requirement its title names — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_part_belongs_to_the_requirement_its_title_names.py`:

  1. the number at the head of the title owns the part, and the waiting card's requirement does when
     the title names none the product has;
  2. the breakdown of that requirement is told who waits, of any requirement and any age, and what it
     files is written on all of them;
  3. the repair and the role read the same.
"""

TEST = "tests/test_a_part_belongs_to_the_requirement_its_title_names.py"

WAITS = "beeverforge/product/unfiled_waits.py"
MODULE = "beeverforge/product/module.py"
ROLE = "beeverforge/product/role.py"

MUTATIONS = [
    # ── 1. whose part it is ────────────────────────────────────────────────────────────────────
    ("the requirement a title names is read by nobody", WAITS,
     "    if named is not None:\n        return named\n",
     "    if False:\n        return named\n"),
    ("a number the product does not have owns the part", WAITS,
     "    return None if number is None or (known is not None and not known(number)) else number\n",
     "    return number\n"),
    ("a requirement mentioned further on owns the part", WAITS,
     "    found = _NAMED_FIRST.match(title or \"\")\n",
     "    found = _NAMED_FIRST.search(title or \"\")\n"),

    # ── 2. its breakdown ───────────────────────────────────────────────────────────────────────
    ("the breakdown is told only of its own cards that wait", MODULE,
     "    for part in unfiled_waits.parts_awaited(_but_another_files(tickets, number, path),\n",
     "    for part in unfiled_waits.parts_awaited(_executing(tickets, number, path=path),\n"),
    ("the breakdown does not ask which requirements the product has", MODULE,
     "                                            known=_known_to(module)):\n",
     "                                            known=None):\n"),
    ("only the newest cards are asked whether they wait", MODULE,
     "        whole, board_error = self._read_board(whole=True)\n",
     "        whole, board_error = self._read_board()\n"),
    ("the number is written on the waiting cards of the requirement alone", MODULE,
     "        still = {canonical_ref(w) for part in awaited for w in part.waiting}\n",
     "        still = {canonical_ref(t.number) for t in _executing(tickets, number, path=path)}\n"),

    # ── 3. every other reader ──────────────────────────────────────────────────────────────────
    ("the repair does not ask which requirements the product has", WAITS,
     "    found = plan(tickets, said, default_repo=default, known=_requirements_of(project))\n",
     "    found = plan(tickets, said, default_repo=default)\n"),
    ("the role does not ask which requirements the product has", ROLE,
     "parts_awaited(self.cards, known=known_to(self.corpus))",
     "parts_awaited(self.cards)"),
]
