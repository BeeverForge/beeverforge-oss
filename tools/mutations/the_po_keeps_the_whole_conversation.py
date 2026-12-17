"""The PO keeps the line of its reasoning (lot 6, slice 1; #1035), proven by breaking it.

THE CLAIMS, and the row that holds each:

  1. THE CONVERSATION IS READ WHOLE, BY ITS KEY, AND A RETRY'S FIRST ANSWER IS NOT IN IT (rows 1-4).
  2. ABOVE THE THRESHOLD THE OLDEST TURNS ARE ONE SUMMARY AND THE THREAD'S NOTES, AND THE CUT ONLY
     MOVES FORWARD; a summary missing or failed costs the turn nothing but reading less, and says
     so (rows 5-12).
  3. THE PROMPT IS CACHE-ORDERED: the conversation sits after the stable blocks and before every
     block that moves, and what was said elsewhere is handed apart from it (rows 13-15).
  4. THE TURN IS MEASURED: the adapter reads the cache, the sink carries it, `meter` writes it, and
     one line per turn says what it spent (rows 16-20).
  5. THE SCRIPTED CONVERSATION CANNOT WRITE: it names its project and its sandbox, the lint refuses
     an assent, the tripwire stops and declines, the conversation is deleted (rows 21-25).
"""

TEST = "tests/test_the_po_keeps_the_whole_conversation.py"
MEASURED = "tests/test_a_turn_is_measured.py"
SCRIPT = "tests/test_the_scripted_conversation_cannot_write.py"

TRANSCRIPT = "beeverforge/memory/transcript.py"
THREAD = "beeverforge/memory/thread.py"
ENGINE = "beeverforge/product/engine.py"
ROLE = "beeverforge/product/role.py"
PROBE = "tools/probe_the_po_dialogue.py"

MUTATIONS = [
    # ── 1. read whole, by the key ──────────────────────────────────────────────────────────────
    ("the role's read is the 300-row window again", TRANSCRIPT,
     "    if whole:\n        try:\n            return Window(turns=of_conversation(",
     "    if False:\n        try:\n            return Window(turns=of_conversation("),

    ("the whole read stops at its first page", TRANSCRIPT,
     "            if len(page) < want or not earlier:\n                break\n",
     "            if True:\n                break\n",
     "tests/test_the_po_keeps_the_whole_conversation.py::"
     "test_a_conversation_longer_than_a_page_is_read_page_by_page"),

    ("a retried turn reads the answer of the attempt that did not finish", TRANSCRIPT,
     '                   and not (excluding_answer_to and str(r.get("role", "")) == "agent"',
     '                   and not (False and str(r.get("role", "")) == "agent"'),

    ("the engine does not say which message it answers", ENGINE,
     '                                      answering=getattr(getattr(ex, "message", None), "id", "")\n'
     '                                      or "")',
     '                                      answering="")'),

    # ── 2. the summary, the cut, the fallback ──────────────────────────────────────────────────
    ("the threshold is the old six thousand characters", THREAD,
     "THRESHOLD = 24_000", "THRESHOLD = 6_000"),

    ("the cut can be pulled back by a writer that read less", THREAD,
     "    if stored is not None and when(cut.through) <= when(stored.through):",
     "    if False:"),

    ("the next summary is written without the last one", THREAD,
     '        before = (f"THE MEMORY SO FAR:\\nSUMMARY:\\n{cut.summary}\\nNOTES:\\n{cut.notes}\\n\\n")',
     '        before = ""'),

    ("what stays verbatim is folded as well", THREAD,
     "    return rest[:first], rest[first:]", "    return rest, rest[first:]"),

    ("a summary in no readable shape is stored as one", THREAD,
     "        parsed = _parse(reply)\n        if parsed is None:",
     "        parsed = _parse(reply) or ('', '')\n        if False:"),

    ("the fallback does not name what it left out", THREAD,
     "    out += transcript._left_out_lines(len(lines), got.left_out)",
     "    out += transcript._left_out_lines(len(lines), (0, 0))",
     "tests/test_the_po_keeps_the_whole_conversation.py::"
     "test_a_summary_that_is_behind_still_names_what_the_tail_left_out"),

    ("with no summary the fallback does not name what it left out", THREAD,
     # RE-PINNED 2026-12-12: the platform's labels follow it (what a yes performed)
     "                                 somebody=somebody, stamp=stamp, left_out=got.left_out,\n",
     "                                 somebody=somebody, stamp=stamp, left_out=(0, 0),\n",
     "tests/test_the_po_keeps_the_whole_conversation.py::"
     "test_with_no_summary_a_tail_that_does_not_fit_names_what_it_left_out"),

    ("a conversation's deletion reads its summary first, and a read that failed deletes nothing",
     THREAD,
     "    sink = deployment_metrics_sink()\n    if isinstance(sink, TicketDeletingSink):\n"
     "        where = transcript._where(project, members=False)\n        if where.marked:\n"
     "            taken",
     "    if read(project, thread) is None:\n        return 0\n"
     "    sink = deployment_metrics_sink()\n    if isinstance(sink, TicketDeletingSink):\n"
     "        where = transcript._where(project, members=False)\n        if where.marked:\n"
     "            taken",
     "tests/test_the_po_keeps_the_whole_conversation.py::"
     "test_a_summary_is_deleted_with_its_conversation_even_when_it_cannot_be_read"),

    ("the deletion does not say how many summaries it took", "beeverforge/product/sessions.py",
     "    summaries = thread.forget(project, conversation)\n",
     "    thread.forget(project, conversation)\n    summaries = 0\n",
     "tests/test_the_po_keeps_the_whole_conversation.py::"
     "test_the_deletion_of_a_conversation_reports_the_summaries_it_took"),

    ("a conversation past the threshold with no summary reads all of it", THREAD,
     "    if _chars(rest) <= threshold:\n        return Reading(cut=cut, verbatim=rest)",
     "    if True:\n        return Reading(cut=cut, verbatim=rest)"),

    ("a turn near the threshold never asks for a summary", ENGINE,
     "    if ex is not None and ex.thread_tail >= thread_memory_headroom():",
     "    if False:"),

    # ── 3. the order of the prompt ─────────────────────────────────────────────────────────────
    ("the conversation sits after the blocks that move, so a cache keeps none of it", ROLE,
     "            parts += sources + bundle + system\n"
     "            if conversation:\n"
     '                parts += ["", conversation]\n'
     "            parts += index + agency + board + mapped + capabilities + blind + glossary + facts\n",
     "            parts += sources + bundle + system\n"
     "            parts += index + agency + board + mapped + capabilities + blind + glossary + facts\n"
     "            if conversation:\n"
     '                parts += ["", conversation]\n'),

    ("what was said elsewhere is joined to the conversation again", ENGINE,
     '    apart = bool(elsewhere) and _accepts(module.answer, "elsewhere")',
     "    apart = False"),

    ("the volatile body carries the conversation a second time", ROLE,
     '            + (f"{elsewhere}\\n\\n" if elsewhere else "")',
     '            + (f"{conversation}\\n\\n" if conversation else "")'),

    # ── 4. measured ────────────────────────────────────────────────────────────────────────────
    ("the adapter does not read what the cache served", "beeverforge/adapters/agent/claude_code.py",
     "        cache_read_tokens=_summed(\n"
     '            results, lambda e: (e.get("usage") or {}).get("cache_read_input_tokens")),',
     "        cache_read_tokens=None,", MEASURED),

    ("the sink reads a stringified cache count as it is, so a rate renders as zero",
     "beeverforge/observability/sqlite_metrics.py",
     '"output_tokens", "cache_read_tokens", "cache_creation_tokens", "prompt_chars",',
     '"output_tokens",', MEASURED),

    ("`meter` does not write what the cache served", ROLE,
     '            cache_read_tokens=getattr(res, "cache_read_tokens", None),',
     "            cache_read_tokens=None,", MEASURED),

    ("`meter` does not count the call for the turn's line", ROLE,
     "    turn_log.note_call(res, prompt_chars=prompt_chars)\n", "    pass\n", MEASURED),

    ("the turn's line is not written where a log reads it", "beeverforge/product/turn_log.py",
     '        log.info("BEEVERFORGE_PRODUCT_TURN project=%s',
     '        log.debug("BEEVERFORGE_PRODUCT_TURN project=%s', MEASURED),

    ("a sqlite file written before the conversation's index is not given one",
     "beeverforge/observability/sqlite_metrics.py",
     "CREATE INDEX IF NOT EXISTS metrics_by_ticket_key ON metrics (pk, kind, ticket, sk);",
     "CREATE INDEX IF NOT EXISTS metrics_by_ticket_old ON metrics (pk, kind, ts, sk);"),

    # ── 5. the scripted conversation cannot write ──────────────────────────────────────────────
    ("the script runs without a named project", PROBE,
     "    if not args.project:\n", "    if False:\n", SCRIPT),

    ("the script runs on a project nobody called a sandbox", PROBE,
     "    if not args.sandbox:\n", "    if False:\n", SCRIPT),

    ("the lint lets an assent through", PROBE,
     "        if why:\n            problems.append(", "        if False:\n            problems.append(",
     SCRIPT),

    ("something staged is neither declined nor stops the run", PROBE,
     "            if staged():\n                decline()\n                report.aborted = (",
     "            if False:\n                decline()\n                report.aborted = (", SCRIPT),

    ("a moved write sequence does not stop the run", PROBE,
     "            if sequence() != before:\n", "            if False:\n", SCRIPT),

    ("the conversation is not deleted when the run ends", PROBE,
     "    finally:\n        delete()\n", "    finally:\n        pass\n", SCRIPT),
]
