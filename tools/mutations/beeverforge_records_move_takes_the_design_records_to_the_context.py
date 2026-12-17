"""`beeverforge records move` takes a project's design records to its product's context repository
(T7, MOVE) — proven by breaking it.

THE CLAIMS, each held by `tests/test_beeverforge_records_move_takes_the_design_records_to_the_
context.py`:

  1. **A dry run by default**, naming every record, where it goes and what cites it in both
     repositories, the card that will be filed, and every citing file of the code repository that
     stays, grouped — the tests that open a moved file as failing until adapted; writing nothing.
  2. **The context first, in one commit**: ids and file names kept, each record saying where it
     came from, recorded as moved.
  3. **The code repository by ONE CARD of the project** (2026-12-12, in place of a pull request):
     filed through its door into the backlog, the Tech Lead's, saying it delivers code, with the
     pointer's words, the manifest's one edit, every citing file grouped, and three criteria each
     with its proof; what can refuse it is asked before anything is written.
  4. **Idempotent**, and **a conflict writes nothing**.
  5. **A project with no context repository is refused.**
  6. **While it is half done a record is read once**, from the context repository.
"""

TEST = "tests/test_beeverforge_records_move_takes_the_design_records_to_the_context.py"

MOVE = "beeverforge/onboarding/move_records.py"
CARD = "beeverforge/onboarding/records_card.py"
CLI = "beeverforge/cli.py"
VIEW = "beeverforge/product/documents_view.py"

MUTATIONS = [
    # ── 1. a dry run ─────────────────────────────────────────────────────────────────────────────
    ("the dry run applies", MOVE,
     "        if not apply_it:\n            return found, None\n", ""),

    # RE-PINNED 2026-12-12: each file is read once now (`_scan`), the context repository's after
    # the code's
    ("what cites a record in the context repository is not read", MOVE,
     "                cited[i].append(f\"{found.context_repo}: {rel}\")\n",
     "                pass\n"),

    ("the dry run does not say a card will be filed", MOVE,
     "            out.append(f\"`--apply` files ONE card in {self.project} for the builder: \"\n",
     "            out.append(f\"`--apply` proposes the rest in {self.project}: \"\n"),

    ("the tests that open a moved file are not named", MOVE,
     "        opened = (opened_by(text, found.moves, found.folder_from, path=rel)\n"
     "                  if kind == TESTS else [])\n",
     "        opened = []\n"),

    ("a test that opens the records' folder is not seen", MOVE,
     "    return [f\"{folder.strip('/')}/\"] if patter"
     "n is not None and pattern.search(code) else []\n",
     "    return []\n"),

    ("a test that names a record in a comment is taken for one that opens it", MOVE,
     "              if _a_path_in(code, m.source) or _"
     "a_path_in(code, PurePosixPath(m.source).name)]\n",
     "              if m.source in text or PurePosixPath(m.source).name in text]\n"),

    ("a moved record is listed among the files to adapt", MOVE,
     "        if rel in moved or rel == found.pointer:\n            continue",
     "        if False:\n            continue"),

    ("the citing files are not grouped by kind", MOVE,
     "            getattr(citing, kind).append(rel)\n",
     "            citing.source.append(rel)\n"),

    # ── 2. the context ───────────────────────────────────────────────────────────────────────────
    ("a moved record does not say where it came from", MOVE,
     "            target.write_text(_with_moved_from(text, origin), encoding=\"utf-8\")\n",
     "            target.write_text(text, encoding=\"utf-8\")\n"),

    ("a moved record is not recorded as moved", MOVE,
     "        provenance.record(key, m.dest, by=\"the factory\", source=provenance.MOVED, "
     "title=m.title,\n",
     "        provenance.record(key, m.dest, by=\"the factory\", source=provenance.DELIVERED, "
     "title=m.title,\n"),

    # ── 3. the code repository: one card ────────────────────────────────────────────────────────
    # RETIRED 2026-12-12: "no pointer is left where the records were" and "the manifest's declared
    # documents do not follow the records" — the command no longer writes the code repository; the
    # card carries the pointer's words and the manifest's edit, held by the two rows below
    ("the card does not give the pointer's words", CARD,
     "             pointer(found, day=day, language=language).rstrip(\"\\n\"), \"```\", \"\",\n",
     "             \"\", \"```\", \"\",\n"),

    ("the card does not give the manifest's edit", CARD,
     "    manifest = (said[\"manifest\"].format(glob=found.glob, **keys) if found.manifest_after\n",
     "    manifest = (\"\" if found.manifest_after\n"),

    ("apply files no card", MOVE,
     "    filed = records_card.file(project, found, context_commit=written.ref, tracker=tracker,\n"
     "                              board=board)\n",
     "    filed = records_card.Filed(ok=True)\n"),

    ("the card is filed in the queue, where it would start by itself", CARD,
     "    key = State.BACKLOG.value\n",
     "    key = State.TODO.value\n"),

    ("the card is filed beside its door — never placed", CARD,
     "                           facts={\"column\": key if board is not None else \"\",\n",
     "                           facts={\"column\": \"\",\n"),

    ("the card does not say it delivers code", CARD,
     "    front = [\"---\", 'deliverable: \"code\"', 'delivers: \"code\"', \"depends_on: []\",\n",
     "    front = [\"---\", 'deliverable: \"code\"', \"depends_on: []\",\n"),

    ("a criterion carries no proof", CARD,
     "             f\"proves_with: {json.dumps(proves_with(found))}\", \"---\"]\n",
     "             \"---\"]\n"),

    ("the suite's proof is a gate the project does not have", CARD,
     "            return f\"gate:{name}\"\n",
     "            return \"gate:browser\"\n"),

    ("the card is nobody's decision", CARD,
     "             f\"{DECIDED_BY}: {json.dumps(TECH_"
     "LEAD)}\", f\"{DECIDED_AT}: {json.dumps(at)}\",\n",
     "             f\"{DECIDED_AT}: {json.dumps(at)}\",\n"),

    ("the card's objective names the records' folder — the start check reads a document card",
     CARD,
     "            \"file named there where they were, set `docs.records: context` in `{manifest}`, "
     "and \"\n",
     "            \"file in `{folder_from}/`, set `docs.records: context` in "
     "`{manifest}`, and \"\n"),

    ("the card is written in English to every project", CARD,
     '    return {key: pick({lang: said[key] for lang, said in _CARD.items() if key in said}, language)\n',
     '    return {key: _CARD["en"][key]\n'),

    ("the manifest's edit drops what follows the records' line", MOVE,
     "    edited = \"\".join([*lines[:found], f\"{indent}records: context\\n\", "
     "*lines[found + 1:]])\n",
     "    edited = \"\".join([*lines[:found], f\"{indent}records: context\\n\"])\n"),

    # ── 4. idempotent, and a conflict writes nothing ─────────────────────────────────────────────
    ("a second run files a second card", CARD,
     "    if ref:\n        return _made_whole(project, found, ref, context_commit=context_commit, "
     "tracker=tracker,\n                           board=board)\n",
     ""),

    ("a board that would start the card by itself is asked after the context is written", MOVE,
     "        why = records_card.held(tracker, board)\n",
     "        why = \"\"\n"),

    ("a tracker that cannot be reached is not said", MOVE,
     "    if tracker is None:\n        return Moved(ok=False, detail=(",
     "    if False:\n        return Moved(ok=False, detail=("),

    ("records already there are committed again", MOVE,
     "        if rc == 0:\n            return \"\", _ALREADY_FILED\n", ""),

    ("a record already there as it is is moved again", MOVE,
     "            return ((THERE, \"\") if same else\n",
     "            return ((MOVE, \"\") if same else\n"),

    ("a record whose id is taken is moved over it", MOVE,
     "        if number is not None and number in self.by_number:\n",
     "        if False:\n"),

    ("a conflict does not stop the move", MOVE,
     "    if found.conflicts:\n        return Moved(ok=False, detail=(",
     "    if False:\n        return Moved(ok=False, detail=("),

    ("a project whose forge is this machine is cloned and moved — somebody's checkout",
     CLI,
     "    if move_records.is_this_machine(project):\n",
     "    if False:\n"),

    # ── 4b. a half-done move says so, and a re-run finishes it ───────────────────────────────────
    ("a half-done move is shown as a fresh one", MOVE,
     "        if self.half_done:\n            out.append(",
     "        if False:\n            out.append("),

    # RE-PINNED 2026-12-12: the code half is a card, asked of the tracker
    ("the dry run never asks for the card that finishes the move", MOVE,
     "            found.card, found.card_url = _the_card(tracker, found)\n", ""),

    ("the half-done dry run does not name the card", MOVE,
     "            if self.card:\n                out.append(f\"  Not done: card {self.card} takes "
     "them out of {self.code_repo}\"\n",
     "            if False:\n                out.append(f\"  Not done: card {self.card} takes "
     "them out of {self.code_repo}\"\n"),

    ("a move whose card was not filed is not said as not done", MOVE,
     "        out.append(f\"✗ not done: {self.detail}\")\n", ""),

    ("a move whose code half failed does not say it holds the records twice", MOVE,
     "        out.append(f\"  {found.code_repo} still holds the {n} record(s), so the project has "
     "them \"\n"
     "                   f\"twice. Run {rerun} again to finish: nothing is written twice, and the "
     "card \"\n"
     "                   f\"is filed once.\")\n",
     ""),

    ("a move whose card was not filed ends as done", CLI,
     "    if not (moved.ok and moved.card) and (moved.context_commit or not moved.ok):\n",
     "    if not moved.context_commit and not moved.ok:\n"),

    # ── 4c. a file it cannot read ────────────────────────────────────────────────────────────────
    ("a manifest it cannot read is not refused by name", MOVE,
     "        found.refused = (f\"`{found.manifest_path}` of {code_repo} could not be read \"\n"
     "                         f\"({_first_line(exc)}) — nothing to plan from\")\n"
     "        return found\n",
     "        raise\n"),

    ("a product file it cannot read is taken for the default folder", MOVE,
     "    if docs is None and unread and \"is missing from the repository root\" not in unread:\n",
     "    if False:\n"),

    ("the manifest edit calls a manifest it cannot read one that does not load once edited",
     MOVE,
     "        return \"\", f\"it cannot be read: {_first_line(exc)}\"\n",
     "        return \"\", f\"it does not load as a manifest once edited ({_first_line(exc)})\"\n"),

    # ── 5. no context repository ─────────────────────────────────────────────────────────────────
    ("a project with no context repository is not refused", MOVE,
     "    if not docs:\n        return Plan(project=name, code_repo=code_repo, context_repo=\"\", "
     "refused=(\n",
     "    if False:\n        return Plan(project=name, code_repo=code_repo, context_repo=\"\", "
     "refused=(\n"),

    # ── 6. while it is half done, a record is read once ──────────────────────────────────────────
    ("a record held in both places is listed twice in Documents", VIEW,
     "             if r[\"file\"] not in moved and (not q or _found(r, r[\"text\"], q))]\n",
     "             if not q or _found(r, r[\"text\"], q)]\n"),

    # ── 7. only records move; nothing written over, nothing followed through a link ────────────
    ("the folder's index is moved as a record", MOVE,
     "        not_moved = _not_a_record(p.name, number)\n",
     "        not_moved = \"\"\n"),

    ("an unnumbered note is moved as a record", MOVE,
     "    if number is None:\n        return (\"not a numbered record",
     "    if False:\n        return (\"not a numbered record"),

    ("what is left where it is is not said", MOVE,
     "        out += [f\"  · left where it is: {path} — {why}\" for path, why in self.left]\n",
     ""),

    ("the card does not say what is left where it is", CARD,
     "             *_left(found, said),\n",
     ""),

    ("a record that is a link is followed and moved", MOVE,
     "        if p.is_symlink():\n            # NEVER FOLLOWED",
     "        if False:\n            # NEVER FOLLOWED"),

    ("the citing scan reads through a link", MOVE,
     "        if rel in skip or (checkout / rel).is_symlink():\n",
     "        if rel in skip:\n"),

    ("a records folder of the context that is a link is planned into", MOVE,
     "    if (Path(context) / folder).is_symlink():\n",
     "    if False:\n"),

    ("a records folder that became a link is written through", MOVE,
     "        if (tmp / found.folder_to).is_symlink():\n",
     "        if False:\n"),

    ("the write does not ask again — a record pushed after the plan is written over", MOVE,
     "            if state == CONFLICT:\n                log.warning(",
     "            if False:\n                log.warning("),

    # ── 8. a card whose words were not written ─────────────────────────────────────────────────
    ("a card whose words were not written is taken as whole", CARD,
     "        if is_whole(tracker.get_ticket(ref)):\n",
     "        if True:\n"),

    ("a card the board did not place is said as placed", CARD,
     "    if placed:\n        return \"\"\n    log.warning(\"BEEVERFORGE_RECORDS_CARD_NOT_PLACED",
     "    return \"\"\n    log.warning(\"BEEVERFORGE_RECORDS_CARD_NOT_PLACED"),

    ("a card whose words could not be written again is said as whole", CARD,
     "    if lost:\n        log.warning(\"BEEVERFORGE_RECORDS_CARD_NOT_WRITTEN",
     "    if False:\n        log.warning(\"BEEVERFORGE_RECORDS_CARD_NOT_WRITTEN"),
]
