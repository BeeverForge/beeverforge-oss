"""A document's row shows the title the person agreed to — proven by breaking it.

THE CLAIMS, each held by `tests/test_the_product_has_a_documents_area.py` (its last section):

  1. **The row and the read**: a document filed on a person's yes is named by the title they
     agreed to (its provenance), and by the ingested one when nobody agreed one.
  2. **What uses it**: which cards and requirements use the document is still read by its own
     title, in the list and in the document's read.
"""

TEST = "tests/test_the_product_has_a_documents_area.py"

VIEW = "beeverforge/product/documents_view.py"

MUTATIONS = [
    ("the row shows the ingested title over the agreed one", VIEW,
     '            "name": str((prov or {}).get("title") or _ingested_name(path, line, record)),',
     '            "name": _ingested_name(path, line, record),'),

    ("the row shows no title at all without an agreed one", VIEW,
     '            "name": str((prov or {}).get("title") or _ingested_name(path, line, record)),',
     '            "name": str((prov or {}).get("title") or name),'),

    # re-pinned 2026-12-12: the list reads each document with its kind first (T4)
    ("the list reads what uses a document by the agreed title", VIEW,
     "        # what uses it is read by the document's own title, never the agreed one (K3)\n"
     "        used = usage(path, _ingested_name(path, line, record), text, uses)\n",
     "        # what uses it is read by the document's own title, never the agreed one (K3)\n"
     '        used = usage(path, row["name"], text, uses)\n'),

    ("the read reads what uses a document by the agreed title", VIEW,
     "    used = usage(path, _ingested_name(path, line, record), text, uses)\n    blocks = ",
     '    used = usage(path, row["name"], text, uses)\n    blocks = '),
]
