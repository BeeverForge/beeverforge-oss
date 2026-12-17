"""A design record cited by its former path is the record where it is now — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_card_that_cites_a_moved_design_record_finds_it.py`:

  1. one rule follows a former path, for a numbered record of the same name and nothing else;
  2. the start check, the builder's brief and the review each follow it, and the builder is told
     nothing is written at the old path;
  3. a card that amends a moved record delivers it where records live;
  4. the move lists the open cards that cite the records and corrects each once, changing the paths
     and nothing the card delivers; a board that could not be read is said.
"""

TEST = "tests/test_a_card_that_cites_a_moved_design_record_finds_it.py"

RECORDS = "beeverforge/product/records.py"
MATERIAL = "beeverforge/runtime/product_material.py"
CONTRACT = "beeverforge/product/contract.py"
CONTEXT = "beeverforge/orchestrator/context.py"
DELIVERY = "beeverforge/product/delivery.py"
CITED = "beeverforge/onboarding/records_cited.py"
MOVE = "beeverforge/onboarding/move_records.py"

MUTATIONS = [
    ("a name two records share is followed to the first", RECORDS,
     "    return found[0] if len(found) == 1 and clean not in held else \"\"\n",
     "    return found[0] if found and clean not in held else \"\"\n"),
    ("a record of another name is followed by its number", RECORDS,
     "    found = [h for h in held if h.startswith(f\"{top}/\") and PurePosixPath(h).name == name]\n",
     "    found = [h for h in held if h.startswith(f\"{top}/\") and number_of(h) == number_of(name)]"
     "\n"),
    ("the start check does not follow a former path", MATERIAL,
     "                    or bool(moved_to(clean, known, records_dir)))\n",
     "                    )\n"),
    ("the tree of a commit does not follow it", MATERIAL,
     "            _REACH[key] = _reach_over(files, records_dir_in(\n"
     "                served, project=getattr(project, \"name\", \"?\")))\n",
     "            _REACH[key] = _reach_over(files)\n"),
    ("a reading of a moved record is no proof", CONTRACT,
     "        if reach.context_repo and reach.context is not None and reach.context(path):\n",
     "        if False:\n"),
    ("the builder is not told where the record is", CONTEXT,
     "             f\"is written at `{was}` in the code repository\" for was, now in records.moved]\n",
     "             f\"is written at `{was}` in the code repository\" for was, now in ()]\n"),
    ("a card that cites a moved record is told to write it in the code repository", CONTEXT,
     "            _with_moved_records_followed(ticket, records), docs_folder",
     "            ticket, docs_folder"),
    ("the review is not handed a record cited by its former path", MATERIAL,
     "    cited = [moved_to(p, held, folder) or p for p in cited if p]\n", ""),
    ("a card that amends a record by its path delivers code", DELIVERY,
     "    r\"|`?(?:\\./)?(?:[\\w.\\-]+/)+\\d{2,6}[-_][\\w.\\-]*\\.(?:md|markdown)\\b)\",\n",
     "    r\")\",\n"),
    ("a path inside a link is written again", CITED,
     "    return (rf\"(?<![\\w/.\\-])(?P<scheme>",
     "    return (rf\"(?P<scheme>"),
    ("citing a record makes the card deliver it", CITED,
     "        after = with_delivers(after, was.kind)\n", "        pass\n"),
    ("a card that writes the record keeps its place in the code repository", CITED,
     "        return with_delivers(after, kind, no_path=True), found\n",
     "        return with_delivers(after, kind), found\n"),
    ("the dry run does not list the cards", MOVE,
     "        out += self._the_cards_that_cite_them()\n", ""),
    ("the move corrects no card", MOVE,
     "    cards = records_cited.correct(project, found.cards, found.former_paths,",
     "    cards = (lambda *a, **k: [])(project, found.cards, found.former_paths,"),
    ("a delivered card is corrected", CITED,
     "        if t.state == \"closed\" or (t.title or \"\").strip() in titles():\n",
     "        if (t.title or \"\").strip() in titles():\n"),
    ("a board that cannot be read is a board where no card cites them", CITED,
     "        raise Unread(f\"the board could not be read: {error}\")\n",
     "        return []\n"),
]
