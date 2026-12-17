"""The sandbox check of 2026-12-13, proven by breaking it — a review wrote that it could not check what a
design record quoted from the note its card cites, and passed the criterion about that note.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/every_review_reads_the_documents_the_card_cites.py

THE CLAIMS, each held by `tests/test_every_review_reads_the_documents_the_card_cites.py`:

  1. **Every review is handed the documents' text**: the run's, a repair's, one read again and one
     of documents alone; the requirement at the card's pin, what the card lists, what a criterion
     needs; read by the platform, cut and bounded, each said.
  2. **At the commit the run that built the change was lent**, the head only when that one is gone,
     and said; a person's pass reads what they filed since; a review read again is no run.
  3. **A criterion whose proof needs a document nobody could read is not passed**, by what the card
     says it needs, and it is not read a second time for it.
  4. **A document the card's own words name is handed over too** (2026-12-14: the source note was in
     the text and in a criterion, and in no field), after what the card declares; unread, it holds
     the criterion that names it and no other.
"""

TEST = "tests/test_every_review_reads_the_documents_the_card_cites.py"

MACHINE = "beeverforge/orchestrator/machine.py"
MATERIAL = "beeverforge/runtime/product_material.py"
DOCUMENTS = "beeverforge/review/documents.py"
BASE = "beeverforge/adapters/reviewer/base.py"
CLAUDE = "beeverforge/adapters/reviewer/claude_code.py"

MUTATIONS = [
    # ── 1. handed to every review ──────────────────────────────────────────────────────────────
    ("a review is told nothing of the documents the card cites", MACHINE,
     "        if not review_input.documents:\n"
     "            review_input = review_input.model_copy(update=self._documents_for_review())\n", ""),

    ("the reviewer's prompt leaves them out", CLAUDE,
     "        parts.extend(document_sections(ri.documents, ri.documents_at))\n", ""),

    # re-pinned 2026-12-14: a record cited by its former path is read too
    ("only what the card lists is read, not what a criterion needs", MATERIAL,
     '            if found.scheme == "context" or (found.scheme in ("code", "path")\n'
     '                                             and moved_to(found.target, held, folder)):\n', '            if False:\n'),

    ("the requirement the card executes is not among them", MATERIAL,
     "    cited: list[str] = [material.requirement_path] if material.requirement_path else []\n",
     "    cited: list[str] = []\n"),

    ("the requirement is read at the head, not as the card pins it", MATERIAL,
     "            text, why = _requirement_lent(material), \"\"\n",
     "            text, why = _text_of_a_document(project, here, path)\n"),

    ("a file of the code repository is a document unread", MATERIAL,
     "                (mine := _inside(Path(code_root), path)) is not None and mine.is_file()):\n"
     "            continue\n",
     "                (mine := _inside(Path(code_root), path)) is not None and mine.is_file()):\n"
     "            pass\n"),

    ("a document is cut and nobody is told", BASE,
     "\" if d.left_out else \"\") + \"\\n\"\n", "\" if False else \"\") + \"\\n\"\n"),

    ("the documents of one review have no bound", MATERIAL,
     "        if not why and min(len(text), REVIEW_DOCUMENT_MAX) > left:\n", "        if False:\n"),

    # ── 2. at the run's commit ─────────────────────────────────────────────────────────────────
    ("a review read again reads the documents as they are now", MACHINE,
     "        self._lend_the_product(ticket, at=self._lent_to_the_run(ticket), a_run=False)\n",
     "        self._lend_the_product(ticket, a_run=False)\n"),

    ("a review read again is recorded as the card's run", MACHINE,
     "        self._lend_the_product(ticket, at=self._lent_to_the_run(ticket), a_run=False)\n",
     "        self._lend_the_product(ticket, at=self._lent_to_the_run(ticket))\n"),

    ("a red check's repair reads the documents as they are now", MACHINE,
     "        self._lend_the_product(ticket, at=\"\" if human else self._lent_to_the_run(ticket))\n",
     "        self._lend_the_product(ticket)\n"),

    ("a pass a person asked for never reads what they filed since", MACHINE,
     "        self._lend_the_product(ticket, at=\"\" if human else self._lent_to_the_run(ticket))\n",
     "        self._lend_the_product(ticket, at=self._lent_to_the_run(ticket))\n"),

    ("the head is lent in silence when the run's commit is gone", MATERIAL,
     "        elif at:\n            material.note =",
     "        elif False:\n            material.note ="),

    # ── 3. not passed on what nobody read ──────────────────────────────────────────────────────
    ("a criterion passes on a document nobody could read", MACHINE,
     "        return without_the_unread(settled, ticket.acceptance_criteria,\n"
     "                                  getattr(self, \"_read_for_review\", ()), "
     "self._held_for_documents)\n",
     "        return settled\n"),

    ("a document that was not lent is left out in silence", MATERIAL,
     "            out.append(ProductDocument(path=path, unread=material.unread or \"nothing was lent\",\n"
     "                                       declared=path in declared))\n"
     "            continue\n", "            continue\n"),

    ("a criterion that says it needs another document is held too", DOCUMENTS,
     "                        if d not in named and any(d.path.lower() in n for n in said)]\n",
     "                        if d not in named]\n"),

    ("a criterion a test proves is held for a document it never needed", DOCUMENTS,
     "    if proof is not None and proof.kind != READING:\n        return named\n", ""),

    ("a document named by a criterion's own words holds nothing", DOCUMENTS,
     "    if proof is not None and proof.kind != READING:\n        return named\n",
     "    if proof is not None and proof.kind != READING:\n        return []\n"),

    ("a criterion held for a document is read a second time", MACHINE,
     "        if set(plan_of(result).unread) <= getattr(self, \"_held_for_documents\", set()):\n",
     "        if False:\n"),

    # ── 4. named in its words ──────────────────────────────────
    ("a document the card's words name is not handed to the review", MATERIAL,
     "    for path in dict.fromkeys([*declared, *_named_in_words(ticket, material, code_root)]):\n",
     "    for path in declared:\n"),

    ("a file of the code named in words is a document of the product", MATERIAL,
     "            if at >= 0 and not (code_root is not None and any(\n",
     "            if at >= 0 and not (False and any(\n"),

    ("a name two documents carry is read as one of them", MATERIAL,
     "names[name.casefold()] == 1 else \"\"", "True else \"\""),

    ("a longer file name is read as the document's", MATERIAL,
     "        if re.match(r\"[\\w\\-]|\\.\\w\", after) or re.search(r\"[\\w.\\-]$\", before):\n",
     "        if False:\n"),

    ("a filed document that is gone is left out in silence", MATERIAL,
     "            found.setdefault(gone.group(), gone.start())\n", "            pass\n"),

    ("a document named in passing holds every reading", DOCUMENTS,
     "    return [d for d in unread if d.declared or d in named]\n", "    return list(unread)\n"),
]
