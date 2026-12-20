"""The builder has the product, proven by breaking it — the builder has the product's material,
writes a document as a document, and says what it lacks.

THE CLAIMS, each held by the test file its section names unless a row names another target:

  1. **The product's material can be lent, read only**
     (`tests/test_the_builder_has_the_products_material.py`): the tree at its head, the requirement
     at the commit the card pins and at the path it names, a missed pin said; never a design record
     for the requirement; outside the code repository's tree, sealed against writes, bounded, given
     back; a repository that cannot be lent is said and leaves nothing behind; and what people said
     to the product owner role is never lent, nor read through the pin. The brief names it and
     carries the requirement inline (its path when too long); a box that cannot lend it is said;
     the container mounts it `:ro`; readiness counts what lives there as within reach, at the
     start, in the Tech Lead's view and when a card is written.
  2. **A document is delivered as a document** (`tests/test_a_document_is_delivered_as_a_
     document.py`): the role's section, how a document card is told apart, the brief's pointer.
  3. **What is missing is said** (`tests/test_what_the_builder_lacks_is_said.py`): the
     missing-material block read word for word, bounded, withheld of credentials; the run ends
     needing refinement with it, before any gate or repair; without one the end says the builder
     gave no reason; a park about the run carries it
     (`tests/test_the_finding_reaches_the_product_owner_from_the_workflow.py`).
"""

TEST = "tests/test_the_builder_has_the_products_material.py"
DOCUMENT = "tests/test_a_document_is_delivered_as_a_document.py"
LACKS = "tests/test_what_the_builder_lacks_is_said.py"
PARK = "tests/test_the_finding_reaches_the_product_owner_from_the_workflow.py"
ROUTED = "tests/test_an_end_without_delivery_is_routed_by_its_cause.py"

MATERIAL = "beeverforge/runtime/product_material.py"
MACHINE = "beeverforge/orchestrator/machine.py"
BASE = "beeverforge/adapters/agent/base.py"
CONTAINER = "beeverforge/adapters/sandbox/container.py"
READINESS = "beeverforge/product/readiness.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
SIGHT = "beeverforge/techlead/sight.py"
CARDS = "beeverforge/product/cards.py"
MODULE = "beeverforge/product/module.py"
CONTEXT = "beeverforge/orchestrator/context.py"
EXECUTOR_MD = "beeverforge/org_defaults/roles/executor.md"
REFINEMENT = "beeverforge/contracts/refinement.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    # ── 1. the product's material, read only, beside the code ────────────────────────────────────
    ("the pin is ignored and the head always lent", MATERIAL,
     '    commit = _commit_of(served, pinned) if pinned else ""\n',
     '    commit = ""\n'),

    ("the requirement carried is the head's, not the one the card pins", MATERIAL,
     "        if material.at_the_pin and at_the_pin != commit:\n",
     "        if False:\n"),

    ("a card that pins nothing is said to be read at its pin", MATERIAL,
     '    return _commit_of(served, "HEAD"), False\n',
     '    return _commit_of(served, "HEAD"), True\n'),

    ("a pin the repository does not hold is not said in the log", MATERIAL,
     '            log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNPINNED project=%s card=%s',
     '            log.debug("BEEVERFORGE_PRODUCT_MATERIAL_UNPINNED project=%s card=%s'),

    ("the requirement at the pin is read at the head's path, not the one the card names",
     MATERIAL,
     "            _the_requirement_at_the_pin(material, served, at_the_pin, dest, source.path)\n",
     "            _the_requirement_at_the_pin(material, served, at_the_pin, dest,\n"
     "                                        material.requirement_path)\n"),

    ("a design record of the same number stands for the requirement", MATERIAL,
     "    return tuple(f for f in dict.fromkeys((_readable(declared), named)) if f)\n",
     '    return ("",)\n'),

    ("what is lent is left writable", MATERIAL,
     "        _seal(dest)\n",
     "        pass\n"),

    ("what is lent is never given back", MATERIAL,
     "    _remove(material.host_dir)\n    material.host_dir = None\n",
     "    material.host_dir = None\n"),

    ("a file past the bound is lent anyway", MATERIAL,
     "if (not member.isfile() or member.size > FILE_MAX_BYTES or kept >= FILES_MAX",
     "if (not member.isfile() or kept >= FILES_MAX"),

    ("what the bounds left out is not said in the log", MATERIAL,
     '        log.warning("BEEVERFORGE_PRODUCT_MATERIAL_BOUNDED project=%s',
     '        log.debug("BEEVERFORGE_PRODUCT_MATERIAL_BOUNDED project=%s'),

    ("an export that failed half way is left on the disk", MATERIAL,
     "        if dest is not None:\n            _remove(dest)\n",
     "        if dest is not None:\n            pass\n"),

    ("a pinned requirement past the bound of one file is read whole", MATERIAL,
     "    if size is not None and size > FILE_MAX_BYTES:\n        material.at_the_pin = False\n",
     "    if False:\n        material.at_the_pin = False\n"),

    ("any blob of the history is read whole, whatever its size", MATERIAL,
     "    if size is None or size > FILE_MAX_BYTES:  # never a blob past the bound of one lent file\n",
     "    if size is None:\n"),

    ("a moved requirement too long to inline is not lent at the pin", MATERIAL,
     "    if material.requirement_moved and not material.requirement_text:\n",
     "    if False:\n"),

    ("a refused path is said to be missing from the pin", MATERIAL,
     "    if not _readable(named):\n        material.at_the_pin = False\n",
     "    if False:\n        material.at_the_pin = False\n"),

    ("a pin that lacks the named path is taken for one that holds it", MATERIAL,
     "    if text is None:\n        material.at_the_pin = False\n",
     "    if text is None:\n        return\n"),

    ("a project with no context repository is lent one anyway", MATERIAL,
     "    docs = docs_repo_of(project)\n    if not docs:\n        return None\n"
     "    run_source = source\n",
     "    docs = docs_repo_of(project)\n"
     "    run_source = source\n"),

    ("give_back deletes a directory it did not lend", MATERIAL,
     "    if not Path(path).name.startswith(PREFIX):\n",
     "    if False:\n"),

    ("the count of files lent is not bounded", MATERIAL,
     " or kept >= FILES_MAX\n",
     "\n"),

    ("the total of what is lent is not bounded", MATERIAL,
     "                            or total + member.size > TOTAL_MAX_BYTES):",
     "                            ):"),

    # re-pinned 2026-12-11 (K5): the tree's requirement, beside the pin's of the same shape
    ("a requirement too long to inline is inlined anyway", MATERIAL,
     "    material.requirement_path = rel\n    material.requirement_found = True\n"
     "    material.requirement_chars = len(text)\n"
     '    material.requirement_text = text if len(text) <= REQUIREMENT_INLINE_MAX else ""\n',
     "    material.requirement_path = rel\n    material.requirement_found = True\n"
     "    material.requirement_chars = len(text)\n"
     "    material.requirement_text = text\n"),

    ("a repository that cannot be read is not said in the log", MATERIAL,
     '    log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s card=%s — %s; the builder runs "',
     '    log.debug("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s card=%s — %s; the builder runs "'),

    ("a named document is never found in the context repository", MATERIAL,
     "            if wanted <= _tokens(f) or (own and own <= wanted):\n",
     "            if False:\n"),

    # RE-PINNED 2026-12-10: the requirement is inlined in the brief of a box that could not open
    # the folder too, so the anchor names the branch of the one that could
    ("the brief does not carry the requirement's text", BASE,
     '`{path}` (the source of "\n'
     '                      f"truth for this card)"] + _fenced(nonce, product.requirement_text)',
     '`{path}` (the source of "\n'
     '                      f"truth for this card)"]'),

    ("the brief is never handed the product", MACHINE,
     '                            product=getattr(self, "_product", None),',
     "                            product=None,"),

    ("a run lends nothing", MACHINE,
     "        self._lend_the_product(ticket)\n        try:\n            ws = self.sandbox.prepare(\n"
     "                repo_path=self.repo_path, base_branch=base, branch=branch,\n"
     "                checkout_existing=from_the_branch,",
     "        try:\n            ws = self.sandbox.prepare(\n"
     "                repo_path=self.repo_path, base_branch=base, branch=branch,\n"
     "                checkout_existing=from_the_branch,"),

    ("a run never gives the product back", MACHINE,
     "            self._give_back_the_product()\n"
     '            vars(self).pop("_landed_here", None)',
     '            vars(self).pop("_landed_here", None)'),

    ("a box that cannot lend is taken for one that did", MACHINE,
     "            if root:\n                material.in_box = str(root)\n",
     "            if True:\n                material.in_box = str(root)\n"),

    ("the container mounts the product writable", CONTAINER,
     '            run_cmd += ["-v", f"{self.lent}:{PRODUCT_MOUNT}:ro"]',
     '            run_cmd += ["-v", f"{self.lent}:{PRODUCT_MOUNT}"]'),

    ("a running container answers a mount it does not have", CONTAINER,
     "        if self._container is not None:\n"
     '            log.warning("the box %s is already running',
     "        if False:\n"
     '            log.warning("the box %s is already running'),

    ("readiness never asks the product's documents about a named document", READINESS,
     "    return bool(product is not None and named and product(named))",
     "    return False"),

    ("a path in the product's documents is not within reach", READINESS,
     "        if reach is None or reach(path) or (product is not None and product(path)):",
     "        if reach is None or reach(path):"),

    # RE-PINNED 2026-12-10: the reach is asked for the card, at the commit its run would be lent
    # RE-PINNED 2026-12-11: the start check reads it through the builder's reach
    # (ready-before-the-lane, `_the_builders_reach`)
    ("the start check does not ask the context repository", ACTIVITIES,
     "        context=product_material.reach_for(project, ticket) if docs else None,",
     "        context=None,"),

    ("the Tech Lead's view of the queue does not ask it", SIGHT,
     "    product = _product_reach(project) if cards else None",
     "    product = None"),

    # ADDED 2026-12-10: the reach is the tree the run would be lent, never the head for every card
    # RETIRED 2026-12-11 (K5): "the start check asks the head for a card that pins an older
    # commit" was the defect of a check asking another tree than the run was lent. The run is lent
    # the head now, and the start check asks the head: the claim is reversed, and its row is
    # "readiness asks the pin's tree" in `a_document_filed_after_the_card_reaches_the_builder.py`.

    # RE-PINNED 2026-12-11: the floor asks the card's contract (ready-before-the-lane)
    ("the floor at writing does not ask it", CARDS,
     "            context=product_reach, context_repo=\"the product's documents\",",
     "            context=None, context_repo=\"the product's documents\","),

    ("the writer of a requirement's cards is not handed it", MODULE,
     "                product_reach=product,\n",
     "                product_reach=None,\n"),

    # ── 2. a document is delivered as a document ─────────────────────────────────────────────────
    ("a card that declares a document is not one", READINESS,
     '    if (getattr(card, "deliverable", None) or "").strip().lower() == "document":',
     '    if (getattr(card, "deliverable", None) or "").strip().lower() == "documents":',
     DOCUMENT),

    ("a prose file under the documentation folders is not one", READINESS,
     '                if clean.startswith(folder.strip("/") + "/"):',
     "                if False:",
     DOCUMENT),

    ("an ADR asked for is not one", READINESS,
     '    if _ADR_DELIVERED.search(card.title or "") or _ADR_DELIVERED.search(card.objective or ""):',
     "    if False:",
     DOCUMENT),

    ("an ADR cited by its number is taken for one asked for", READINESS,
     r'    r"\bADRs?\b(?![\s\-]*\d)|',
     r'    r"\bADRs?\b|',
     DOCUMENT),

    ("the manifest's own documentation folders do not count", READINESS,
     "        if top and top not in found:\n            found.append(top)",
     "        if False:\n            found.append(top)",
     DOCUMENT),

    # re-pinned 2026-12-14: a moved record it cites is not a document it delivers
    ("the context never says the card delivers a document", CONTEXT,
     '        document=document_in_the_repository(\n'
     '            _with_moved_records_followed(ticket, records), docs_folders(manifest)),\n',
     '        document="",\n',
     DOCUMENT),

    ("the brief does not point at the role's section", BASE,
     "    parts += document_section(context.document)\n",
     "",
     DOCUMENT),

    ("the role loses its section for a document", EXECUTOR_MD,
     "## When the card's deliverable is a document",
     "## When a document is asked for",
     DOCUMENT),

    ("the role stops saying where an open point was looked for", EXECUTOR_MD,
     "say what is missing and where you looked for it.",
     "say what is missing.",
     DOCUMENT),

    ("the role asks for a test of prose", EXECUTOR_MD,
     "TDD applies to code, not to prose: do not invent a test for a sentence.",
     "Write a test for every sentence of it.",
     DOCUMENT),

    # ── 3. what is missing is said ───────────────────────────────────────────────────────────────
    ("a finished pass's block is not read", MACHINE,
     "            lacking = _finding_of(agent_result)\n"
     "            if lacking is not None and self._unchanged(ws, base):",
     "            lacking = None\n"
     "            if lacking is not None and self._unchanged(ws, base):",
     LACKS),

    ("a stopped pass's block is not read, and the ladder recovers it", MACHINE,
     "                lacking = _finding_of(agent_result)\n                if lacking is not None and self._left_as_found(ws, base):\n",
     "                lacking = None\n                if lacking is not None and self._left_as_found(ws, base):\n",
     LACKS),

    ("a block beside a change wins over the change", MACHINE,
     "            if lacking is not None and self._unchanged(ws, base):",
     "            if lacking is not None:",
     LACKS),

    # RE-PINNED 2026-12-10 (both): the two ends of a pass that changed nothing are one classified
    # exit (`_delivered_nothing`)
    ("the finding does not reach the result", MACHINE,
     "                              refinement_finding=finding, refinement_cause=cause,\n"
     "                              hold_cause=REQUIREMENT)",
     "                              refinement_cause=cause,\n"
     "                              hold_cause=REQUIREMENT)",
     LACKS),

    ("the finding's end does not declare its cause", MACHINE,
     "                              refinement_finding=finding, refinement_cause=cause,\n"
     "                              hold_cause=REQUIREMENT)",
     "                              refinement_finding=finding, refinement_cause=cause)",
     LACKS),

    ("the generic sentence wins over the finding", MACHINE,
     "    if finding is not None:\n"
     '        return (f"the agent finished its pass and changed nothing on `{branch}`, so',
     "    if False:\n"
     '        return (f"the agent finished its pass and changed nothing on `{branch}`, so',
     LACKS),

    # RE-PINNED 2026-12-10: the sentence ends with the agent's last words, the generic remedy gone
    ("without a block the end no longer says the builder gave no reason", MACHINE,
     '            f"no reason, so “{title}” has no change delivered and no pull request.{left}")',
     '            f"so “{title}” has no change delivered and no pull request.{left}")',
     LACKS),

    ("a credential in the builder's words reaches the card", MACHINE,
     "        found = parse_missing_material(text, withhold=_without_credentials)",
     "        found = parse_missing_material(text)",
     LACKS),

    # RE-PINNED 2026-12-19: one reader for every block an agent writes (`json_objects`)
    ("the first block is taken, not the last", "beeverforge/contracts/decision.py",
     "    for raw in reversed(blocks):",
     "    for raw in blocks:",
     LACKS),

    ("the builder's words are kept unbounded", REFINEMENT,
     '        needed = _clip(block.get("needed"), NEEDED_MAX, withhold)',
     '        needed = _clip(block.get("needed"), 10**6, withhold)',
     LACKS),

    ("a block that says nothing is taken for one", REFINEMENT,
     "        if not needed:\n            continue\n",
     "",
     LACKS),

    ("the role loses the missing-material way out", EXECUTOR_MD,
     '{"missing_material": {',
     '{"lacking": {',
     LACKS),

    ("the park does not carry the finding", WORKFLOW,
     "                            finding.model_dump()\n",
     "                            None\n",
     PARK),

    # what people said is never lent (found on a deployment: the export held private conversations)
    ("the export lends the conversations people had with the role", MATERIAL,
     "                    if target is None or not lendable(member.name):",
     "                    if target is None:", TEST),

    ("a conversation's file counts as material a card can reach (the tree at a commit)", MATERIAL,
     "split(\"\\0\") if n and lendable(n)]", "split(\"\\0\") if n]", TEST),

    ("a conversation's file counts as material a card can reach (a folder on disk)", MATERIAL,
     "            if not lendable(rel):\n                continue\n", "", TEST),

    ("the distillations of what people said are lent", MATERIAL,
     'NOT_LENT = ("conversations", ".distilled")', 'NOT_LENT = ("conversations",)', TEST),

    ("a card that names a conversation is handed it through the pin", MATERIAL,
     '    return "" if clean in ("", ".") or clean.split("/")[0] == ".." or not lendable(clean) else clean',
     '    return "" if clean in ("", ".") or clean.split("/")[0] == ".." else clean', TEST),
]
