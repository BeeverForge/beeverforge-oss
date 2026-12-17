"""A card that another card already waits for by its title cannot be written to wait for that card.

THE CHECK: the one rule every door asks (`waits_written.a_wait_refused`) judges the board with the
card being written in it, its title and text as written, through the board's own reading of a wait
on a title (`circles.of_the_board`).
"""

TEST = "tests/test_a_wait_on_a_cards_title_closes_its_circle_too.py"
WRITTEN = "beeverforge/product/waits_written.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("the board is judged without the card being written", WRITTEN,
     "    written = _as_written(tickets, me, title, after, default_repo=default_repo)\n",
     "    written = list(tickets)\n"),
    ("a new card is not added to the board it is judged on", WRITTEN,
     "    if not found:\n        out.append(Ticket(number=number, title=title, body=after))\n",
     "    if False:\n        out.append(Ticket(number=number, title=title, body=after))\n"),
    ("an edited card is judged under the title it had", WRITTEN,
     "        out.append(Ticket(number=str(t.number), title=title or str(getattr(t, \"title\", "
     "\"\") or \"\"),\n",
     "        out.append(Ticket(number=str(t.number), title=str(getattr(t, \"title\", \"\") or "
     "\"\"),\n"),
    ("a card opened is not told its own title", CATALOG,
     "                                  named=f\"“{name}”\", title=name)\n",
     "                                  named=f\"“{name}”\")\n"),
    ("an edit is not told the title it gives the card", CATALOG,
     "        return renamed, sections, before, wanted_title if renamed else (current.title or "
     "\"\")\n",
     "        return renamed, sections, before, current.title or \"\"\n"),
]
