"""The panel is built on the core's public API alone, and what it draws it can read (flow v2 lot 5,
the gaps the product area found).

The claims, each held by a test this plan cuts under:

  - the `subscribed` frame keeps its own `kind`, and the audience is nested under `audience`;
  - the structured proposal travels: on the reply, and with what waits (the `staged` frame and the
    `history` entry), with its relations;
  - a requirement is read whole: why, criteria with whether each is met (true, false, or null when
    nobody knows), out of scope, decisions, questions, affects, cards and documents;
  - the cards a requirement was filed as carry their titles;
  - a conversation's context is derived from its own records, and only the reader's acts.
"""

TEST = "tests/test_the_panel_reads_what_it_draws.py"
CHAT = "beeverforge/api/product_chat.py"
ENGINE = "beeverforge/product/engine.py"
VIEW = "beeverforge/product/requirement_view.py"
FILED = "beeverforge/product/filed.py"
CONTEXT = "beeverforge/product/conversation_context.py"
DOCS = "beeverforge/product/documents_view.py"
CATALOG = "beeverforge/actions/catalog.py"
EVENTS_TEST = "tests/test_the_event_models_describe_every_frame_the_streams_send.py"

MUTATIONS = [
    ("the audience is spread over the subscribed frame again", CHAT,
     "\"session\": session_of(key), \"audience\": who}))",
     "\"session\": session_of(key), **who}))"),

    ("a reply does not carry its proposal", CHAT,
     "                    \"proposal\": proposal_frame(reply.get(\"proposal\")),\n",
     ""),

    # RE-PINNED 2026-12-12: what waits carries a batch beside the proposal (`_what_waits`)
    ("what waits does not carry its proposal", CHAT,
     "    return {**waiting, \"proposal\": proposal, **({\"batch\": batch} if batch else {})}\n",
     "    return waiting\n"),

    ("a proposal that cannot be read takes the buttons with it", CHAT,
     "    except Exception:  # noqa: BLE001 — the buttons are right without the card, and the log says why\n",
     "    except KeyError:  # noqa: BLE001\n"),

    ("a proposal leaves out what it supersedes", ENGINE,
     "                    supersedes=[int(n) for n in getattr(draft, \"supersedes\", None) or []],\n",
     "                    supersedes=[],\n"),

    ("a criterion is met when any card carries it, delivered or not", VIEW,
     "            carried[key] = carried.get(key, False) or t.number in delivered\n",
     "            carried[key] = True\n"),

    ("a criterion no card carries reads as not met instead of unknown", VIEW,
     "    return [carried.get(norm_criterion(c)) for c in criteria]\n",
     "    return [carried.get(norm_criterion(c), False) for c in criteria]\n"),

    ("a board that cannot be read says every criterion is not met", VIEW,
     "        return [None] * len(criteria)\n",
     "        return [False] * len(criteria)\n"),

    ("every card of the board is a card of the requirement", VIEW,
     "            if _cited_requirement(getattr(t, \"body\", \"\") or \"\") == number][:MAX_ITEMS]\n",
     "            ][:MAX_ITEMS]\n"),

    ("the decisions are not read", VIEW,
     "                 for day, said, who in decision_cells(body)][:MAX_ITEMS]\n",
     "                 for day, said, who in []][:MAX_ITEMS]\n"),

    ("a filed card has no title", FILED,
     "            {\"ref\": _ref(t.number), \"title\": str(t.title or \"\"),\n",
     "            {\"ref\": _ref(t.number),\n"),

    ("a requirement nobody holds is read as an empty one", CATALOG,
     "    if found is None:\n        return refused(NOT_FOUND, f\"the product holds no requirement {wanted}.\")\n",
     "    if found is None:\n        return refused(INVALID, f\"the product holds no requirement {wanted}.\")\n"),

    ("a conversation's context lists the acts of everybody's proposals", CONTEXT,
     "        if str(ask.token).partition(\"|\")[0] not in keys:\n            continue\n",
     ""),

    ("a name that resolves to no requirement is listed anyway", CONTEXT,
     "        if found is not None:\n            requirements.append(",
     "        if True:\n            requirements.append("),

    ("a file that was never filed is a document", CONTEXT,
     "        if not path:\n            continue\n        try:\n            name = documents_view",
     "        try:\n            name = documents_view"),

    ("a needs-action conversation the reader may not read is listed", CONTEXT,
     "                or not readable(item):\n",
     "                or False:\n"),

    ("somebody else's private conversation is read for its context", CATALOG,
     "    key, bad_key = _conversation_key(named, by, proj)\n    if bad_key:\n        return bad_key\n    conversation = key or proj.name\n",
     "    key, bad_key = named, None\n    if bad_key:\n        return bad_key\n    conversation = key or proj.name\n"),

    ("earlier staged drafts of the conversation are dropped without a word", CONTEXT,
     "    if asks > kept:\n", "    if False:\n"),

    ("a board read in part is used as the whole board", CATALOG,
     "        if error:\n            raise RuntimeError(f\"{error}\"",
     "        if error and not len(read or ()):\n            raise RuntimeError(f\"{error}\""),

    ("a listed needs-action is matched by its first card only", CONTEXT,
     "        cards = {str(c).lstrip(\"#\") for c in [about.get(\"card\"), *(about.get(\"cards\") or [])] if c}\n",
     "        cards = {str(about.get(\"card\") or \"\").lstrip(\"#\")}\n"),

    ("a listed needs-action's padded requirement number is compared as text", CONTEXT,
     "(number.isdigit() and str(int(number)) in mine)", "(number in mine)"),

    ("a needs-action conversation is opened by name for anybody", CATALOG,
     "        if not _may_read_it(proj, by, item):\n            return \"\", refused(NOT_FOUND, \"there is no such conversation",
     "        if False:\n            return \"\", refused(NOT_FOUND, \"there is no such conversation"),
]
