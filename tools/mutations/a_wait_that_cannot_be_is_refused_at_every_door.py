"""Every door that writes what a card waits for asks the one rule — proven by breaking it.

THE CLAIMS, each held by `tests/test_every_door_that_writes_a_wait_asks_the_one_rule.py`:

  1. the board's edit of a card's text refuses a wait that closes a circle, names the card itself
     or names a card the board does not hold, in the rule's words, and writes nothing;
  2. a card opened with such a fence is not opened;
  3. only what the text adds is judged — a wait the card holds already, however it is spelled, is
     not; words that name no card are no card;
  4. a board that could not be read writes no wait nobody checked.
"""

TEST = "tests/test_every_door_that_writes_a_wait_asks_the_one_rule.py"

CATALOG = "beeverforge/actions/catalog.py"
WRITTEN = "beeverforge/product/waits_written.py"

MUTATIONS = [
    # ── 1. the edit ────────────────────────────────────────────────────────────────────────────
    ("the edit writes a wait nobody asked the rule about", CATALOG,
     "    if sections:\n        bad = await asyncio.to_thread(_its_waits_refused,",
     "    if False:\n        bad = await asyncio.to_thread(_its_waits_refused,"),
    ("a refused wait is answered as unreadable", CATALOG,
     "    return refused(INVALID, said.said, project=proj.name, **named)\n",
     "    return refused(UNAVAILABLE, said.said, project=proj.name, **named)\n"),

    # ── 2. a card opened ───────────────────────────────────────────────────────────────────────
    ("a card is opened with a wait nobody judged", CATALOG,
     "    if bad is not None:\n        return bad\n\n    def _open() -> str:",
     "    if False:\n        return bad\n\n    def _open() -> str:"),

    # ── 3. what the text adds ──────────────────────────────────────────────────────────────────
    ("a wait the card holds already is judged again", WRITTEN,
     "    return [ref for key, ref in out.items() if key not in held]\n",
     "    return list(out.values())\n"),
    ("a card spelled another way is a wait of its own", WRITTEN,
     "        out.setdefault(circles.key(ref, default_repo), ref)\n",
     "        out.setdefault(ref, ref)\n"),
    ("words that name no card are judged as a card", WRITTEN,
     "    return [str(ref) for ref in waits_of(parse_ticket_body(id=\"\", title=\"\", body=text, "
     "repo=\"\"))]\n",
     "    return [str(ref) for ref in parse_ticket_body(id=\"\", title=\"\", body=text, "
     "repo=\"\").depends_on]\n"),
    ("a text that adds no wait reads the board anyway", WRITTEN,
     "    if not new:\n        return None\n",
     "    if False:\n        return None\n"),

    # ── 4. the board ───────────────────────────────────────────────────────────────────────────
    ("a board that could not be read is taken for one with no circle", WRITTEN,
     "    if error:\n        log.warning(\"BEEVERFORGE_WAIT_UNCHECKED",
     "    if False:\n        log.warning(\"BEEVERFORGE_WAIT_UNCHECKED"),
]
