"""A card that delivers a document delivers it into the product's context repository (T7, WRITE)
— proven by breaking it.

THE CLAIMS, each held by `tests/test_a_document_card_is_delivered_into_the_context_repository.py`
or, for the job and the start check, `tests/test_the_documents_a_card_delivers_are_filed_by_its_
job.py`:

  1. **What a card delivers is decided from the card**: no context repository is code; records the
     product keeps elsewhere are code; a record asked for or named is documents; with code beside
     it, both; the card's own word wins.
  2. **It is said on the card before it starts**, through its door, once; never on a code card.
  3. **The builder writes into its outbox, never committed**: a card of documents only opens no
     pull request and pushes nothing, the review reads the documents, and a document the review did
     not find meets the card is held and kept; a card of code and a record carries the record.
  4. **The Documents door files once, only where a delivered document may go.**
  5. **The job files them, delivers the card by the filing, and a failed filing loses nothing.**
"""

TEST = "tests/test_a_document_card_is_delivered_into_the_context_repository.py"
JOB = "tests/test_the_documents_a_card_delivers_are_filed_by_its_job.py"

DELIVERY = "beeverforge/product/delivery.py"
AUTHORING = "beeverforge/product/authoring.py"
MACHINE = "beeverforge/orchestrator/machine.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
PROVENANCE = "beeverforge/product/documents/provenance.py"
LOOPS = "beeverforge/lifecycle/loops.py"

MUTATIONS = [
    # ── 1. what a card delivers ──────────────────────────────────────────────────────────────────
    ("a project with no context repository delivers documents", DELIVERY,
     "    if not context or not records_dir:\n        return Delivery()\n",
     "    if not records_dir:\n        return Delivery()\n"),

    ("a product that keeps no records there delivers a record card as documents", DELIVERY,
     "    if not context or not records_dir:\n        return Delivery()\n",
     "    if not context:\n        return Delivery()\n"),

    ("a record asked for is code", DELIVERY,
     "    if not (named or asked):\n",
     "    if not named:\n"),

    ("a record named by its path is code", DELIVERY,
     "    if not (named or asked):\n",
     "    if not asked:\n"),

    ("a record card that also changes code delivers documents only", DELIVERY,
     "    if code:\n        return Delivery(kind=BOTH",
     "    if False:\n        return Delivery(kind=BOTH"),

    ("a criterion proved by a check is no sign of code", DELIVERY,
     "        if proof_is_reading(getattr(criterion, \"verified_by\", None)) is False:\n",
     "        if False:\n"),

    ("the card's own word does not win", DELIVERY,
     "    if said in DELIVERIES:\n        return Delivery(kind=said,",
     "    if False:\n        return Delivery(kind=said,"),

    ("an unusable records folder is used", "beeverforge/contracts/product.py",
     "    if top in RESERVED_FOLDERS or top.startswith(\".\"):\n",
     "    if False:\n"),

    ("`delivers:` is not read back", PARSE,
     "        delivers=_delivers(fm),\n", ""),

    # ── 2. said on the card ──────────────────────────────────────────────────────────────────────
    # re-pinned 2026-12-12 (the door before the lane): the door reads the card again after it
    ("the start check never writes what the card delivers", ACTIVITIES,
     "    delivers = _say_what_it_delivers(project, tracker, ticket, lang=_lang)\n",
     "    delivers = \"\"\n", JOB),

    ("the start check writes it again on a card that says it", ACTIVITIES,
     "    if said or not docs:\n        return said\n",
     "    if not docs:\n        return said\n", JOB),

    ("the start check writes it on a code card", ACTIVITIES,
     "    if not decided.files_documents:\n        return decided.kind\n",
     "", JOB),

    ("the run does not say it on a card nothing wrote it on", MACHINE,
     "        if not decided.said:\n            self._say_on_ticket(",
     "        if False:\n            self._say_on_ticket("),

    ("a card whose front matter cannot be read loses its body to what it delivers", ACTIVITIES,
     "                                \"cannot be written on it (%s); it is said on the card instead\",\n"
     "                                project.name, ticket.id, exc)\n        body = None\n",
     "                                \"cannot be written on it (%s); it is said on the card instead\",\n"
     "                                project.name, ticket.id, exc)\n"
     "        body = with_delivers(\"\", decided.kind)\n", JOB),

    # ── 3. the run ───────────────────────────────────────────────────────────────────────────────
    ("a card of documents only goes the way of code", MACHINE,
     "            if self._delivery.kind == DOCUMENTS:\n",
     "            if False:\n"),

    ("the builder is not told where to write", MACHINE,
     "                            delivery=self._delivery_for_the_brief(),\n",
     "                            delivery=None,\n"),

    ("the outbox is committed with the code", MACHINE,
     "            add = _leaving_the_outbox_out(add)\n",
     "            add = add\n"),

    ("a document the review did not find meets the card is handed back to be filed", MACHINE,
     "        if not verified_in_its_kind(result):\n",
     "        if False:\n"),

    ("no review is taken for a read", MACHINE,
     # re-pinned 2026-12-12: the documents' review, apart from the review read again
     "        if self.reviewer is None or self.manifest.review_mode == \"off\":\n            "
     "return None\n        material = getattr(self, \"_product_material\", None)\n",
     "        return None\n        material = getattr(self, \"_product_material\", None)\n"),

    ("a document written in the code repository instead is delivered nothing", MACHINE,
     "            if code == []:\n",
     "            if True:\n"),

    ("a document where none may be filed is handed back", MACHINE,
     "        bad = refused([d.path for d in documents], self._delivery.records_dir)\n        if bad:\n"
     "            return self._hold(ticket, owner, f\"a document this card delivers goes under",
     "        bad = refused([d.path for d in documents], self._delivery.records_dir)\n        if False:\n"
     "            return self._hold(ticket, owner, f\"a document this card delivers goes under"),

    ("the review of a card of code and a record does not read the record", MACHINE,
     "        if decided is None or decided.kind != BOTH:\n            return diff\n",
     "        return diff\n"),

    ("a card of code and a record does not carry the record", MACHINE,
     "        result.delivers, result.documents = BOTH, documents\n", ""),

    ("an outbox past its bound is carried", DELIVERY,
     "            if size > FILE_MAX_BYTES:\n",
     "            if False:\n"),

    # ── 3b. a pause, or a hold, loses nothing the builder wrote ──────────────────────────────────
    ("a pause loses what the builder wrote in its outbox", MACHINE,
     "                                       **self._the_outbox_carried(ws)))\n",
     "                                       ))\n"),

    ("a hold loses what the builder wrote in its outbox", MACHINE,
     "            extra.update(self._the_outbox_carried(getattr(self, \"_ws\", None)))\n",
     "            pass\n"),

    ("the next attempt is not handed what an earlier one wrote", WORKFLOW,
     "                outbox=list(self._documents),\n",
     "                outbox=[],\n", JOB),

    ("the worker does not hand the run what an earlier attempt wrote", ACTIVITIES,
     "                        **({\"outbox\": list(inp.outbox)} if inp.outbox else {}),\n",
     "", JOB),

    ("what was carried is not written back into the outbox", MACHINE,
     "            self._write_back_the_outbox(ticket, ws)\n", ""),

    ("a code card has an outbox written back", MACHINE,
     "        if not carried or not self._delivery.files_documents or ws.host_path is None:\n",
     "        if not carried or ws.host_path is None:\n"),

    ("the builder is not told it starts from what was written", "beeverforge/adapters/agent/base.py",
     "    if delivery.carried:\n",
     "    if False:\n"),

    # ── 4. the Documents door ────────────────────────────────────────────────────────────────────
    ("the door files where a delivered document may not go", AUTHORING,
     "        bad = refused(documents, folder)\n        if bad:\n",
     "        bad = refused(documents, folder)\n        if False:\n"),

    ("the door files the same documents twice", AUTHORING,
     "        if rc == 0:\n            return \"\", _ALREADY_FILED\n", ""),

    ("a non-prose document is filed", DELIVERY,
     "    return out + [p for p in paths if p not in out and not _prose(p)]",
     "    return out"),

    # ── 5. the job ───────────────────────────────────────────────────────────────────────────────
    ("the job never files the documents", WORKFLOW,
     "                            and workflow.patched(_DOCUMENTS_ARE_FILED)):\n",
     "                            and False):\n", JOB),

    ("a card of documents is not delivered by its filing", WORKFLOW,
     "            await self._settle(params, JobState.DONE, said)\n", "", JOB),

    ("a filing that failed is taken for one that worked", WORKFLOW,
     "        if not filed.ok:\n            self._unfiled = result\n",
     "        if False:\n            self._unfiled = result\n", JOB),

    ("a resume of a failed filing runs the builder again", WORKFLOW,
     "                if act == \"resume\" and parked.documents_unfiled and self._unfiled is not "
     "None:\n",
     "                if False:\n", JOB),

    ("the filing does not record the card that delivered each document", ACTIVITIES,
     "        provenance.record(key, path, by=\"the factory\", source=provenance.DELIVERED, "
     "card=card,\n",
     "        provenance.record(key, path, by=\"the factory\", source=provenance.DELIVERED, "
     "card=\"\",\n"),

    ("the announcement does not find a filed document", LOOPS,
     "            filed = _filed_by(project, ref)\n",
     "            filed = []\n"),

    ("a filed document is found for any card", PROVENANCE,
     "            and canonical_ref(str(line.get(\"card\") or \"\")) == ref]",
     "            ]"),

    # ── a link in the outbox (2026-12-12) ────────────────────────────────────────────────────────
    ("an outbox that is itself a link is walked into the host", DELIVERY,
     "    if top.is_symlink():\n        return [], f\"`{OUTBOX}` is a symbolic link",
     "    if False:\n        return [], f\"`{OUTBOX}` is a symbolic link"),

    ("a linked folder of the outbox is skipped in silence", DELIVERY,
     "        if linked:\n            rel = (Path(folder) / linked[0])",
     "        if False:\n            rel = (Path(folder) / linked[0])"),
]
