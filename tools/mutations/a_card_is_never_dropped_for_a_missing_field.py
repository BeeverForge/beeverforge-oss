"""The call of 2026-12-12, proven by breaking it — a card is never left out of a list the roles
read for a field it is missing.

THE CLAIMS, each held by `tests/test_a_card_is_never_dropped_for_a_missing_field.py`:

  1. **A person's decision of what a card waits for overrules the breakdown's title mark**: the
     queue proposal and the board's arithmetic keep the card, whatever title the board carries;
     the Tech Lead's or the product role's own decision still holds it (#487), and a title is
     compared as a person reads it.
  2. **A queued card that could not be read is listed by its reference**, in the Tech Lead's queue
     and dependencies and in the product owner role's queue, saying what is not known.
  3. **Every read that lists cards for the roles keeps a card with no title.**
"""

TEST = "tests/test_a_card_is_never_dropped_for_a_missing_field.py"

QUEUE = "beeverforge/product/queue.py"
SIGHT = "beeverforge/techlead/sight.py"
MODEL = "beeverforge/product/model.py"
FACTS = "beeverforge/product/facts.py"
ROLE = "beeverforge/product/role.py"

MUTATIONS = [
    # ── 1. a person's decision overrules the title mark ────────────────────────────────────────
    ("the title mark holds a card whatever a person decided", QUEUE,
     "    marked = {t.number: waiting_on_in(t.body) for t in candidates\n"
     "              if not _a_person_decided_its_waits(t)}",
     "    marked = {t.number: waiting_on_in(t.body) for t in candidates}"),

    ("the Tech Lead's own decision is read as a person's", QUEUE,
     "    return decided is not None and decided.by not in (TECH_LEAD, PRODUCT_OWNER)",
     "    return decided is not None"),

    ("a title is compared letter for letter", QUEUE,
     '    return " ".join(str(title or "").split()).casefold()',
     '    return " ".join(str(title or "").split())'),

    # ── 2. an unreadable queued card is listed ─────────────────────────────────────────────────
    ("the Tech Lead's queue read forgets which cards it could not read", SIGHT,
     "                 column=tuple(ref for ref, _ in column), unread=tuple(unread), alias=alias)",
     "                 column=tuple(ref for ref, _ in column), alias=alias)"),

    ("the Tech Lead's queue file leaves an unreadable card out", SIGHT,
     '    lines += _unread_lines(unread, "its place in the queue, whether it can start and what it "',
     '    lines += [] and _unread_lines(unread, "its place in the queue, whether it can start and '
     'what it "'),

    ("the Tech Lead's dependencies leave an unreadable card out", SIGHT,
     '    lines += _unread_lines(unread, "what it waits for is not known")',
     "    lines += []"),

    # RE-PINNED on the integration tree: an unread card also carries an empty `needs_label`
    ("the product owner role's queue leaves an unreadable card out", MODEL,
     "\"needs_label\": [], \"unread\": True} for ref in getattr(found, \"unread\", ()) or ()]",
     "\"needs_label\": [], \"unread\": True} for ref in ()]"),

    # ── 3. no read drops a card for having no title ────────────────────────────────────────────
    ("board.md drops a card with no title", FACTS,
     "            title = str(getattr(card, \"title\", \"\") or \"\").strip()\n",
     "            title = str(getattr(card, \"title\", \"\") or \"\").strip()\n"
     "            if not title:\n                continue\n"),

    ("the read model's queue drops a card with no title", MODEL,
     "    for card in queue:\n        title = f\" — {card['title']}\" if card.get(\"title\") else \"\"\n",
     "    for card in queue:\n        if not card.get(\"title\"):\n            continue\n"
     "        title = f\" — {card['title']}\" if card.get(\"title\") else \"\"\n"),

    ("the role's board section drops a card with no title", ROLE,
     "            for c in cards[:self._TITLES_PER_COLUMN]:\n",
     "            for c in [c for c in cards if (c.title or \"\").strip()][:self._TITLES_PER_COLUMN]:\n"),

    ("the Tech Lead's queue file drops a card with no title", SIGHT,
     "    for line, card in enumerate(cards, start=1):\n        ref = str(card.id).lstrip(\"#\")\n",
     "    for line, card in enumerate([c for c in cards if c.title], start=1):\n"
     "        ref = str(card.id).lstrip(\"#\")\n"),
]
