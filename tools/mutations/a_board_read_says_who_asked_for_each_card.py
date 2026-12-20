"""A board read says who asked for each card (#904).

Run:  .venv/bin/python tools/mutate.py tools/mutations/a_board_read_says_who_asked_for_each_card.py

Rows 1 to 3 are the board read without the fields, as it shipped: its open cards, its delivered
cards, and the product view's listing. Row 4 is the requester read card by card, the cost the
change exists to avoid. Rows 5 to 8 are the reading itself: nobody written as `""`, which reads as a
person; no text read as text that names nobody; the labelled line of an older card not read; the
tracker's spelling dropped. Row 9 is the contract declaring nothing, held by the API's own drift
test.
"""

TEST = "tests/test_a_board_read_says_who_asked_for_each_card.py"

APP = "beeverforge/api/app.py"
DONE_READ = "beeverforge/floor/delivered.py"
CATALOG = "beeverforge/actions/catalog.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
MODELS = "beeverforge/api/read_models.py"

MUTATIONS = [
    ("TODAY'S DEFECT: the board's open cards say nothing of who asked", APP,
     '                  "labels": list(s.labels or []), "updated_at": s.updated_at or "",\n'
     "                  **requester_fields(s.body),\n"
     "                  **_relations_of(s)}\n",
     '                  "labels": list(s.labels or []), "updated_at": s.updated_at or "",\n'
     "                  **_relations_of(s)}\n"),

    ("the cards delivered into Done say nothing of who asked", DONE_READ,
     '                        "labels": list(s.labels or []), "updated_at": s.updated_at or "",\n'
     "                        **requester_fields(s.body),\n"
     '                        "parent": canonical_ref(getattr(s, "parent", "") or "") or None,\n',
     '                        "labels": list(s.labels or []), "updated_at": s.updated_at or "",\n'
     '                        "parent": canonical_ref(getattr(s, "parent", "") or "") or None,\n'),

    ("the product view's listing says nothing of who asked", CATALOG,
     '                      "opened_by_product": filed_by_the_product_role(s.body or ""),\n'
     "                      **requester_fields(s.body)}\n",
     '                      "opened_by_product": filed_by_the_product_role(s.body or "")}\n'),

    ("the requester is read card by card, one tracker call each", APP,
     "                  **requester_fields(s.body),\n"
     "                  **_relations_of(s)}\n"
     "                 for s in summaries]\n",
     "                  **requester_fields(getattr(tracker.get_ticket(s.ref), 'raw', '')),\n"
     "                  **_relations_of(s)}\n"
     "                 for s in summaries]\n"),

    ("nobody is written as an empty string", PARSE,
     '    return {"requester": _requester(fm, md), "requester_forge": _requester_forge(fm, md),',
     '    return {"requester": _requester(fm, md) or "", '
     '"requester_forge": _requester_forge(fm, md) or "",'),

    ("a card with no text reads as one whose text names nobody", PARSE,
     '        return {"requester": None, "requester_forge": None, "requester_read": False}',
     '        return {"requester": None, "requester_forge": None, "requester_read": True}'),

    ("an older card's labelled line is not read", PARSE,
     '    return {"requester": _requester(fm, md), "requester_forge": _requester_forge(fm, md),',
     '    return {"requester": _requester(fm, ""), "requester_forge": _requester_forge(fm, ""),'),

    ("the tracker's spelling of the person is dropped", PARSE,
     '    return {"requester": _requester(fm, md), "requester_forge": _requester_forge(fm, md),',
     '    return {"requester": _requester(fm, md), "requester_forge": None,'),

    ("the contract declares no requester", MODELS,
     "    requester_read: bool | None = None\n",
     "",
     "tests/test_the_api_is_versioned.py"),
]
