"""The card's record is the truth of what happened; the board says what it shows — proven by
breaking it.

THE CLAIMS, each held by `tests/test_the_record_is_the_truth_and_the_board_says_what_it_shows.py`:

  1. **The board says its window and the total**, on the floor's board and the product area's,
     and pages the rest.
  2. **A card's story is its record's**, complete; what the record does not hold is "not
     recorded"; delivered is the latest move.
  3. **The roles read it**: the product owner role's `record.md`, a card by number.
"""

TEST = "tests/test_the_record_is_the_truth_and_the_board_says_what_it_shows.py"

APP = "beeverforge/api/app.py"
DONE_READ = "beeverforge/floor/delivered.py"
VIEW = "beeverforge/product/board_view.py"
STORY = "beeverforge/lifecycle/story.py"
MODEL = "beeverforge/product/model.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # ── 1. the board says its window and the total ─────────────────────────────────────────────
    ("Done counts what it shows as if it were all", DONE_READ,
     "    return delivered, done_window(len(delivered), delivered_in_all(project),\n",
     "    return delivered, done_window(len(delivered), len(delivered),\n"),

    ("show all is still the last fourteen days", DONE_READ,
     "        if s.ref in shown or (not everything and updated_before(s.updated_at, since)):\n",
     "        if s.ref in shown or updated_before(s.updated_at, since):\n"),

    ("a page past the first starts again from the newest", DONE_READ,
     "    out = found[max(0, offset):] if everything else found\n",
     "    out = found\n"),

    ("a record nobody keeps is counted as none delivered", DONE_READ,
     "    except record.Unrecordable:\n        return None\n    try:\n        return len(story.delivered(",
     "    except record.Unrecordable:\n        return 0\n    try:\n        return len(story.delivered("),

    ("the product area's Done says no total", VIEW,
     "        total, seen = counts.get(name, 0), shown.get(name, 0)\n",
     "        seen = shown.get(name, 0)\n        total = seen\n"),

    ("show all on the product read is still the newest thirty", VIEW,
     "                            everything=bool(show_all),\n",
     "                            everything=False,\n"),

    # the product read counts its own Done column again, which never holds a delivered card
    ("the product read's Done window is its own column's again", VIEW,
     "            \"windows\": windows_of(counts, shown, offset=offset, show_all=show_all,\n"
     "                                  done=window)}\n",
     "            \"windows\": windows_of(counts, shown, offset=offset, show_all=show_all,\n"
     "                                  done={\"shown\": counts[\"done\"], \"total\": counts[\"done\"]})}\n"),

    # ── 2. a card's story is its record's ──────────────────────────────────────────────────────
    ("a reopened card still counts as delivered", STORY,
     "        if str(getattr(move, \"event\", \"\") or \"\") == \"delivered\" \\\n",
     "        if True or str(getattr(move, \"event\", \"\") or \"\") == \"delivered\" \\\n"),

    ("what the record does not hold is said as nothing at all", STORY,
     "    return f\"{label}: {fact.line() if fact is not None else _NOT_RECORDED}\"\n",
     "    return f\"{label}: {fact.line() if fact is not None else ''}\"\n"),

    ("why a card stopped is not read from its ending", STORY,
     "            found[\"stopped\"].append(_fact(row, _why(row) or event, place=place))\n",
     "            found[\"stopped\"].append(_fact(row, event, place=place))\n"),

    ("a failed deploy's run is not linked", STORY,
     "                link=str(deploy.get(\"run_url\") or deploy.get(\"url\") or \"\"), place=place))\n",
     "                link=\"\", place=place))\n"),

    # ── 3. the roles read it ───────────────────────────────────────────────────────────────────
    ("the product owner role is not handed the record", MODEL,
     "        return story.told(record.cards(sink, member.name), project=member.name)\n",
     "        return \"\"\n"),

    # ── 4. the panel draws the core's rows ─────────────────────────────────────────────────────
    ("the story's rows are newest first", STORY,
     "                      if fact is not None), key=lambda item: (item[0], item[1]))\n",
     "                      if fact is not None), key=lambda item: (item[0], item[1]),\n"
     "                     reverse=True)\n"),

    # a fact with no time sorted by its time goes to the top, before the card was even filed
    ("a fact with no time is placed by its time", STORY,
     "                      if fact is not None), key=lambda item: (item[0], item[1]))\n",
     "                      if fact is not None), key=lambda item: (item[3].at, item[1]))\n"),

    ("a row's label is the panel's key, not the core's words", STORY,
     "    return [{\"at\": fact.at, \"kind\": kind, \"label\": words[kind], \"by\": fact.by,\n",
     "    return [{\"at\": fact.at, \"kind\": kind, \"label\": kind, \"by\": fact.by,\n"),

    ("the card read leaves its rows out", CATALOG,
     "                rows=story.rows(told, language=language),\n",
     ""),

    ("the card read says where it is as a key", STORY,
     "    return (card_where(told.where, language=language) if told.where\n",
     "    return (told.where if told.where\n"),
]
