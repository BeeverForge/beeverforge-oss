"""The product's documents have an area of their own (flow v2 lot 5, PBI 76635).

The claims, each held by a test this plan cuts under:

  - a requirement or a card USES a document when its text names it, and a card QUOTES a passage
    only when the document holds it;
  - a document's id survives a change of audience, which moves the file;
  - the text is read as headings, tables, lists and code, bounded, and the blocks a card quotes
    are marked;
  - provenance never writes a private conversation's key, and is bounded;
  - an audience nobody knows is refused, and only an admin changes who reads a document or
    deletes one; a delete says first what uses the document and deletes on yes;
  - an upload applies the audience its person chose, and says it was uploaded.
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

    ("the client's audience puts a document nowhere", VIEW,
     "    return f\"{CLIENT_FOLDER}/{base}\" if audience == \"client\" else base\n",
     "    return base\n"),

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

    ("anybody changes who reads a document", MODULE,
     "        if not uploader and not may_act(self.project, actor, via=self._via):\n",
     "        if False:\n"),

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
     "    if chosen != \"internal\" or documents_view.canonical(path) != path:\n",
     "    if False:\n"),

    ("an upload says it came from a conversation", CATALOG,
     "                                   filer=module.file_document, source=\"uploaded\")\n",
     "                                   filer=module.file_document, source=\"conversation\")\n"),
]
