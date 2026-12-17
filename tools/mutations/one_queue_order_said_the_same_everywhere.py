"""One queue order, said the same everywhere — proven by breaking it.

THE CLAIMS, each held by `tests/test_one_queue_order_is_said_the_same_everywhere.py`:

  1. **One order**: the pickup and every reader of the queue ask `pickup_order.start_order`, over
     the pickup column as the pickup reads it (board order, with the project's labels) — never the
     tracker's listing, which put the card queued last first.
  2. **One numbering**: `pickup_order.places` numbers the cards that will start, from 1, and gives
     a card that waits for a card still open no number and what it waits for.
  3. **Everything says it**: the board read, the Tech Lead's queue, the product owner role's board
     and the asks to queue and to reorder.
  4. **A number means "starts in that place"**: a card the pickup holds back for carrying none of
     the project's `pickup_requires_any` has no number, and every reader says why, in the pickup's
     own words — the queue read, the board read, the Tech Lead's queue, the product owner role's
     board, the asks, and the sentence after a confirmed queue.
"""

TEST = "tests/test_one_queue_order_is_said_the_same_everywhere.py"

ORDER = "beeverforge/runtime/pickup_order.py"
SIGHT = "beeverforge/techlead/sight.py"
BOARD = "beeverforge/product/board_view.py"
ASKS = "beeverforge/product/techlead_asks.py"
MODEL = "beeverforge/product/model.py"
CATALOG = "beeverforge/actions/catalog.py"
CONFIRM = "beeverforge/product/confirm.py"
QUEUE = "beeverforge/product/queue.py"
MODULE = "beeverforge/product/module.py"
WAITS = "beeverforge/runtime/waits.py"

MUTATIONS = [
    # ── 1. one order ───────────────────────────────────────────────────────────────────────────
    ("the queue is read in the tracker's order again, not the pickup column's", SIGHT,
     "    if column is None:\n        log.info(\"BEEVERFORGE_QUEUE_BOARD_ORDER",
     "    column = None\n    if column is None:\n        log.info(\"BEEVERFORGE_QUEUE_BOARD_ORDER"),

    ("the start order ignores what a card of the column waits for", ORDER,
     "    return ordered(column, priority, waits_on=waits_in_column(refs, read))\n",
     "    return ordered(column, priority, waits_on={})\n"),

    ("the start order ignores the project's pickup priority", ORDER,
     "    return ordered(column, priority, waits_on=waits_in_column(refs, read))\n",
     "    return ordered(column, [], waits_on=waits_in_column(refs, read))\n"),

    ("a closed card left in the column is read as queued", SIGHT,
     "        if str(getattr(ticket, \"state\", None) or \"open\").lower() == \"open\":\n"
     "            read[ref] = ticket\n",
     "        read[ref] = ticket\n"),

    # ── 2. one numbering ───────────────────────────────────────────────────────────────────────
    # re-pinned 2026-12-14: a circle of waits holds its cards like any other wait
    ("a card that waits for a card of the column is numbered", ORDER,
     '            d for d in written if _key(d) in in_column or _key(d) in elsewhere))\n',
     '            d for d in written if _key(d) in elsewhere))\n'),

    ("a card that waits for a card open elsewhere is numbered", ORDER,
     "    elsewhere = ({_key(ref) for ref in open_elsewhere} | closed) - set(in_column)\n",
     "    elsewhere = closed - set(in_column)\n"),

    # RETIRED 2026-12-14: they are held, on purpose, as the pickup holds them; the reversed
    # claim is in `no_circle_of_waits_is_filed_nor_started.py`

    # re-pinned 2026-12-14: with the circle it is in
    ("a card that waits keeps its line's number", ORDER,
     "        if held or lacks or turned:\n            circle = ",
     "        if held or lacks or turned:\n            number += 1\n            circle = "),

    # ── 3. everything says it ──────────────────────────────────────────────────────────────────
    ("the board read numbers the column by its line", BOARD,
     "        card[\"position\"] = None if place is None else place.position\n",
     "        card[\"position\"] = columns[\"todo\"].index(card) + 1\n"),

    ("the board read does not say what a card waits for", BOARD,
     "        card[\"held_by\"] = [] if place is None else [_shown(w) for w in place.held_by]\n",
     "        card[\"held_by\"] = []\n"),

    ("the queue does not count a card open elsewhere", SIGHT,
     "                 places(order, read, open_elsewhere=open_elsewhere,\n",
     "                 places(order, read,\n"),

    ("the Tech Lead's queue numbers by its line", SIGHT,
     "        number = getattr(place, \"position\", line) if place is not None else (\n"
     "            line if places is None else None)\n",
     "        number = line\n"),

    ("the role's board leaves the queue out", MODEL,
     "        lines += _queue_lines(board)\n",
     ""),

    # RE-PINNED on the integration tree: the read back runs in a thread, as every read of the
    # world in the asks does (the review of #1059)
    ("an ask answers the index of the list it wrote, not the order read back", ASKS,
     # RE-PINNED 2026-12-13: a read that fails after the move is not "I changed nothing"
     "    place, _read = await asyncio.to_thread(_place_after, world, ref)\n"
     "    held = [_shown(d) for d in getattr(place, \"held_by\", ())]\n",
     "    place = type(\"P\", (), {\"position\": new.index(ref) + 1, \"held_by\": ()})()\n"
     "    held = [_shown(d) for d in getattr(place, \"held_by\", ())]\n"),

    ("the live world keeps the queue it read before it wrote the order", CATALOG,
     "        self._queue = None\n        return await asyncio.to_thread(self._place_one, ref, "
     "anchor)\n",
     "        return await asyncio.to_thread(self._place_one, ref, anchor)\n"),

    # RE-PINNED 2026-12-14: what starts next is the whole queue read back, under what was written
    ("the role's reply after a queue says what was approved and not the order the cards start",
     CONFIRM,
     "        out += \"\\n\" + (queueing.queue_said(project, lang, about=landed)\n"
     "                       or queueing.say(\"unread\", lang))\n",
     "        pass\n"),

    ("an ask about one card writes the whole computed list onto the board", ASKS,
     "    move = getattr(world, \"move\", None)\n",
     "    move = None\n"),

    ("\"before\" places the card at the top of the column, not right before the other", CATALOG,
     "            anchor = column[at - 1] if at > 0 else None\n",
     "            anchor = None\n"),

    ("which cards are queued is listed in the tracker's order again", QUEUE,
     "    out.todo = sorted(out.todo, key=ref_sort_key)\n",
     ""),

    ("the role's queue proposal takes the queued cards in the tracker's order", MODULE,
     "        return sight.in_the_order_they_start(found, list(queued))\n",
     "        return list(queued)\n"),

    # ── 4. a card held back for a label has no number, and every reader says why ─────────────
    ("a card held back for a label is numbered as if it started", ORDER,
     "        lacks = tuple((needs_label or {}).get(ref, ()) or ())\n",
     "        lacks = ()\n"),

    ("the queue read reads the labels only for a pickup priority", SIGHT,
     "            or list(getattr(project, \"pickup_requires_any\", None) or [])):\n",
     "            or False):\n"),

    ("the queue read hands the numbering no card held back for a label", SIGHT,
     "                        needs_label=lacking_a_label(column, required), turned_away=turned), "
     "why,\n",
     "                        needs_label={}, turned_away=turned), why,\n"),

    # RE-PINNED on the integration tree: the board draws the queue's own numbering
    # (`Queue.places`), so the labels a card lacks reach it from there
    ("the board read drops which labels a card held back for one lacks", BOARD,
     "        lacks = () if place is None else tuple(place.needs_label)\n",
     "        lacks = ()\n"),

    ("the board read does not say why a card has no number", BOARD,
     "        card[\"held_back\"] = said_needs_label(lacks) if lacks else None\n",
     "        card[\"held_back\"] = None\n"),

    ("the Tech Lead's queue gives a card held back for a label a number", SIGHT,
     "                else f\"no number: it {said_needs_label(lacks)}\" if lacks\n",
     ""),

    ("the product owner role's board drops why a card has no number", MODEL,
     "                    \"needs_label\": list(getattr(place, \"needs_label\", ()) or ()),\n",
     "                    \"needs_label\": [],\n"),

    ("the product owner role's board numbers a card held back for a label", MODEL,
     "        elif card.get(\"needs_label\"):\n",
     "        elif False:\n"),

    ("an ask about a card held back for a label answers as if it will start", ASKS,
     "    lacks = list(getattr(place, \"needs_label\", ()) or ())\n",
     "    lacks = []\n"),

    # RE-PINNED on the integration tree: the confirmation and the role read the start order from
    # `sight.in_the_order_they_start`, where a card with no number goes after those that start
    ("the sentence after a confirmed queue names first a card the pickup holds back", SIGHT,
     "    started = [r for r in named if getattr(found.place(r), \"position\", None) is not None]\n",
     "    started = list(named)\n"),

    # ── a value that is not a card reference is never shown as a card ─────────────────────────
    # re-pinned 2026-12-13: the list is read in one place (`contracts.refs.read_entries`)
    ("a sentence in depends_on is shown as a card", "beeverforge/contracts/refs.py",
     "            named = card_named(entry, keys)\n",
     "            named = card_named(entry, keys) or str(entry)\n"),

    ("a card is held by what is not a card", ORDER,
     "        written = waits_of(read.get(ref))\n",
     "        written = [str(d) for d in (getattr(read.get(ref), \"depends_on\", None) or [])]\n"),

    ("a value that is not a card is said on every read", WAITS,
     "        if (where, text) not in _SAID_NOT_A_CARD:\n",
     "        if True:\n"),

    ("a value that is not a card is not said", WAITS,
     "            log.warning(\"%s card=%s value=%r — what it waits for holds words that name no card: \"\n",
     "            log.debug(\"%s card=%s value=%r — what it waits for holds words that name no card: \"\n"),

    ("the value is quoted whole", WAITS,
     "            cut = text if len(text) <= QUOTED_NOT_A_CARD else text[:QUOTED_NOT_A_CARD] + \"…\"\n",
     "            cut = text\n"),
]
