"""Whatever the roles cite can be opened — proven by breaking it.

THE CLAIMS, each held by `tests/test_whatever_the_roles_cite_can_be_opened.py`:

  1. **One list, a design record a kind in it**: a context repository's record has its kind, its
     number and the card its provenance names; an unmoved project's records join the same list,
     read only, with the card whose job added each.
  2. **Found by number and by words**, and opened by id.
  3. **A board card says the document it delivers.**
  4. **What the role names carries its link**, the panel's own page; a staged frame keeps its words;
     a delivered document links to the Documents page with it open.
"""

TEST = "tests/test_whatever_the_roles_cite_can_be_opened.py"

RECORDS = "beeverforge/product/design_records.py"
CHAT = "beeverforge/api/product_chat.py"
VIEW = "beeverforge/product/documents_view.py"
BOARD = "beeverforge/product/board_view.py"
LINKS = "beeverforge/product/links.py"
ENGINE = "beeverforge/product/engine.py"
DELIVERY = "beeverforge/product/delivery.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # ── 1. one list ────────────────────────────────────────────────────────────────────────────
    ("a record of the context repository is listed as a document", RECORDS,
     "    return RECORD if folder and str(path).startswith(folder + \"/\") else DOCUMENT\n",
     "    return DOCUMENT\n"),

    ("a context repository's record does not say the card that delivered it", VIEW,
     "            \"delivered_by\": _delivered_by(str((prov or {}).get(\"card\") or \"\"), titles)}\n",
     "            \"delivered_by\": None}\n"),

    # RE-PINNED 2026-12-12: a record the context repository holds too is listed once, from there
    ("an unmoved project's records are left out of the list", VIEW,
     "    rows += [_from_the_code(r, uses, titles) for r in listed\n"
     "             if r[\"file\"] not in moved and (not q or _found(r, r[\"text\"], q))]\n",
     ""),

    ("an unmoved project's record is offered for editing", VIEW,
     "            \"read_only\": True, \"delivered_by\": _delivered_by(row[\"delivered_by\"], "
     "titles),\n",
     "            \"read_only\": False, \"delivered_by\": _delivered_by(row[\"delivered_by\"], "
     "titles),\n"),

    ("the card whose job added a record is not read", RECORDS,
     # RE-PINNED (#742): under the product's prefix or the deployment's own
     "    found = (re.search(rf\"(?<![\\w-])(?:{'|'.join(map(re.escape, sorted(prefixes)))})/(\\d+)\", "
     "said)\n",
     "    found = (None\n"),

    ("a moved project's records are read from its code too", RECORDS,
     "    if getattr(docs, \"records\", None) == \"context\" or not getattr(docs, \"constraints\", "
     "None):\n        return None\n",
     "    if not getattr(docs, \"constraints\", None):\n        return None\n"),

    # ── 2. found by number and by words, opened by id ─────────────────────────────────────────
    ("a record is found by its words only", RECORDS,
     "    if wanted:\n        number = records.number_of(",
     "    if False:\n        number = records.number_of("),

    ("an unmoved record does not open", VIEW,
     "    if str(ident or \"\").startswith(design_records.ID_PREFIX):\n        return _a_record(",
     "    if False:\n        return _a_record("),

    ("the Documents row does not search", CATALOG,
     "            proj, q=str(q or \"\"), records=design_records.listed(proj),\n",
     "            proj, records=design_records.listed(proj),\n"),

    # ── 3. a board card says the document it delivers ─────────────────────────────────────────
    ("a card's delivered document is not said", BOARD,
     "    if found is not None:\n        return {\"id\": found[0], \"name\": found[1], \"delivered\": "
     "True}\n",
     ""),

    ("a card that will deliver a document is not said", BOARD,
     "    if str(getattr(card, \"delivers\", \"\") or \"\") in (\"documents\", \"both\"):\n",
     "    if False:\n"),

    # ── 4. what the role names carries its link ───────────────────────────────────────────────
    ("a card the role names carries no link", LINKS,
     "    return _RECORD.sub(record, _REQUIREMENT.sub(requirement, _CARD.sub(card, chunk)))\n",
     "    return _RECORD.sub(record, _REQUIREMENT.sub(requirement, chunk))\n"),

    ("a record nobody holds is linked to nothing", LINKS,
     "        return f\"[{m.group(0)}]({page(project, 'document', ident)})\" if ident else "
     "m.group(0)\n",
     "        return f\"[{m.group(0)}]({page(project, 'document', ident)})\"\n"),

    ("a link already written is linked again", LINKS,
     "|\\[[^\\]\\n]*\\]\\([^)\\n]*\\)|https?://\\S+\", re.DOTALL)\n",
     "\", re.DOTALL)\n"),

    ("the panel's reply frame is served without its links", CHAT,
     "                    \"text\": served(str(reply.get(\"text\") or \"\"), getattr(sub, \"project\", \"\")),\n",
     "                    \"text\": str(reply.get(\"text\") or \"\"),\n"),

    ("the panel's history is served without its links", CHAT,
     "             \"text\": served(t.text, project) if t.role == \"agent\" else t.text, \"ts\": t.ts,\n",
     "             \"text\": t.text, \"ts\": t.ts,\n"),

    ("a person's words are served rewritten", CHAT,
     "             \"text\": served(t.text, project) if t.role == \"agent\" else t.text, \"ts\": t.ts,\n",
     "             \"text\": served(t.text, project), \"ts\": t.ts,\n"),

    ("the role's answer is stored with its links", ENGINE,
     "    # answer is served to it (`links.served`, `api/product_chat.py`)\n    return answer\n",
     "    # answer is served to it (`links.served`, `api/product_chat.py`)\n"
     "    from beeverforge.product.links import linked\n"
     "    return answer.model_copy(update={\"text\": linked(answer.text, project.name)})\n"),

    ("a marker the gestures read is rewritten", LINKS,
     "|`[^`\\n]*`\"\n                   r\"|\\[\\[[^\\n]*?\\]\\]|",
     "|`[^`\\n]*`\"\n                   r\"|"),

    ("a delivered document links to the API's file, not the panel's page", DELIVERY,
     "    return page(project, \"document\", doc_id(path))\n",
     "    return f\"/api/product/{project}/documents/file/{path}\"\n"),

    # RE-PINNED 2026-12-12: the gap's words moved into the listing's catalogue (`_said`)
    ("an unreachable code repository is tried on every read", RECORDS,
     "        rows, gaps = [], [_said(\"unread\", language)]\n",
     "        return [], [_said(\"unread\", language)]\n"),

    ("two deployments' projects of one name share one read", RECORDS,
     "    return f\"{getattr(project, 'name', '') or ''}\\x00{getattr(project, 'repo_path', '') or ''}\"\n",
     "    return str(getattr(project, 'name', '') or '')\n"),
]
