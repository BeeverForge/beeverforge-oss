"""The reply that files a document names what it filed, live and from history — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_filing_reply_names_what_it_filed.py`:

  1. **The reply**: a yes that files carries `filed: [{id, name, cards}]` on its `Reply` — the id
     the Documents rows give, the title the person agreed to, the cards it was cited on.
  2. **Its row, and the turn read back**: the transcript row records it; the history returns it.
  3. **The frame**: the `reply` frame always carries `filed`, `[]` when nothing was filed.
  4. **The click**: the clicked yes records the same on its row.
"""

TEST = "tests/test_a_filing_reply_names_what_it_filed.py"

ENGINE = "beeverforge/product/engine.py"
CONFIRM = "beeverforge/product/confirm.py"
TRANSCRIPT = "beeverforge/memory/transcript.py"
CHAT = "beeverforge/api/product_chat.py"

MUTATIONS = [
    ("the turn forgets what the yes filed", ENGINE,
     '    ex.filed = list(getattr(said, "filed", ()) or ex.filed)\n',
     "    ex.filed = []\n"),

    ("the row records nothing it filed", TRANSCRIPT,
     "            extra[FILED_MARK] = filed_rows(filed)\n",
     "            pass\n"),

    ("the turn read back drops what it filed", TRANSCRIPT,
     "                filed=tuple(filed_rows(extra.get(FILED_MARK))),\n",
     "                filed=(),\n"),

    ("the reply frame drops what it filed", CHAT,
     # RE-PINNED 2026-12-12: what a yes performed follows it on the frame
     '                    "filed": filed_rows(reply.get("filed")),\n',
     '                    "filed": [],\n'),

    ("the history turn drops what it filed", CHAT,
     '             **({"filed": [dict(f) for f in getattr(t, "filed", ())]}\n',
     '             **({"filed": []}\n'),

    ("the click records nothing it filed", CONFIRM,
     # RE-PINNED 2026-12-12: what the click performed follows it on the row
     '                              asks=asks, filed=getattr(sentence, "filed", None),\n',
     "                              asks=asks, filed=None,\n"),

    ("a card is named when the filing was not cited on it", CONFIRM,
     "    on = [card] if (cited is not None and cited.ok) else []\n",
     "    on = [card] if card else []\n"),

    ("the id is the path, not the Documents id", CONFIRM,
     '    return Filings(said, filed=[{"id": doc_id(f.path), "name": f.title or f.name or f.path,',
     '    return Filings(said, filed=[{"id": f.path, "name": f.title or f.name or f.path,'),

    ("the name is the file's, not the title the person agreed to", CONFIRM,
     '    return Filings(said, filed=[{"id": doc_id(f.path), "name": f.title or f.name or f.path,',
     '    return Filings(said, filed=[{"id": doc_id(f.path), "name": f.name or f.path,'),
]
