"""The builder has the product, proven by breaking it.

THE CLAIMS, each held by the test file its section names unless a row names another target:

  1. **The product's material can be lent, read only**
     (`tests/test_the_builder_has_the_products_material.py`): the tree at its head, the requirement
     at the commit the card pins and at the path it names, a missed pin said; never a design record
     for the requirement; outside the code repository's tree, sealed against writes, bounded, given
     back; a repository that cannot be lent is said and leaves nothing behind; and what people said
     to the product owner role is never lent, nor read through the pin.
  3. **What is missing is said** (`tests/test_what_the_builder_lacks_is_said.py`): the
     missing-material block read word for word, bounded, withheld of credentials; the run ends
     needing refinement with it, before any gate or repair; without one the end says the builder
     gave no reason.
"""

TEST = "tests/test_the_builder_has_the_products_material.py"
LACKS = "tests/test_what_the_builder_lacks_is_said.py"

MATERIAL = "beeverforge/runtime/product_material.py"
MACHINE = "beeverforge/orchestrator/machine.py"
CONTAINER = "beeverforge/adapters/sandbox/container.py"
EXECUTOR_MD = "beeverforge/org_defaults/roles/executor.md"
REFINEMENT = "beeverforge/contracts/refinement.py"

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
     '    card = str(getattr(ticket, "id", "") or "")\n',
     "    docs = docs_repo_of(project)\n"
     '    card = str(getattr(ticket, "id", "") or "")\n'),

    ("give_back deletes a directory it did not lend", MATERIAL,
     "    if not Path(path).name.startswith(PREFIX):\n",
     "    if False:\n"),

    ("the count of files lent is not bounded", MATERIAL,
     " or kept >= FILES_MAX\n",
     "\n"),

    ("the total of what is lent is not bounded", MATERIAL,
     "                            or total + member.size > TOTAL_MAX_BYTES):",
     "                            ):"),

    ("a repository that cannot be read is not said in the log", MATERIAL,
     '    log.warning("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s card=%s — %s; the builder runs "',
     '    log.debug("BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s card=%s — %s; the builder runs "'),

    ("the container mounts the product writable", CONTAINER,
     '            run_cmd += ["-v", f"{self.lent}:{PRODUCT_MOUNT}:ro"]',
     '            run_cmd += ["-v", f"{self.lent}:{PRODUCT_MOUNT}"]'),

    ("a running container answers a mount it does not have", CONTAINER,
     "        if self._container is not None:\n"
     '            log.warning("the box %s is already running',
     "        if False:\n"
     '            log.warning("the box %s is already running'),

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

    ("the first block is taken, not the last", REFINEMENT,
     "    for raw in reversed(_blocks(text)):",
     "    for raw in _blocks(text):",
     LACKS),

    ("a block that says nothing is taken for one", REFINEMENT,
     "        if not needed:\n            continue\n",
     "",
     LACKS),

    ("the role loses the missing-material way out", EXECUTOR_MD,
     '{"missing_material": {',
     '{"lacking": {',
     LACKS),

    # what people said is never lent (found on a deployment: the export held private conversations)
    ("the export lends the conversations people had with the role", MATERIAL,
     "                    if target is None or not lendable(member.name):",
     "                    if target is None:", TEST),

    ("the distillations of what people said are lent", MATERIAL,
     'NOT_LENT = ("conversations", ".distilled")', 'NOT_LENT = ("conversations",)', TEST),

    ("a card that names a conversation is handed it through the pin", MATERIAL,
     '    return "" if clean in ("", ".") or clean.split("/")[0] == ".." or not lendable(clean) else clean',
     '    return "" if clean in ("", ".") or clean.split("/")[0] == ".." else clean', TEST),
]
