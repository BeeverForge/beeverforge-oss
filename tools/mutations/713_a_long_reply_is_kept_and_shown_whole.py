"""#713: a long product-role reply is kept and shown whole — on the page, after a reload and in the
role's own copy of the conversation — and where a bound must stay, the cut is marked, and where.

THREE CLAIMS:

  1. **Stored whole.** `record` keeps a turn up to `TEXT_CEILING` (64,000), not the old 8,000.
  2. **Read back whole.** The role's window takes the arriving message out BEFORE its budget, and
     keeps its own latest reply whole past it.
  3. **Never cut silently.** A turn cut when stored carries `cut`, and every reader shows where;
     turns the prompt's budget leaves out are named under the block's heading (ADR-0056).
"""

TEST = "tests/test_a_long_reply_is_kept_and_shown_whole.py"

TRANSCRIPT = "beeverforge/memory/transcript.py"
ENGINE = "beeverforge/product/engine.py"

_T = TEST + "::"
WHOLE = _T + "test_a_twelve_thousand_character_reply_is_shown_whole_after_a_reload"
TRANSLATE = _T + "test_the_role_reads_its_whole_last_reply_back_when_asked_to_translate_it"
BEHIND = _T + "test_the_role_reads_its_last_reply_whole_behind_a_later_message"
CUT = _T + "test_a_reply_past_the_storage_ceiling_is_marked_where_it_was_cut"
LEFT_OUT = _T + "test_turns_the_prompts_budget_leaves_out_are_named"

MUTATIONS = [
    # ── 1. stored whole ───────────────────────────────────────────────────────────────────────
    ("the raw log cuts a turn at 8,000 characters again", TRANSCRIPT,
     "TEXT_CEILING = 64_000\n", "TEXT_CEILING = 8_000\n", WHOLE),

    # ── 2. read back whole ────────────────────────────────────────────────────────────────────
    ("the arriving message is not taken out of the role's window", TRANSCRIPT,
     '                   and not (excluding and str(r.get("ts", "")) == excluding)),',
     "                   ),", TRANSLATE),

    ("the role's latest reply is dropped behind a later short line", TRANSCRIPT,
     "        if full and at != last_reply:\n", "        if full:\n", BEHIND),

    ("the role's read-back does not ask to keep its latest reply whole",
     "beeverforge/memory/thread.py",
     # RE-PINNED 2026-12-09 (lot 6): the role's read is `thread.reading`, whose fallback is the
     # budget that keeps it
     "    kept, left_turns, left_chars = transcript._budgeted(rest, threshold, keep_last_reply=True)",
     "    kept, left_turns, left_chars = transcript._budgeted(rest, threshold, keep_last_reply=False)",
     "tests/test_the_po_keeps_the_whole_conversation.py::"
     "test_a_reply_longer_than_the_threshold_is_kept_whole_behind_a_later_line"),

    ("the role's read-back no longer hands the arrival to its window", ENGINE,
     # RE-PINNED 2026-12-09 (lot 6): the read is the whole conversation, by its key
     "                                      excluding=arrival_ts, whole=True,",
     '                                      excluding="", whole=True,', TRANSLATE),

    # ── 3. never cut silently ─────────────────────────────────────────────────────────────────
    ("a turn past the ceiling is cut silently, with no mark on the row", TRANSCRIPT,
     '        stored[CUT_MARK] = {"kept": TEXT_CEILING, "of": len(text)}\n',
     "        pass\n", CUT),

    ("a cut turn is read without the line saying where it was cut", TRANSCRIPT,
     "    if text and isinstance(cut, dict):\n", "    if False:\n", CUT),

    ("the block does not name the turns its budget left out", TRANSCRIPT,
     "if turns else []\n", "if False else []\n", LEFT_OUT),

    ("the read-back does not hand what its window left out to the block",
     "beeverforge/memory/thread.py",
     # RE-PINNED 2026-12-09 (lot 6): what the read left out is `thread.reading`'s, handed to the
     # block by `thread.render` — the row cuts that hand-over
     # RE-PINNED 2026-12-12: the platform's labels follow it (what a yes performed)
     "                                 somebody=somebody, stamp=stamp, left_out=got.left_out,\n",
     "                                 somebody=somebody, stamp=stamp, left_out=(0, 0),\n",
     LEFT_OUT),

    ("the window counts nothing it left out", TRANSCRIPT,
     "            left_turns, left_chars = left_turns + 1, left_chars + len(turn.text)\n",
     "            pass\n", LEFT_OUT),
]
