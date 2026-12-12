"""The product owner's conversations are kept until a person deletes them (lot 6, section 4.6).

Run:  .venv/bin/python tools/mutate.py tools/mutations/the_pos_conversations_are_kept_for_good.py

THE BOUND: a row is still stamped 180 days, an unset bound is read as a number, a bad one is read
as a number, a bad one is not said.
THE MIGRATION: it changes nothing, leaves the row's own JSON stamped, touches every kind of row,
runs under an operator's bound, and the purge does not run it first.
THE PLACES THAT FORGOT ON THE CONSTANT: the recall index, the product index and the search record
forget without a bound.
THE READS THAT HAD A CEILING: the recall rebuild rereads everything, the scan stops after a page,
repeats or skips a tie, a move copies nothing.
THE DELETE: a store that cannot delete by a key blanks nothing or is read back blank, a product's unmarked delete does nothing, it takes the whole product's rows or another
product's, it leaves the freed pages or the log in the metrics file, the index forgets only the turns
or is not scrubbed.
THE SUMMARY: deleting a conversation leaves its rolling summary, or it is stamped to expire.
THE BACKUP: nothing is pruned, everything is, derived files are archived, the store is not, the
default is another number, the schedule exists with no directory or is never reconciled.
"""

TEST = "tests/test_the_pos_conversations_are_kept_for_good.py"

TRANSCRIPT = "beeverforge/memory/transcript.py"
STORE = "beeverforge/observability/sqlite_metrics.py"
RECALL = "beeverforge/memory/recall.py"
INDEX = "beeverforge/product/index/store.py"
BACKUP = "beeverforge/backup.py"
SCHEDULE = "beeverforge/runtime/temporal/schedule.py"
SESSIONS = "beeverforge/product/sessions.py"
THREAD = "beeverforge/memory/thread.py"

MUTATIONS = [
    ("a conversation row is still stamped a period", TRANSCRIPT,
     "    return None if days is None else int((said + timedelta(days=days)).timestamp())",
     "    return int((said + timedelta(days=180)).timestamp())"),

    ("an unset bound is read as 180 days", TRANSCRIPT,
     "    if not raw:\n        return None\n    try:\n        days = int(raw)",
     "    if not raw:\n        return 180\n    try:\n        days = int(raw)"),

    ("a bound that is not a number is read as 180 days", TRANSCRIPT,
     '                        "for good", CONVERSATION_RETENTION_ENV, raw)\n        return None',
     '                        "for good", CONVERSATION_RETENTION_ENV, raw)\n        return 180'),

    ("a bound that is not a number is not said", TRANSCRIPT,
     "        if raw != _REFUSED_BOUND:", "        if False:"),

    ("the migration changes no row", STORE,
     '" WHERE kind = ? AND expires_at IS NOT NULL", (kind,))',
     '" WHERE kind = ? AND expires_at IS NULL", (kind,))'),

    ("the migration leaves the row's own JSON stamped", STORE,
     "UPDATE metrics SET expires_at = NULL, data = json_set(data, '$.expires_at', NULL)",
     "UPDATE metrics SET expires_at = NULL"),

    ("the migration takes the expiry off every kind of row", STORE,
     '" WHERE kind = ? AND expires_at IS NOT NULL", (kind,))',
     '" WHERE ? IS NOT NULL AND expires_at IS NOT NULL", (kind,))'),

    ("the migration runs under an operator's bound", TRANSCRIPT,
     "    if retention_days() is not None:\n        return 0\n    from beeverforge.observability.registry",
     "    if False:\n        return 0\n    from beeverforge.observability.registry"),

    ("the first purge does not re-stamp first", "beeverforge/runtime/temporal/activities.py",
     "    restamped = await asyncio.to_thread(transcript.keep_forever)",
     "    restamped = 0"),

    ("the recall index forgets with no bound set", RECALL,
     "    forgotten = index.forget_before(cutoff.isoformat()) if cutoff is not None else 0",
     "    forgotten = index.forget_before(datetime(9999, 1, 1, tzinfo=UTC).isoformat())"),

    ("the product index forgets a turn with no bound set",
     "beeverforge/product/index/sync.py",
     "    if bound is None:\n        return\n    cutoff = bound.isoformat()",
     "    cutoff = (bound or now).isoformat()"),

    ("the search record forgets with no bound set", "beeverforge/product/index/retrieval.py",
     "            if cutoff:\n                _forget_old(path, cutoff)",
     '            _forget_old(path, cutoff or "9")'),

    ("a late row older than the index's last line is never read again", RECALL,
     "    since = _overlapping(index.last_ts.get(CONVERSATION, \"\"))\n",
     "    since = index.last_ts.get(CONVERSATION, \"\")\n"),
    ("an index of the old version, with holes, is only topped up", RECALL,
     "INDEX_VERSION = 2\n", "INDEX_VERSION = 1\n"),
    ("an archive is kept one day past the days it was told", BACKUP,
     "        if today - date.fromisoformat(found.group(1)) >= timedelta(days=days):",
     "        if today - date.fromisoformat(found.group(1)) > timedelta(days=days):"),
    ("a backup that cannot be written is a traceback", "beeverforge/cli.py",
     "    except OSError as exc:\n        # a full disk",
     "    except ZeroDivisionError as exc:\n        # a full disk"),
    ("the recall rebuild rereads the whole table every refresh", RECALL,
     '    since = _overlapping(index.last_ts.get(CONVERSATION, ""))\n    added = 0',
     '    since = ""\n    added = 0'),

    ("a scan stops after its first page", TRANSCRIPT,
     "            if len(got) < page:\n                break",
     "            break"),

    ("a scan repeats the row a page ended on", STORE,
     "(ts > ? OR (ts = ? AND sk > ?))", "(ts > ? OR (ts = ? AND sk >= ?))"),

    ("a scan skips the rows that share the moment a page ended on", STORE,
     "(ts > ? OR (ts = ? AND sk > ?))", "(ts > ? OR (ts = ? AND sk > ? AND 0))"),

    ("a move copies nothing", TRANSCRIPT,
     "    found = _rows_of_conversation(project, source, complete=True)\n    sink = deployment_metrics_sink()",
     "    found = []\n    sink = deployment_metrics_sink()"),

    ("a conversation outside a product's own mark is deleted by nothing", TRANSCRIPT,
     "            if not where.marked:\n                erased += sink.delete_ticket(name, TRANSCRIPT_KIND, thread)",
     "            if not where.marked:\n                erased += 0"),

    ("the delete takes the whole product's rows, not the conversation's", STORE,
     '        sql = "DELETE FROM metrics WHERE pk = ? AND kind = ? AND ticket = ?"\n'
     "        args: list = [project, kind, ticket]",
     '        sql = "DELETE FROM metrics WHERE pk = ? AND kind = ? AND ? IS NOT NULL"\n'
     "        args: list = [project, kind, ticket]"),

    ("the delete takes the rows another product wrote", TRANSCRIPT,
     "                erased += sink.delete_ticket(name, TRANSCRIPT_KIND, thread, mark=where.key,\n"
     "                                             unmarked=name in where.members)",
     "                erased += sink.delete_ticket(name, TRANSCRIPT_KIND, thread)"),

    ("deleting a conversation leaves its rolling summary", SESSIONS,
     "    lines, complete = transcript.erase(project, thread=conversation)\n"
     "    summaries = thread.forget(project, conversation)\n",
     "    lines, complete = transcript.erase(project, thread=conversation)\n    summaries = 0\n"),

    ("a summary is stamped with the old retention period", THREAD,
     "    expires = transcript._expiry(datetime.now(UTC))",
     "    expires = int(datetime.now(UTC).timestamp()) + 180 * 86400"),

    ("a blanked line is handed back to whoever reads the conversation", TRANSCRIPT,
     "    said = [t for t in turns if t.text]", "    said = list(turns)"),

    ("a store that cannot delete by a key blanks nothing", TRANSCRIPT,
     '            if not str(extra.get("text", "")).strip():\n                continue\n'
     '            kept = {ERASED_MARK: True, "text": ""}',
     '            if True:\n                continue\n            kept = {ERASED_MARK: True, "text": ""}'),

    ("the delete leaves what it freed in the file", STORE,
     '        with self._connect(write=True) as conn:\n            conn.execute("PRAGMA secure_delete=ON")\n            gone =',
     "        with self._connect(write=True) as conn:\n            gone ="),

    ("the delete leaves the rows in the log", STORE,
     '            checkpoint = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()\n'
     "            if checkpoint and checkpoint[0]:\n"
     '                log.warning("BEEVERFORGE_METRICS_DELETE_PENDING',
     "            checkpoint = None\n            if checkpoint and checkpoint[0]:\n"
     '                log.warning("BEEVERFORGE_METRICS_DELETE_PENDING'),

    ("the index forgets a conversation's turns and keeps what else it holds of it", INDEX,
     '"SELECT DISTINCT grp FROM items WHERE conversation = ?"',
     "\"SELECT DISTINCT grp FROM items WHERE kind = 'turn' AND conversation = ?\""),

    ("the index is not scrubbed after the delete", INDEX,
     "                    self._scrub(con)\n", ""),

    ("an old archive is never removed", BACKUP,
     "        if today - date.fromisoformat(found.group(1)) >= timedelta(days=days):",
     "        if False:"),

    ("the prune removes files it did not write", BACKUP,
     "        if not found or not path.is_file():\n            continue",
     "        if not path.is_file():\n            continue\n        if not found:\n"
     "            path.unlink()\n            continue"),

    ("the derived index and searches are archived too", BACKUP,
     'DERIVED = frozenset({"index", "searches.jsonl", "recall-index.json", "board.json",\n'
     '                     "work-history.json", "delivery"})',
     "DERIVED = frozenset()"),

    ("the archive holds no copy of the metrics store", BACKUP,
     '        take(staged / "metrics.sqlite")\n        report.members.append("metrics.sqlite")',
     '        report.members.append("metrics.sqlite")'),

    ("an archive is kept another number of days by default", BACKUP,
     "DEFAULT_KEEP_DAYS = 30", "DEFAULT_KEEP_DAYS = 7"),

    ("the schedule is created with no directory set", SCHEDULE,
     "    if backup.backup_dir() is None:\n"
     '        return f"no backup scheduled: {backup.BACKUP_DIR_ENV} is not set"\n    client = await connect()',
     "    client = await connect()"),

    ("the schedule is never reconciled at boot", SCHEDULE,
     "    out.append(await ensure_metrics_backup())\n", ""),
]
