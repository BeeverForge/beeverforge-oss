"""A requirement out of force asks nobody for its parts — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_requirement_out_of_force_asks_nobody_for_its_parts.py`:

  1. a superseded or dropped requirement is left out of the list of what is stopped, and out of the
     parts cards wait for;
  2. what replaced it is listed under its own number, and a chain is followed to its end;
  3. one replaced by a dropped text asks nobody;
  4. the round closes the record of its parts, with why, and only theirs.
"""

TEST = "tests/test_a_requirement_out_of_force_asks_nobody_for_its_parts.py"

BLOCKERS = "beeverforge/product/blockers.py"
UNFILED = "beeverforge/product/unfiled.py"

MUTATIONS = [
    # ── 1. the list ────────────────────────────────────────────────────────────────────────────
    ("the list lists a requirement out of force", BLOCKERS,
     "        if number in f.retired:\n            continue\n        titled = ",
     "        titled = "),
    ("the parts awaited of a requirement out of force are listed", BLOCKERS,
     "        if part.requirement is not None and part.requirement in f.retired:\n"
     "            continue\n",
     ""),
    ("no requirement is read as out of force", BLOCKERS,
     "        return {} if self.corpus is None else unfiled.retired_of(self.corpus)\n",
     "        return {}\n"),

    # ── 2. what replaced it ────────────────────────────────────────────────────────────────────
    ("a dropped requirement is read as in force", UNFILED,
     "    if getattr(first, \"status\", \"\") == \"dropped\":\n",
     "    if False:\n"),
    ("the chain is read one hop, not to its end", UNFILED,
     "    while getattr(current, \"superseded_by\", None) is not None:\n",
     "    while False:\n"),

    # ── 3. a chain that ends in a dropped text ─────────────────────────────────────────────────
    ("a text replaced by a dropped one is carried by it", UNFILED,
     "    if current is not first and getattr(current, \"is_live\", False):\n",
     "    if current is not first:\n"),

    # ── 4. the round ───────────────────────────────────────────────────────────────────────────
    ("the round closes no record", UNFILED,
     "    if out:\n        loop_store.write(name, out)\n    closed = ",
     "    closed = "),
    ("the round closes the record of every requirement", UNFILED,
     "                if loop.subject.isdigit() and int(loop.subject) in retired]\n",
     "                if loop.subject.isdigit()]\n"),
    ("the record is closed with no why", UNFILED,
     "        if self.carrier is not None:\n            return f\"superseded_by_{self.carrier}\"\n",
     "        if self.carrier is not None:\n            return \"closed\"\n"),
]
