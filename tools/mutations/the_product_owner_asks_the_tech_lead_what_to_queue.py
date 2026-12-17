"""The product owner sees the board and asks the Tech Lead what to queue and in which order
(#1032).

The claims, each held by a test this plan cuts under:

  - a backlog card carries the start check's verdict, and a card nobody checked is not called
    ready; a queued card carries its place and what it waits for;
  - the Tech Lead queues a ready card and refuses one that is not ready, with the plain reason; a
    check only a person can settle is put to the person first;
  - a reorder is refused when the card would go before one it waits for (or after one that waits
    for it), and is otherwise applied on the side the person asked for;
  - every request is kept, closed once answered, listed newest first and bounded; an ask is "in
    flight" only while it is recent;
  - (second review of #1059) a request whose ref the ledger cuts is still closed; the world's
    blocking reads run off the event loop; an answer of the record never moves a backlog card; the
    board read never raises;
  - a card the start check cleared without the project's checks is not queued, not drawn as
    ready and not said "ready to start" in the Tech Lead's pack, and a card it cleared with them
    still is.
"""

TEST = "tests/test_the_product_owner_asks_the_tech_lead_what_to_queue.py"
ASKS = "beeverforge/product/techlead_asks.py"
ASK_FIRST = "beeverforge/runtime/temporal/asks.py"
VIEW = "beeverforge/product/board_view.py"
CATALOG = "beeverforge/actions/catalog.py"
SIGHT = "beeverforge/techlead/sight.py"
CONVERSATION = "beeverforge/techlead/conversation.py"

MUTATIONS = [
    ("the start check is skipped, and a card that cannot start is queued", ASKS,
     "    if verdict is not None:\n"
     "        return await asyncio.to_thread(_refused, world, ticket, verdict)\n",
     "    pass\n"),

    ("a problem only a person can settle is never put to the person", ASKS,
     "    if not (set(verdict.kinds) & PERSON_KINDS):\n",
     "    if True:\n"),

    ("a reorder is never checked against what the card waits for", ASKS,
     "    broken = _violation(new, waits, ref)\n",
     "    broken = None\n"),

    ("a dependency is read backwards, and a card goes before the one it waits for", ASKS,
     "if at is not None and at > here and",
     "if at is not None and at < here and"),

    ("`after` puts the card before the other one", ASKS,
     "    at = rest.index(other) + (0 if side == \"before\" else 1)\n",
     "    at = rest.index(other)\n"),

    ("a request is never closed, and stays open for ever", ASKS,
     "        world.write_ledger(closing)\n",
     "        pass\n"),

    ("an ask stays in flight for ever", ASKS,
     "        if timedelta(0) <= age <= timedelta(minutes=IN_FLIGHT_MINUTES):\n",
     "        if timedelta(0) <= age:\n"),

    ("the requests are listed oldest first", ASKS,
     "key=lambda x: x.ts,\n                  reverse=True)",
     "key=lambda x: x.ts,\n                  reverse=False)"),

    ("the list of requests is not bounded", ASKS,
     "    for loop in mine[:max(1, min(int(limit), MAX_LISTED))]:\n",
     "    for loop in mine:\n"),

    ("a card nobody checked is called ready", VIEW,
     "            card[\"ready\"], card[\"reason\"] = None, \"\"\n",
     "            card[\"ready\"], card[\"reason\"] = True, \"\"\n"),

    ("a card the check refused is called ready", VIEW,
     "            card[\"ready\"] = verdict is None\n",
     "            card[\"ready\"] = True\n"),

    ("a queued card says it waits for nothing", VIEW,
     "        card[\"waits_for\"] = waits.get(card[\"ref\"], [])\n",
     "        card[\"waits_for\"] = []\n"),

    ("a queued card has no place", VIEW,
     "        card[\"position\"] = None if place is None else place.position\n",
     "        card[\"position\"] = 0\n"),

    ("the finished cards are not bounded", VIEW,
     "    columns[\"done\"] = placed_done[:MAX_DONE]\n",
     "    columns[\"done\"] = placed_done\n"),

    ("the queue is chained from the wrong card, and the order is not the one asked", CATALOG,
     "            previous = str(ref)\n        forget_board(self.proj.name)\n",
     "            previous = None\n        forget_board(self.proj.name)\n"),

    ("a board that will not place a card is read as having placed it", CATALOG,
     "                return False, techlead_asks.why_not_moved(\"n"
     "ot-placed\", self.language, card=ref)\n"
     "            previous",
     "                continue\n"
     "            previous"),

    # ── a check that did not run is not a yes (review of #1059) ─────────────────────────────
    ("a card whose start check did not run is queued as if it were ready", CATALOG,
     "            return techlead_asks.unchecked(card, self.language)\n"
     "        if found[ref] is not None:\n",
     "            return found.get(ref)\n"
     "        if found[ref] is not None:\n"),

    ("an unchecked card is asked about, as if only a person could settle it", ASKS,
     "    if UNCHECKED in verdict.kinds:\n        return _answer(False, \"not-ready\", reason)\n",
     "    pass\n"),

    ("the ledger subject of a request is as long as the ref it was given", ASKS,
     "    row = open_loop(TL_REQUEST, _cut(_bare(card), 40),",
     "    row = open_loop(TL_REQUEST, _bare(card),"),

    # ── second review of #1059 ──────────────────────────────────────────────────────────────
    ("a request is closed by the ref it was given, and a cut or spaced ref is never closed", ASKS,
     "                       if x.kind == TL_REQUEST and x.about == ident), None)\n",
     "                       if x.kind == TL_REQUEST and x.subject == _bare(card)\n"
     "                       and x.about == ident), None)\n"),

    ("the start check, a blocking read of the world, runs on the event loop", ASKS,
     "    verdict = await asyncio.to_thread(world.verdict, ticket)\n",
     "    verdict = world.verdict(ticket)\n"),

    ("the live world lets an ask park a card that is still in the backlog", CATALOG,
     ", park=False)\n",
     ")\n"),

    ("what the record settles parks a backlog card and answers it back to TO-DO", ASK_FIRST,
     "    if not to_person:\n        if not park:\n",
     "    if not to_person:\n        if False:\n"),

    ("the board read raises when its stage map cannot be read", VIEW,
     "    except Exception as exc:  # noqa: BLE001 — the stage map, the tracker, the check: a reader "
     "degrades\n",
     "    except ZeroDivisionError as exc:  # noqa: BLE001\n"),

    # -- a card cleared without the project's checks is not "ready" (upstream #1059, fourth round)
    ("a card the check cleared without the project's checks is queued as ready", CATALOG,
     "        if not asked or ref not in found or ref not in judged:",
     "        if not asked or ref not in found:"),
    ("the queue request does not ask the check which verdicts are conclusive, so no card is ever "
     "queued", CATALOG,
     "                                   siblings=[*self.todo(), card], judged=judged)",
     "                                   siblings=[*self.todo(), card])"),
    # RE-PINNED 2026-12-14: the board takes the conclusive verdicts alone from `sight.checked`
    ("the board draws as ready a card the check cleared without the project's checks", SIGHT,
     "    return Checked({ref: v for ref, v in verdicts.items() if ref in judged}, cards,\n",
     "    return Checked(dict(verdicts), cards,\n"),
    ("the board read does not say that cards went unchecked", VIEW,
     "    if found.unjudged:\n        gaps.append(", "    if False:\n        gaps.append("),
    ("the board read does not ask the check which verdicts are conclusive, so no card is ever "
     "ready", SIGHT,
     "                            siblings=[*todo, *cards], judged=judged)",
     "                            siblings=[*todo, *cards])"),
    ("the pack says ready to start of a card the check could not judge", SIGHT,
     '                   else "ready to start" if judged is None or ref in judged\n',
     '                   else "ready to start" if True\n'),
    ("the pack is rendered without what the check judged", CONVERSATION,
     "                                               places=queue.places, unread=unread,\n"
     "                                               judged=judged),",
     "                                               places=queue.places, unread=unread),"),
    ("the pack does not ask the check which cards it judged, so no card is ever ready to start",
     CONVERSATION,
     "                                          language=language, judged=judged) if cards else []",
     "                                          language=language) if cards else []"),
]
