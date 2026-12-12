"""The product's documents have an area of their own (#1034).

The claims, each held by a test this plan cuts under:

  - a requirement or a card USES a document when its text names it, and a card QUOTES a passage
    only when the document holds it;
  - a document's id survives a change of audience, which moves the file;
  - the text is read as headings, tables, lists and code, bounded, and the blocks a card quotes
    are marked;
  - provenance never writes a private conversation's key, and is bounded;
  - an audience nobody knows is refused, and only an admin changes who reads a document or
    deletes one; a delete says first what uses the document and deletes on yes;
  - an upload applies the audience its person chose, and says it was uploaded; an audience left
    out moves nothing, and a refused move answers the code of the module's word;
  - (second review of #1061) two documents never share an id; a document's own front matter
    refuses an audience either way, where it sits and in the clone; a file sent again follows its
    document; a document the client already reads is not moved again.
"""

TEST = "tests/test_the_product_has_a_documents_area.py"
VIEW = "beeverforge/product/documents_view.py"
PROV = "beeverforge/product/documents/provenance.py"
MODULE = "beeverforge/product/module.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("nothing is ever read as using a document", VIEW,
     "    return any(n in body for n in needles)\n",
     "    return False\n"),

    ("a card is read as quoting a passage the document does not hold", VIEW,
     "            if len(_norm(part)) >= MIN_PASSAGE and _norm(part) in held and part not in found:\n",
     "            if len(_norm(part)) >= MIN_PASSAGE and part not in found:\n"),

    ("a document's id changes with its audience", VIEW,
     "    return \"/\".join(parts[1:]) if len(parts) > 1 and parts[0] == CLIENT_FOLDER else path\n",
     "    return path\n"),

    # RE-PINNED (second review of #1061): a path a folder already makes the client's stays put
    ("the client's audience puts a document nowhere", VIEW,
     "        return path if path_audience(path) == CLIENT else f\"{CLIENT_FOLDER}/{base}\"\n",
     "        return base\n"),

    ("a table is read as a paragraph", VIEW,
     "        elif \"|\" in line and i + 1 < len(lines) and _SEPARATOR.match(lines[i + 1]):\n",
     "        elif False:\n"),

    ("the blocks of a document are not bounded", VIEW,
     "    while i < len(lines) and len(out) < MAX_BLOCKS:\n",
     "    while i < len(lines):\n"),

    ("a private conversation's key is written as provenance", PROV,
     "                           \"thread\": \"\" if is_private(thread) else str(thread or \"\")[:MAX_FIELD],\n",
     "                           \"thread\": str(thread or \"\")[:MAX_FIELD],\n"),

    ("provenance is not bounded", PROV,
     "            for old in list(lines)[:-MAX_LINES]:\n",
     "            for old in []:\n"),

    # RE-PINNED 2026-12-10: the module's gate on an audience change now comes first in
    # `set_document_audience` (a stranger learns nothing of where a document sits), so the anchor
    # carries the comment beneath it; `_document_write` keeps the same line for the other writes
    ("anybody changes who reads a document", MODULE,
     "        if not uploader and not may_act(self.project, actor, via=self._via):\n"
     "            # the gate comes first",
     "        if False:\n"
     "            # the gate comes first"),

    ("anybody deletes or files through the module's one gate", MODULE,
     "        if not uploader and not may_act(self.project, actor, via=self._via):\n"
     "            return WriteResult(ok=False, detail=unauthorized_message(self.project),\n"
     "                               refusal=NOT_YOURS)\n        ctx = self.context()\n",
     "        if False:\n"
     "            return WriteResult(ok=False, detail=unauthorized_message(self.project),\n"
     "                               refusal=NOT_YOURS)\n        ctx = self.context()\n"),

    ("an audience nobody knows is written", MODULE,
     "        if audience not in AUDIENCES:\n",
     "        if False:\n"),

    ("a delete does not ask first, and does not say what uses the document", CATALOG,
     "    if not _said_yes(yes):\n        return refused(INVALID, f\"{said} Say yes to delete it",
     "    if False:\n        return refused(INVALID, f\"{said} Say yes to delete it"),

    ("anybody deletes a document", CATALOG,
     "    if not may_act(proj, by.id, via=getattr(by, \"via\", \"\") or \"api\"):\n"
     "        return refused(DENIED, \"deleting a document",
     "    if False:\n        return refused(DENIED, \"deleting a document"),

    ("the audience chosen on upload is not applied", CATALOG,
     "    if chosen and (chosen != \"internal\" or documents_view.canonical(path) != path):\n",
     "    if False:\n"),

    ("an upload says it came from a conversation", CATALOG,
     "                                   filer=module.file_document, source=\"uploaded\")\n",
     "                                   filer=module.file_document, source=\"conversation\")\n"),

    # ── review of #1061 ────────────────────────────────────────────────────────────────────────
    ("an attachment somebody already filed can be widened by anybody in the room", CATALOG,
     "                                        actor=by.id, uploader=not filed.already)\n",
     "                                        actor=by.id, uploader=True)\n"),

    ("a folder of the path that labels the document otherwise is not looked at", VIEW,
     "    if from_path != audience:\n        return \"folder\", from_path\n",
     "    if False:\n        return \"folder\", from_path\n"),

    # RE-PINNED (second review of #1061): the front matter is read for either audience
    ("a document's own front matter that says it is narrower is not looked at", VIEW,
     "        return \"front matter\", declared\n",
     "        return None\n"),

    ("the audience is refused only after the gate is skipped: the module ignores the refusal",
     MODULE,
     "        if refusal is not None:\n            kind, label = refusal\n",
     "        if False:\n            kind, label = refusal\n"),

    ("a conversation's own document can be moved out of `conversations/`", MODULE,
     "        if PurePosixPath(path).parts[:1] == (\"conversations\",):\n",
     "        if False:\n"),

    ("a moved document's record stays under the old path", MODULE,
     "                store.move_record(old, new, str(line.get(\"digest\") or \"\"), audience=audience)\n",
     "                pass\n"),

    ("a moved document's index line keeps the old audience", MODULE,
     "                line = {**line, \"audience\": audience}\n",
     "                line = dict(line)\n"),

    ("a delete whose document cannot be read crashes", CATALOG,
     "    except (OSError, ValueError) as exc:\n"
     "        log.warning(\"[%s] could not read the document %s to delete it (%s)\"",
     "    except () as exc:\n"
     "        log.warning(\"[%s] could not read the document %s to delete it (%s)\""),

    # ── second review of #1061 ──────────────────────────────────────────────────────────────
    ("a client's copy beside a document of the same path shares its id", VIEW,
     "        beside = base != path and base in present\n",
     "        beside = False\n"),

    ("front matter that says client does not keep a document the client's", VIEW,
     "        return CLIENT          # the narrowest was the client's: the front matter says so too\n",
     "        return \"\"\n"),

    ("the clone moves a document its own front matter keeps where it was", "beeverforge/product/authoring.py",
     "            if label != audience:\n",
     "            if False:\n"),

    ("the module does not ask the clone to check the audience", MODULE,
     "                                 audience=audience)\n",
     "                                 audience=\"\")\n"),

    ("a file sent again after its document moved or went keeps the old path", MODULE,
     "            attachments.follow_filed(key, old, new)\n",
     "            pass\n"),

    ("a document the client already reads is moved under `shared/` again", VIEW,
     "        return path if path_audience(path) == CLIENT else f\"{CLIENT_FOLDER}/{base}\"\n",
     "        return f\"{CLIENT_FOLDER}/{base}\"\n"),

    # ── third review of #1061 ──────────────────────────────────────────────────────────────────
    ("an audience left out on upload is read as internal again, narrowing a shared document",
     CATALOG,
     "    chosen = str(audience or \"\").strip().lower()\n",
     "    chosen = str(audience or \"internal\").strip().lower()\n"),

    ("a move refused on upload answers UNAVAILABLE again, whatever the module's word", CATALOG,
     "            return _not_done(f\"{found.name} is filed, at {path}, and who may read it could "
     "not \"\n",
     "            return refused(UNAVAILABLE, \"refused\") or _not_done(f\"{found.name} is filed, "
     "at {path}, and who may read it could not \"\n"),

    ("a re-send is told the file is the product's now, as if it were filed again", CATALOG,
     "    said = \"is already the product's\" if filed.already else \"is the product's now\"\n",
     "    said = \"is the product's now\"\n"),
]
