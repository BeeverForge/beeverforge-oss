"""The sandbox check of 2026-12-12, proven by breaking it — what a person's yes performed is the
platform's record, card by card, and the role reads it as such at its next turn.

THE CLAIMS, each held by `tests/test_what_a_yes_performed_is_the_platforms_record.py`.
"""

TEST = "tests/test_what_a_yes_performed_is_the_platforms_record.py"

CONFIRM = "beeverforge/product/confirm.py"
ENGINE = "beeverforge/product/engine.py"
TRANSCRIPT = "beeverforge/memory/transcript.py"
ROLE = "beeverforge/product/role.py"
CHAT = "beeverforge/api/product_chat.py"
EVENTS = "beeverforge/api/events.py"
CATALOG = "beeverforge/actions/catalog.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("a batch says nothing of what it performed", CONFIRM,
     "    if written:\n        return _with_performed(said, rows)",
     "    if written:\n        return said"),

    ("a refused card is recorded as written", CONFIRM,
     # re-pinned 2026-12-12 (the review of the fix): a row says whether it was found unchanged
     '            + [{"act": kind, "card": ref_label(card), "written": False, "unchanged": False,\n'
     '                "said": s} for card, s in [*failed, *unread]]',
     '            + [{"act": kind, "card": ref_label(card), "written": True, "unchanged": False,\n'
     '                "said": s} for card, s in [*failed, *unread]]'),

    ("a single act says nothing of what it performed", CONFIRM,
     '    if not getattr(said, "performed", None):\n'
     "        said = _with_performed(said, [_performed_row(performed, said)])",
     '    if False:\n        said = _with_performed(said, [_performed_row(performed, said)])'),

    ("the turn does not carry what the yes performed", ENGINE,
     '    ex.performed = list(getattr(said, "performed", ()) or ex.performed)',
     "    ex.performed = []"),

    ("the answer's row does not record what was performed", TRANSCRIPT,
     "            extra[PERFORMED_MARK] = performed_rows(performed)\n", "            pass\n"),

    ("the click's answer row does not record what was performed", CONFIRM,
     '                              performed=getattr(sentence, "performed", None))',
     "                              performed=None)"),

    ("the role reads the platform's record as its own words", TRANSCRIPT,
     '    return [f"{when(t)}{who}{outcome(t)}: {t.text}"\n',
     '    return [f"{when(t)}{me}: {t.text}"\n'),

    ("the conversation block is not told who the platform is", ENGINE,
     '        platform=(engine_said("platform", language=ex.lang),',
     '        platform=("", '),

    ("the prompt says a write's result never comes back again", ROLE,
     '                 "did comes back only as the platform\'s own line in the conversation.",',
     '                 "did never comes back to you.",'),

    ("the reply frame drops what was performed", CHAT,
     '                    "performed": performed_rows(reply.get("performed"))})',
     '                    "performed": []})'),

    ("the bound on the rows is not kept", TRANSCRIPT,
     "    return out[:PERFORMED_MAX]\n", "    return out\n"),

    # ── the review of the fix: a yes that wrote nothing new is never recorded as written ──────
    ("a yes that found it already there is recorded as written", CONFIRM,
     "    return not isinstance(said, Refused | NotDone | Already | Unwritten)",
     "    return not isinstance(said, Refused | NotDone | Unwritten)"),

    ("an executor's existed result is not marked", CONFIRM,
     "    return Already(str(said)) if found and said is not None else said",
     "    return said"),

    # ── the second review: every yes after which nothing was written ──────────────────────────
    ("an instruction not written is recorded as written", CONFIRM,
     "    return not isinstance(said, Refused | NotDone | Already | Unwritten)",
     "    return not isinstance(said, Refused | NotDone | Already)"),

    ("files none of which was filed are recorded as written", CONFIRM,
     "    if isinstance(said, Filings) and not said.filed:\n        return False\n", ""),

    ("a queue or an order is one row over a partial failure", CONFIRM,
     '             "written": bool(getattr(r, "ok", False)), "unchanged": False,',
     '             "written": True, "unchanged": False,'),

    ("a yes the board answered nothing for is no row", CONFIRM,
     "    if not rows:\n        rows = [", "    if False:\n        rows = ["),

    ("a requirement dropped before is recorded as written", CONFIRM,
     "    return _unchanged(dropped(number=entry[\"number\"],",
     "    return (lambda said, result: said)(dropped(number=entry[\"number\"],"),

    ("a draft is labelled with its predicted number as a card", CONFIRM,
     '    if kind == "draft":', '    if False:'),

    ("the event model does not declare unchanged", EVENTS,
     "    unchanged: bool = False\n", ""),

    ("an acceptance given before is not marked", CONFIRM,
     "        return Already(head)", "        return head"),

    ("a breakdown that waits for the code is not marked", CONFIRM,
     "        return Already(breakdown_wait(project, number, lang)\n"
     "                       or breakdown_waits_for_code(number=number, language=lang))",
     "        return (breakdown_wait(project, number, lang)\n"
     "                or breakdown_waits_for_code(number=number, language=lang))"),

    ("a Tech Lead answer given before is not marked", CONFIRM,
     '        return Already(tl_answer_said("already", language=lang, where=already))',
     '        return tl_answer_said("already", language=lang, where=already)'),

    ("criteria already there are not marked", CONFIRM,
     "        return Already(head + refine_refused(number=number, language=lang))",
     "        return head + refine_refused(number=number, language=lang)"),

    ("a batch card found unchanged is recorded as written", CONFIRM,
     '    rows = ([{"act": kind, "card": ref_label(card), "written": _written(s),',
     '    rows = ([{"act": kind, "card": ref_label(card), "written": True,'),

    ("the role reads an unchanged card as written", TRANSCRIPT,
     "                + (written if r.get(\"written\") else unchanged if r.get(\"unchanged\")",
     "                + (written if r.get(\"written\") or r.get(\"unchanged\") else unchanged if False"),

    ("a stored row's unchanged is dropped", TRANSCRIPT,
     '                    "unchanged": got.get("unchanged") is True,\n', ""),

    ("the click's answer drops what was performed", CATALOG,
     '                performed=performed_rows(raw.get("performed")))',
     "                performed=[])"),

    ("the worker's answer drops what was performed", ACTIVITIES,
     '            "performed": performed_rows(getattr(sentence, "performed", None))}',
     '            "performed": []}'),
]
