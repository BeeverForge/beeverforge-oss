"""A wait in words follows a replaced requirement, and the platform settles the one match — proven
by breaking it.

THE CLAIMS, each held by
`tests/test_a_wait_in_words_for_a_part_follows_the_requirement_that_replaced_it.py`:

  1. a title that names a requirement that was replaced is a part of the one that carries it now;
  2. a card that carries the same words under another number is the part, open or delivered;
  3. two cards are never guessed between, and none of another requirement is the part;
  4. the platform writes the one match, through the repair, and the card says it and why;
  5. what nobody carries is asked with the cards it could be.
"""

TEST = "tests/test_a_wait_in_words_for_a_part_follows_the_requirement_that_replaced_it.py"

WAITS = "beeverforge/product/unfiled_waits.py"
WORDS = "beeverforge/runtime/waits.py"
BLOCKERS = "beeverforge/product/blockers.py"

MUTATIONS = [
    # ── 1. whose part it is now ────────────────────────────────────────────────────────────────
    ("a replaced requirement keeps its parts", WAITS,
     "    return waiting if carried is None else carried\n",
     "    return waiting\n"),
    ("the chain of replacements is not followed", WAITS,
     "        return None if found is None else found.carrier\n",
     "        return None\n"),

    # ── 2. the same words under another number ─────────────────────────────────────────────────
    ("a card carries the part only by its whole title", WAITS,
     "    return any(as_titled(n) == key or (bool(_plain(title)) and _plain(n) == _plain(title))\n"
     "               for n in names if n)\n",
     "    return as_titled(ticket.title) == key\n"),
    ("the number a title opens with is not taken off", WAITS,
     "    return as_titled(_OF_REQUIREMENT.sub(\"\", \" \".join(str(title or \"\").split())))\n",
     "    return as_titled(title)\n"),

    # ── 3. never a guess ───────────────────────────────────────────────────────────────────────
    ("the first of several cards is taken", WAITS,
     "        refs = (named[i],) if i in named else part.matches if len(part.matches) == 1 "
     "else ()\n",
     "        refs = (named[i],) if i in named else part.matches[:1]\n"),

    # ── 4. the platform writes it ──────────────────────────────────────────────────────────────
    ("the platform writes nothing", WAITS,
     "    found = repair(project, apply_it=True, platform=True)\n",
     "    found = repair(project, apply_it=False, platform=True)\n"),
    ("the card does not say the platform settled it", WAITS,
     "    if platform:\n        note = ",
     "    if False:\n        note = "),

    # ── 5. the question names the candidates ───────────────────────────────────────────────────
    ("the question names no card", WORDS,
     "    return f\"{asked} {said_candidates(unread, language=language)}\".rstrip()",
     "    return asked"),
    ("the list names no card a part could be", BLOCKERS,
     "        if candidates:\n",
     "        if False:\n"),
]
