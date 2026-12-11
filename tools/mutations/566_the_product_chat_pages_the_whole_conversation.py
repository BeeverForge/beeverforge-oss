"""The product chat shows a whole conversation, a page at a time, read by its key (#566), proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/566_the_product_chat_pages_the_whole_conversation.py

The panel's catch-up and `product_thread` read `transcript.recent`, the PROMPT's read: the newest
turns within 6,000 characters, out of the product's last 300 rows of every conversation. A person
who reopened a conversation of fourteen turns saw its last four. The claims, each a row:

  1. the store reads ONE conversation by its key (`records_of_ticket`): only that ticket's rows,
     the newest `limit` of them, before the cursor;
  2. `transcript.page` asks the store that can read by key and never walks the product's rows for
     it; reads the product's memory by the one rule of every read — the members' old rows read
     through, a partition's stranger left out; keeps the newest page and hands the cursor of the
     one before, `""` only at the start;
  3. a store without the capability is walked, and pages the same: by the conversation, before
     the cursor;
  4. the panel's socket hands the newest page and its cursor on subscribing, answers `earlier` with
     the page before the cursor it is given, and the page draws a button that asks for it and puts
     the answer above;
  5. `product_thread` takes the cursor and hands back the next one.
"""

TEST = "tests/test_the_product_chat_pages_the_whole_conversation.py"
SINK = "beeverforge/observability/sqlite_metrics.py"
TRANSCRIPT = "beeverforge/memory/transcript.py"
CHAT = "beeverforge/api/product_chat.py"
PANEL = "beeverforge/api/panel.html"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # 1. the store reads one conversation by its key
    # RE-PINNED 2026-10-10 (review of #581): two statements, with and without a cursor, through an
    # index on the row's key
    ("the store reads every conversation of the kind", SINK,
     '                "SELECT data FROM metrics WHERE pk = ? AND kind = ? AND ticket = ? AND sk < ?"',
     '                "SELECT data FROM metrics WHERE pk = ? AND kind = ? AND (ticket = ? OR 1) AND sk < ?"'),
    ("the store ignores the cursor", SINK,
     "        if before:\n            rows = self._query(",
     "        if False:\n            rows = self._query("),
    ("the store keeps the oldest rows, not the newest", SINK,
     '                + live + " ORDER BY sk DESC LIMIT ?",\n                (project, kind, ticket, '
     'before,',
     '                + live + " ORDER BY sk ASC LIMIT ?",\n                (project, kind, ticket, '
     'before,'),
    ("the conversation's index is on the time again, which the planner never reads", SINK,
     "CREATE INDEX IF NOT EXISTS metrics_by_ticket_key ON metrics (pk, kind, ticket, sk);",
     "CREATE INDEX IF NOT EXISTS metrics_by_ticket_key ON metrics (pk, kind, ticket, ts);"),
    ("the cursor is one disjunction again, which no index can range over", SINK,
     '"SELECT data FROM metrics WHERE pk = ? AND kind = ? AND ticket = ? AND sk < ?"\n'
     '                + live + " ORDER BY sk DESC LIMIT ?",\n'
     "                (project, kind, ticket, before, int(time.time()), max(0, limit)))",
     '"SELECT data FROM metrics WHERE pk = ? AND kind = ? AND ticket = ?"\n'
     "                \" AND (? = '' OR sk < ?)\" + live + \" ORDER BY sk DESC LIMIT ?\",\n"
     "                (project, kind, ticket, before, before, int(time.time()), max(0, limit)))"),

    # 2. transcript.page
    # RETIRED 2026-12-09 (lot 6): the walk `page` falls back to is complete now (`scan`), so not
    # asking the store that reads by key returns the same rows, slower - an equivalent mutant.
    ("the members' old partitions are not read through", TRANSCRIPT,
     "        names = tuple(dict.fromkeys((where.key, *where.members))) if where.marked "
     "else (where.key,)",
     "        names = (where.key,)"),
    ("a stranger's rows in the product's partition are read as the product's", TRANSCRIPT,
     # RE-PINNED 2026-12-09 (lot 6): the same rule is written in the whole-conversation read too,
     # so the page's is named by the line it appends to
     "                if not where.marked or mark == where.key or (not mark and name in "
     "where.members):\n                    found.append(row)",
     "                if True:\n                    found.append(row)"),
    ("one row too few is asked, so there is never a page before", TRANSCRIPT,
     "before=before,\n                                              limit=limit + 1):",
     "before=before,\n                                              limit=limit):"),
    ("the oldest of the window is kept, not the newest", TRANSCRIPT,
     "    found = found[-limit:] if limit > 0 else []",
     "    found = found[:limit] if limit > 0 else []"),
    ("the cursor is dropped", TRANSCRIPT,
     '    cursor = str(found[0].get("sk", "") or found[0].get("ts", "")) if more and found '
     'else ""',
     '    cursor = ""'),

    # 3. a store without the capability is walked
    ("the walk ignores the cursor", TRANSCRIPT,
     '\n                 if not before or str(r.get("sk", "")) < before]',
     "]"),
    ("the walk reads every conversation", TRANSCRIPT,
     '            return sorted((r for chunk in scan(project) for r in chunk\n'
     '                           if str(r.get("ticket", "")) == ticket),',
     '            return sorted((r for chunk in scan(project) for r in chunk\n'
     '                           if True),'),

    # 4. the panel's socket and page
    ("the catch-up is the prompt's read again", CHAT,
     "    turns, cursor = transcript.page(project, thread=key, before=before)",
     '    turns, cursor = transcript.recent(project, thread=key, overheard=True), ""'),
    ("the catch-up ignores the cursor it is asked for", CHAT,
     "    turns, cursor = transcript.page(project, thread=key, before=before)",
     "    turns, cursor = transcript.page(project, thread=key)"),
    ("the catch-up does not hand the cursor", CHAT,
     '        fan.release(sub, {"kind": "history", "turns": turns, "staged": sub.staged,\n'
     '                          "earlier": earlier})',
     '        fan.release(sub, {"kind": "history", "turns": turns, "staged": sub.staged})'),
    ("an earlier frame is not answered", CHAT,
     '                elif asked.get("kind") == "earlier":\n'
     "                    await _earlier(asked)\n",
     ""),
    ("an earlier frame is answered with the newest page", CHAT,
     'before=str(asked.get("before") or "")[:256])',
     'before="")'),
    ("the page before is put below what is shown", PANEL,
     "_pc.items=older.concat(_pc.items)",
     "_pc.items=_pc.items.concat(older)"),
    ("the button is built and never drawn", PANEL,
     "?earlier+_pc.items.map(pvMsg)",
     "?_pc.items.map(pvMsg)"),
    ("the catch-up's cursor is not kept", PANEL,
     '    _pc.earlier=m.earlier||"";_pc.asking=false;\n    const named',
     "    _pc.asking=false;\n    const named"),

    # 3b. a reader that must be complete has no ceiling (review of #1058)
    ("a move, an erase and a page stop at the whole-read ceiling", TRANSCRIPT,
     "    ceiling = (sys.maxsize if complete else WHOLE_CEILING) if ceiling is None else ceiling\n",
     "    ceiling = WHOLE_CEILING if ceiling is None else ceiling\n",
     "tests/test_the_product_chat_pages_the_whole_conversation.py::"
     "test_a_conversation_longer_than_the_whole_read_ceiling_is_moved_whole"),
    ("a complete read of a store that ignores the cursor never ends", TRANSCRIPT,
     "            if earlier == before:\n",
     "            if False:\n",
     "tests/test_the_product_chat_pages_the_whole_conversation.py::"
     "test_a_complete_read_of_a_store_that_ignores_the_cursor_ends_instead_of_looping"),
    ("a complete walk says it stops at the newest rows", TRANSCRIPT,
     "            log.info(\"[%s] the store cannot read %s by its key; walking every row of the \"\n"
     "                     \"transcript\", where.key, ticket)\n",
     "            log.info(\"[%s] the store cannot read %s by its key; walking the newest %d rows\",\n"
     "                     where.key, ticket, SCAN_ROWS)\n",
     "tests/test_the_product_chat_pages_the_whole_conversation.py::"
     "test_a_walked_read_that_must_be_complete_does_not_say_it_stops_at_the_newest_rows"),

    # 5. product_thread
    ("product_thread ignores the cursor", CATALOG,
     'transcript.page(proj, thread=key, before=(before or "").strip())',
     "transcript.page(proj, thread=key)"),
    ("product_thread does not hand back the next cursor", CATALOG,
     "turns=rows, earlier=earlier)",
     "turns=rows)"),
    ("product_thread is not offered the cursor", CATALOG,
     'optional=("thread", "before"),',
     'optional=("thread",),'),
]
