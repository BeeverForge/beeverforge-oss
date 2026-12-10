"""The product owner remembers everybody, and keeps what it was told in confidence (lot 6, ADR-0060).

Run:  .venv/bin/python tools/mutate.py tools/mutations/the_po_remembers_everyone_and_keeps_a_confidence.py

THE LOG: a memory row expires, a withdrawn entry or a text that was taken out is learned again, a
correction leaves the old words in the log or loses the entry it only respelled or says ok for a
row the store did not take or half-applies when its tombstone is lost, another person's entry can
be corrected, a forget does not remove, the span a distiller read is not remembered, one digest per
session.
THE INDEX: the schema bump is not the migration, the migration derives no origin or leaves the
conversation lines unread, an item is written with no person or with the wrong origin, a gone entry
stays, a private memory is not private.
WHO FINDS WHAT: another person's private memory is found as the asker's own, the confidence read
shows the asker their own or a card, the memory is read before the index has it.
THE CHECK: a copied run is not caught or the shared exemption is gone, a name is not caught or the
asker's own is, a name is a part of a word, the phrases are not read or are read in one language,
the check reads nothing when it should.
THE TURN: the block is not fed, a card is given in a room or a private view as the product's memory,
the guard is off, the re-ask names no rule, the last run keeps the block, the fallback sends the
failing text.
THE ERASURE: a deleted conversation leaves its memory rows, a project forgotten leaves them, the
recall label says a private conversation exists.
THE DISTILLER: quiet is not half an hour, a name is not scrubbed, a private view is written as the
room's, a reading that failed is marked read, the tick does not read for memory.
THE ROWS: a card is read as everybody's or forgotten as nobody's.
"""

TEST = "tests/test_the_po_remembers_everyone_and_keeps_a_confidence.py"

PEOPLE = "beeverforge/memory/people.py"
STORE = "beeverforge/product/index/store.py"
SYNC = "beeverforge/product/index/sync.py"
SEARCH = "beeverforge/product/index/search.py"
ITEMS = "beeverforge/product/index/items.py"
CONFIDENCE = "beeverforge/product/confidence.py"
ENGINE = "beeverforge/product/engine.py"
REMEMBER = "beeverforge/product/remember.py"
SESSIONS = "beeverforge/product/sessions.py"
FORGET = "beeverforge/product/forget.py"
RECALL = "beeverforge/memory/recall.py"
CATALOG = "beeverforge/actions/catalog.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    # ── the log ────────────────────────────────────────────────────────────────────────────────
    ("a memory row is stamped an expiry", PEOPLE,
     'role=f"{event}-{ident}", expires_at=None, extra={"op": event, "id": ident, **extra}))',
     'role=f"{event}-{ident}", expires_at=1, extra={"op": event, "id": ident, **extra}))'),

    ("an entry withdrawn before is learned again", PEOPLE,
     "    if tomb_hash(person, said) in current.tombstones or ident in current.entries:",
     "    if ident in current.entries:"),

    ("the same words are written twice", PEOPLE,
     "    if tomb_hash(person, said) in current.tombstones or ident in current.entries:",
     "    if tomb_hash(person, said) in current.tombstones:"),

    ("a forget does not remove the entry", PEOPLE,
     "        elif op == FORGET:\n            done.entries.pop(ident, None)",
     "        elif op == FORGET:\n            pass"),

    ("another person's entry can be corrected", PEOPLE,
     "    if old is None or not person or old.person != person:",
     "    if old is None:"),

    ("deleting a conversation leaves its rows in the log", PEOPLE,
     "        sink.delete_ticket(key, KIND, digest)",
     "        pass"),

    ("deleting a conversation forgets every conversation's entries", PEOPLE,
     "    gone = [e for e in state(project).entries.values() if e.conversation == digest]",
     "    gone = [e for e in state(project).entries.values() if e.conversation]"),

    ("forget me forgets everybody", PEOPLE,
     "    gone = [e for e in state(project).entries.values() if e.person == person]",
     "    gone = [e for e in state(project).entries.values() if e.person or True]"),

    ("what a distiller read is not remembered", PEOPLE,
     "            done.spans[conversation] = max(done.spans.get(conversation, \"\"),\n"
     "                                           str(row.get(\"until\") or \"\"))",
     "            done.spans[conversation] = \"\""),

    ("a person is a different digest in each of their conversations", PEOPLE,
     "        return sealed(person_of(key) or owner_of(key))",
     "        return sealed(key)"),

    # ── the index ──────────────────────────────────────────────────────────────────────────────
    ("the schema stays 2, which is the one the migration reads", STORE,
     "SCHEMA_VERSION = 3", "SCHEMA_VERSION = 2"),

    ("the migration derives no origin", STORE,
     "\"ELSE 'product' END WHERE origin_kind = ''\")",
     "\"ELSE 'product' END WHERE origin_kind = 'x'\")"),

    ("the migration leaves the conversation lines unread", STORE,
     "\"WHERE substr(grp, 1, 5) = 'turn:' AND substr(digest, 1, 9) != 'migrated:'\")",
     "\"WHERE substr(grp, 1, 5) = 'zzzz:' AND substr(digest, 1, 9) != 'migrated:'\")"),

    ("an item is written with no person", STORE,
     "item.marked(),\n                 item.person))", "item.marked(),\n                 \"\"))"),

    ("a private conversation's line is marked a room's", ITEMS,
     'origin_kind="private" if is_private(where) else "room", person=person,',
     'origin_kind="room", person=person,'),

    ("a private memory is not private", ITEMS,
     '    private = entry.origin_kind == "private"', "    private = False"),

    ("an entry that is gone stays in the index", SYNC,
     '    known = Index.groups(con, "mem:")\n    with con:\n        gone = [grp for grp in known if grp not in wanted]\n        Index.drop_groups(con, gone)',
     '    known = Index.groups(con, "mem:")\n    with con:\n        gone = []\n        Index.drop_groups(con, gone)'),

    # ── who finds what ─────────────────────────────────────────────────────────────────────────
    ("another person's private memory is found as the asker's own", SEARCH,
     '"OR items.person = ?)")', '"OR items.person != ?)")'),

    ("the confidence read shows the asker their own private views", SEARCH,
     '"AND items.person != ? "', '"AND ? != \'zz\' "'),

    ("the confidence read carries a card", SEARCH,
     "\"AND json_extract(items.extra, '$.scope') = 'product')\")",
     "\"AND json_extract(items.extra, '$.scope') != 'zzz')\")"),

    ("the confidence read does not bring the memory into the index first", CONFIDENCE,
     "    retrieval.refresh_memory(project)\n    row, why", "    row, why"),

    # ── the check ──────────────────────────────────────────────────────────────────────────────
    ("a run of eight words is what makes a reproduction", CONFIDENCE,
     "RUN = 4", "RUN = 8"),

    ("a phrase the shared material uses is a reproduction", CONFIDENCE,
     "            if copied & (private - shared):", "            if copied & private:"),

    ("a name is not looked for", CONFIDENCE,
     "    if names:\n        found =", "    if False:\n        found ="),

    ("a name is a part of a longer word", CONFIDENCE,
     "(?<![\\w.-])(?:{found})(?![\\w-])", "(?:{found})"),

    ("the phrases that say a private conversation took place are not read", CONFIDENCE,
     "    if any(p.search(text) for p in _EXISTENCE_RE):", "    if False:"),

    ("the phrases are read in English only", CONFIDENCE,
     "for patterns in _EXISTENCE.values() for p in patterns)",
     "for patterns in [_EXISTENCE[\"en\"]] for p in patterns)"),

    ("the check reads a product with nothing private in it", CONFIDENCE,
     "    if not text.strip() or not memory.guarded:", "    if not text.strip():"),

    ("the confidence block is not marked", CONFIDENCE,
     "    return \"\\n\".join([HELD_HEADING, HELD_MARKER, *lines, HELD_INSTRUCTION])",
     "    return \"\\n\".join([HELD_HEADING, *lines, HELD_INSTRUCTION])"),

    ("the confidence block holds fifty lines", CONFIDENCE,
     "MAX_LINES = 5", "MAX_LINES = 50"),

    # ── the turn ───────────────────────────────────────────────────────────────────────────────
    ("a card is given in a room", CONFIDENCE,
     "            person_block=person_block(card) if is_private(thread) else \"\",",
     "            person_block=person_block(card),"),

    ("a private view is given as the product's memory", CONFIDENCE,
     "                         if e.scope == people.PRODUCT_SCOPE and e.origin_kind != people.PRIVATE),",
     "                         if e.scope == people.PRODUCT_SCOPE),"),

    ("the turn is not handed the memory", ENGINE,
     "    answer = ask(_with_memory(elsewhere, memory))", "    answer = ask(elsewhere)"),

    ("no reply is checked", ENGINE,
     '    if not getattr(answer, "ok", False) or not memory.guarded:',
     "    if True:"),

    ("the re-ask names no rule", ENGINE,
     '    noted = _with_memory(elsewhere, memory) + "\\n\\n" + confidence.reask_note(verdict.rule)',
     "    noted = _with_memory(elsewhere, memory)"),

    ("the last run keeps the confidence block", ENGINE,
     "    bare = memory.without_confidence()", "    bare = memory"),

    ("the fallback sends the failing text", ENGINE,
     "    return ProductAnswer(ok=True, text=confidence.held_back(ex.lang))",
     "    return last"),

    # ── the erasure ────────────────────────────────────────────────────────────────────────────
    ("deleting a conversation leaves what the role remembered of it", SESSIONS,
     "    memories = people.forget_conversation(project, conversation)", "    memories = 0"),

    ("forgetting a project leaves what the role remembered of it", FORGET,
     '        counts["memory events"] = people.forget_product(where.key)',
     '        counts["memory events"] = 0'),

    ("the recall block says a private conversation exists", RECALL,
     '            where = "an earlier conversation of yours"',
     '            where = "a private conversation"'),

    # ── the distiller ──────────────────────────────────────────────────────────────────────────
    ("a conversation is read only after ten hours of quiet", REMEMBER,
     "QUIET_MINUTES = 30", "QUIET_MINUTES = 600"),

    ("what the model wrote is not scrubbed of names", REMEMBER,
     "        clean = scrub(text, span.people)", "        clean = text"),

    ("a private view is written as the room's", REMEMBER,
     "    origin = people.PRIVATE if private else people.ROOM", "    origin = people.ROOM"),

    ("a reading that failed is marked read", REMEMBER,
     "                report.unread.append(span.digest)\n                continue\n        if reading is not None",
     "                report.unread.append(span.digest)\n        if reading is not None"),

    ("the scheduled tick does not read for memory", ACTIVITIES,
     '    return f"{report.sentence()}; {_remember_conversations(project)}"',
     '    return report.sentence()'),

    # ── the rows ───────────────────────────────────────────────────────────────────────────────
    ("a person reads everybody's memory as their card", CATALOG,
     "        card = await asyncio.to_thread(people.card_of, proj, me)",
     "        card = await asyncio.to_thread(people.live, proj)"),

    ("forget me forgets nobody", CATALOG,
     "            gone = await asyncio.to_thread(people.forget_person, proj, me)",
     "            gone = await asyncio.to_thread(people.forget_person, proj, \"\")"),

    # ── the log: a correction (step 22 fixes) ──────────────────────────────────────────────────
    ("a correction leaves the old words in the log", PEOPLE,
     '    _blank(project, lambda row: row.get("id") == old.id and row.get("op") in (ADD, SUPERSEDE)\n'
     '           and bool(str(row.get("text") or ""))',
     '    _blank(project, lambda row: False and row.get("op") in (ADD, SUPERSEDE)\n'
     '           and bool(str(row.get("text") or ""))'),

    ("a correction leaves no tombstone", PEOPLE,
     '    if not respelled and not _write(project, event=TOMBSTONE, ident=old.id,',
     '    if not _write(project, event=SUPERSEDE, ident="none-" + old.id,'),

    ("a respelling is withdrawn by its own tombstone", PEOPLE,
     "        respelled = new.id == old.id\n", "        respelled = False\n"),

    ("a respelling replaces itself and is dropped when folded", PEOPLE,
     '"replaces": "" if respelled else old.id,', '"replaces": old.id,'),

    ("a correction whose row was not written says ok", PEOPLE,
     "    if not landed:\n        return Corrected(False, reason=NOT_WRITTEN)\n",
     "    if False:\n        return Corrected(False, reason=NOT_WRITTEN)\n"),

    ("a correction whose tombstone was not written says ok", PEOPLE,
     "ticket=NO_CONVERSATION, at=at)\n        return Corrected(False, reason=NOT_WRITTEN)",
     "ticket=NO_CONVERSATION, at=at)\n        pass"),

    ("a correction that lost its tombstone keeps its new words", PEOPLE,
     "            _take_back(project, event=SUPERSEDE, ident=new.id, ticket=old.conversation, at=at)\n",
     "            pass\n"),

    ("a removal that lost its tombstone stays removed", PEOPLE,
     "            _take_back(project, event=FORGET, ident=old.id, ticket=NO_CONVERSATION, at=at)\n",
     "            pass\n"),

    ("a row taken back is still read by the fold", PEOPLE,
     'role=f"{event}-{ident}", expires_at=None, extra={"op": TAKEN_BACK, "id": ident}))',
     'role=f"{event}-{ident}-x", expires_at=None, extra={"op": TAKEN_BACK, "id": ident}))'),

    ("the asker's own name is a leak", CONFIDENCE,
     "    names = {_flat(s) for who in memory.names for s in _spelled(who)} - own",
     "    names = {_flat(s) for who in memory.names for s in _spelled(who)}"),

    ("a name is looked for as it is written, accents and all", CONFIDENCE,
     "(?:{found})(?![\\w-])\", _flat(text)):", "(?:{found})(?![\\w-])\", text):"),

    ("the names the registry gives a person are not looked for", CONFIDENCE,
     "            names=frozenset(n for e in others if e.by\n                            for n in (e.by, *aliases_of(project, e.by))))",
     "            names=frozenset(e.by for e in others if e.by))"),

    # ── the erasure: the summaries and the failure of one erasure (step 22 fixes) ───────────────
    ("the rolling summaries of a partition named outright are kept", FORGET,
     '    counts["conversation summaries"] = thread.forget_product(where.key)\n    if where.marked:',
     '    if where.marked:\n        counts["conversation summaries"] = thread.forget_product(where.key)'),

    ("the store's capability is not checked before the transcript goes", FORGET,
     "    _sink()\n    try:\n        rows = transcript.forget(where)", "    try:\n        rows = transcript.forget(where)"),

    ("a memory erasure that fails stops the other erasures", SESSIONS,
     "        memory_failed = exc\n", "        raise\n"),

    ("a memory erasure that fails is not raised at the end", SESSIONS,
     "    if memory_failed is not None:\n        raise memory_failed\n", ""),

    # ── step 23 fixes: false positives, a lost forget row, the elsewhere path, the instruction ──
    ("an ordinary 'em particular' is read as a private conversation", CONFIDENCE,
     "    \"pt-BR\": (r\"\\b(?:dit[oa]s?|",
     "    \"pt-BR\": (r\"\\bem particular\\b|\\b(?:dit[oa]s?|"),

    ("an 'em particular' a comma away from a verb of saying is read as a private conversation",
     CONFIDENCE,
     '              r"\\s+em particular\\b",',
     '              r"[^.!?\\n]{0,24}\\bem particular\\b",'),

    ("an edit longer than an entry keeps is cut and said kept as written", CATALOG,
     "    if not forget_all and len(\" \".join(str(text or \"\").split())) > people.TEXT_CHARS:\n",
     "    if False:\n"),

    ("a private message is read as a private conversation", CONFIDENCE,
     "r\"\\bprivate (?:conversation|chat|talk)s?\\b\"", "r\"\\bprivate (?:conversation|chat|talk|message)s?\\b\""),

    ("forget me that lost a row says done", PEOPLE,
     "    if lost:\n", "    if False:\n"),

    ("a correction the store did not take is reported as a missing entry", CATALOG,
     "            if not corrected.ok and corrected.reason == people.NOT_WRITTEN:\n",
     "            if False:\n"),

    ("the memory block is not carried in `elsewhere` to a module that takes it", ENGINE,
     "            **({\"elsewhere\": carried} if apart and carried else {}),",
     "            **({}),"),

    ("the held block does not ask the role to raise a conflict", CONFIDENCE,
     "view on this and offer to bring the people together - without a name, a date or a place.\")",
     "view on this.\")"),
]
