"""A builder reads the product's design records where they live (T7, READ) — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_builder_reads_the_products_design_records_where_they_live
.py`, and the one about a product that keeps none there by the WRITE file:

  1. **They are lent** with the product's material, from the folder the product declares, when it
     is there — never from a box that could not open it.
  2. **The cited are whole and first**: the card, its requirement and its documents are read for
     what they cite; a cited record is never cut and never left out by the budget.
  3. **Every other is named**, by title and path, the ones past the reading bound counted.
  4. **The review is handed the same.**
  5. **A record moved is read once**, from the context repository.
  6. **A manifest that says they are in the context repository says so when none were lent.**
"""

TEST = "tests/test_a_builder_reads_the_products_design_records_where_they_live.py"
WRITE = "tests/test_a_document_card_is_delivered_into_the_context_repository.py"

MATERIAL = "beeverforge/runtime/product_material.py"
RECORDS = "beeverforge/product/records.py"
CONTEXT = "beeverforge/orchestrator/context.py"
BASE = "beeverforge/adapters/agent/base.py"
MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    # ── 1. lent ──────────────────────────────────────────────────────────────────────────────────
    ("the records' folder is never read from what was lent", MATERIAL,
     "        material.records_dir = records_dir_in(dest, project=name)\n", ""),

    ("a folder the product declares and does not have is taken for its records", MATERIAL,
     "    return folder if (Path(root) / folder).is_dir() else \"\"\n",
     "    return folder\n", WRITE),

    ("a box that could not open what it was lent is handed records", MATERIAL,
     "            or material.unread or not material.records_dir):\n",
     "            or not material.records_dir):\n"),

    # RE-PINNED 2026-12-12: the records are read where every pass opens the product in its box
    ("the run is never handed the records it was lent", MACHINE,
     "        self._the_box_reads_the_product(ticket, ws)\n"
     "        self._lent_records = self._the_records_lent(ticket)\n",
     "        self._the_box_reads_the_product(ticket, ws)\n"
     "        self._lent_records = None\n"),

    # ── 2. cited, whole and first ────────────────────────────────────────────────────────────────
    ("the requirement the card executes is not read for what it cites", MATERIAL,
     "    texts.append(material.requirement_text or (records.read_lent(root, "
     "material.requirement_path)\n"
     "                                               if material.requirement_path else \"\"))\n",
     ""),

    ("the card's documents are not read for what they cite", MATERIAL,
     "    texts += [records.read_lent(root, rel) for rel in getattr(ticket, \"relevant_docs\", "
     "None) or ()]\n", ""),

    ("a record is cited by any number that starts like its own", RECORDS,
     "            rf\"(?!\\d)\", text, re.IGNORECASE):\n",
     "            rf\"\", text, re.IGNORECASE):\n"),

    ("a cited record is cut like any other", CONTEXT,
     "                text=record.text, chars_on_disk=len(record.text), cited=True)))\n",
     "                text=record.text[:8000], chars_on_disk=len(record.text), cited=True)))\n"),

    ("the budget may leave a cited record out", BASE,
     "    droppable = [i for i, d in enumerate(documents) if not (d.pinned or d.cited)]\n",
     "    droppable = [i for i, d in enumerate(documents) if not d.pinned]\n"),

    ("the cited records are rendered after the project's constraints", BASE,
     "    if records:\n        # WHOLE AND FIRST (T7): the product's design records this card, its "
     "requirement or its\n        # documents cite\n        declared += [\"\", "
     "RECORDS_CITED_HEADING] + records\n    if constraints:\n        declared += [\"\", \"### "
     "Constraints (ADRs — must not be violated)\"] + constraints\n",
     "    if constraints:\n        declared += [\"\", \"### Constraints (ADRs — must not be "
     "violated)\"] + constraints\n    if records:\n        declared += [\"\", "
     "RECORDS_CITED_HEADING] + records\n"),

    # ── 3. every other named ─────────────────────────────────────────────────────────────────────
    ("the records not cited are not named", CONTEXT,
     "        records_index=records_index(records),\n",
     "        records_index=[],\n"),

    # re-pinned 2026-12-14: after the ones the card names where they were
    ("a record is named without its title", CONTEXT,
     '    lines += [f"`{records.open_at(r)}` — {r.title}" for r in records.others]\n',
     '    lines += [f"`{records.open_at(r)}`" for r in records.others]\n'),

    ("the records past the reading bound are not counted", CONTEXT,
     "    if records.not_read:\n        lines.append(",
     "    if False:\n        lines.append("),

    # ── 4. the review ────────────────────────────────────────────────────────────────────────────
    ("the review is handed no record of the context repository", MACHINE,
     "                           records=getattr(self, \"_lent_records\", None))\n",
     "                           records=None)\n"),

    ("the review is not told the records it is not handed", CONTEXT,
     # re-pinned: the entry is handed to the one fitting the records and the guidelines share
     "                named=_records_named(records))\n",
     "                named=[])\n"),

    ("the budget leaves the review's cited record out", CONTEXT,
     "    kept: set[int] = {i for i, d in enumerate(documents) if d.cited}\n",
     "    kept: set[int] = set()\n"),

    # ── 5. moved, read once ──────────────────────────────────────────────────────────────────────
    ("a record moved to the context repository is read twice", CONTEXT,
     # re-pinned for #1008: `inlined_document_bytes` carries the same `if` line for its own read
     "        if p.name in moved:\n"
     "            _dropped(trace, \"docs.constraints\", relative, REPLACED,\n",
     "        if False:\n"
     "            _dropped(trace, \"docs.constraints\", relative, REPLACED,\n"),

    # ── 6. never silently ────────────────────────────────────────────────────────────────────────
    ("records in the context repository are warned about as no records at all",
     "beeverforge/policy/conformance.py",
     "    if not manifest.docs.constraints and manifest.docs.records != \"context\":\n",
     "    if not manifest.docs.constraints:\n"),

    ("a pass runs without the records its manifest says are in the context, silently", CONTEXT,
     "    if getattr(manifest.docs, \"records\", None) == \"context\" and records is None:\n",
     "    if False:\n"),

    # ── 7. every pass reads the records where they live (2026-12-12) ─────────────────────────────
    ("only the run reads the records — a repair and a review read again are handed none",
     MACHINE,
     "        self._the_box_reads_the_product(ticket, ws)\n"
     "        self._lent_records = self._the_records_lent(ticket)\n",
     "        self._the_box_reads_the_product(ticket, ws)\n"
     "        if not hasattr(self, \"_delivery\"):\n"
     "            self._lent_records = None\n"
     "        else:\n"
     "            self._lent_records = self._the_records_lent(ticket)\n",
     "tests/test_a_builder_reads_the_products_design_records_where_they_live.py::"
     "test_a_repair_pass_is_briefed_and_re_reviewed_with_the_records_it_was_lent"),

    ("a review read again is never lent the product", MACHINE,
     "        self._lend_the_product(ticket, at=self._lent_to_the_run(ticket), a_run=False)\n",
     ""),

    ("a pass hands on the records a previous pass of its runner was lent", MACHINE,
     "        self._the_box_reads_the_product(ticket, ws)\n"
     "        self._lent_records = self._the_records_lent(ticket)\n",
     "        self._the_box_reads_the_product(ticket, ws)\n"
     "        self._lent_records = self._the_records_lent(ticket) or getattr(\n"
     "            self, \"_lent_records\", None)\n"),

    # ── 8. an unreadable context repository is never "no records folder" (2026-12-12) ───────────
    ("an unreadable context is read as keeping no records — the card is built as code",
     "beeverforge/product/delivery.py",
     "    if context and not records_dir and unread and _the_folder_decides(card):\n",
     "    if False:\n"),

    ("a card that asks for no record stops too", "beeverforge/product/delivery.py",
     "    said = str(getattr(card, \"delivers\", \"\") or \"\").strip().lower()\n"
     "    if said == CODE:\n        return False\n",
     "    return True\n"),

    ("the run is never told the context repository was unread", MACHINE,
     "                              unread=str(getattr(material, \"repository_unread\", \"\") "
     "or \"\"))\n",
     "                              unread=\"\")\n"),

    ("the run builds a card whose delivery could not be decided", MACHINE,
     "                return self._hold(ticket, owner, str(exc), JobState.ON_HOLD, branch=branch,\n"
     "                                  hold_cause=ENVIRONMENT)\n",
     "                self._delivery = Delivery()\n"),

    ("a repository that could not be read is not told apart from a box that could not open it",
     "beeverforge/runtime/product_material.py",
     "    material.repository_unread = why\n",
     ""),
]
