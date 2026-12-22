"""One card read without its board, its thread counted and paged (#66), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/66_a_card_is_read_without_its_board.py

The claims, each a row:

  1. the card read does not inline its comments: it carries their count, and a long thread answers
     within a fixed size;
  2. a thread that could not be read stays `None`, not `0` (never a claim nobody looked);
  3. a project with no board returns no readable card;
  4. the reference is cleaned as the action layer cleans it, and a non-reference is a 400;
  5. a product credential reads the cards of a project with a product role;
  6. the comments read pages by its cursor and its limit;
  7. a cursor this read did not give and a limit outside its bound are a 400;
  8. the contract's routes table names the card read and its paged thread;
  9. a thread read that raised is unreadable, never a 500.
"""

TEST = "tests/test_a_card_is_read_without_its_board.py"

APP = "beeverforge/api/app.py"
CONTRACT = "docs/reference/the-front-end-api.md"

MUTATIONS = [
    ("the card read inlines its comments again", APP,
     "    return _card_detail(tracker, clean, project=proj, board=board, with_comments=False)\n",
     "    return _card_detail(tracker, clean, project=proj, board=board, with_comments=True)\n"),

    ("a thread that could not be read is counted as zero", APP,
     "        detail[\"comments_count\"] = None if thread is None else len(thread)\n",
     "        detail[\"comments_count\"] = 0 if thread is None else len(thread)\n"),

    ("a card with no board is not read", APP,
     "    return _card_detail(tracker, clean, project=proj, board=board, with_comments=False)\n",
     "    if board is None:\n"
     "        return {\"ref\": clean, \"readable\": False, \"title\": \"\", \"body\": \"\"}\n"
     "    return _card_detail(tracker, clean, project=proj, board=board, with_comments=False)\n"),

    ("the reference is not cleaned before it is read", APP,
     "    clean, problem = _clean_ref(ref)\n",
     "    clean, problem = (ref or \"\").strip(), \"\"\n"),

    ("a product credential is not let into the card read of its project", APP,
     "    if found is None:\n        found = _PRODUCT_CARD_READ.match(path)\n",
     "    if found is None:\n        return False\n"),

    ("a comments page ignores its cursor", APP,
     "    page = thread[offset:offset + limit]\n",
     "    page = thread[:limit]\n"),

    ("a comments page's next cursor does not advance", APP,
     "        \"next_cursor\": str(after) if after < total else \"\",\n",
     "        \"next_cursor\": str(offset) if after < total else \"\",\n"),

    ("the comments limit bound is not enforced", APP,
     "    if limit < 1 or limit > CARD_COMMENTS_PAGE_MAX:\n",
     "    if False:\n"),

    ("a cursor beyond the thread is accepted", APP,
     "    if cursor and not (0 < offset < total):\n",
     "    if False:\n"),

    ("a thread read that raised becomes a 500", APP,
     "    try:\n"
     "        return tracker.comments(ref)\n"
     "    except Exception:  # noqa: BLE001 — an unreadable thread is an answer, not a 500\n"
     "        log.info(\"could not read the comments on %r — the thread is unreadable\", ref,\n"
     "                 exc_info=True)\n"
     "        return None\n",
     "    return tracker.comments(ref)\n"),

    ("the contract's routes table loses the card read", CONTRACT,
     "| GET | `/api/v1/cards/{project}/{ref}` | floor; product, for a project with a product "
     "role | one card as the board's drawer reads it — no board, no other card, and its comments "
     "counted rather than inlined |\n",
     ""),
]
