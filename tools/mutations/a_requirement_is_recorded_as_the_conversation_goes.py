"""A requirement is recorded as the conversation goes — the cuts that bring the step back (#76528).

ROW 1: "that's it" is no longer a plain yes — it goes to a model, or to nowhere.
ROW 2: the European "registar" is no longer a word a yes may carry: "ok, pode registar" is judged.
ROW 3: the role is no longer told to propose early and ask one question at most.
ROW 4: a person off the allowlist is refused by the write on their own behalf.
ROW 5: a person off the allowlist is refused at their own yes on their own draft.
ROW 6: that person is written up as an admin (cards, a second yes they cannot give).
ROW 7: the reply of that yes does not say who it waits for.
ROW 8: an admin cannot accept what a person off the allowlist asked for.
ROW 9: a proposal that expired is forgotten in silence.
ROW 10: a proposal set aside by another act is forgotten in silence.
ROW 11: an assent after a lapse does not bring the proposal back.
ROW 11b: any other message never hears about it; the line repeats; "record it" does nothing.
ROW 12: a guest records a request on their own behalf.
ROWS 13 to 25 (2026-12-09, the proposal is short and the whole text one step away): the message is
the whole frame again; "show it" does nothing, or reads any sentence holding its words; the
structured reply loses the proposal, or cuts its criteria; the summary has no fallback or is not
asked for; the count, the record's language or a conflict is left out of the message; the whole
frame cuts the criteria; the frame is not in the person's language.
ROWS 26 to 33 (2026-12-09, what it relies on is one line): the chat carries the record's long
paragraph again; a reversal is not warned; the tie line is dropped or loses its numbers; the
structured reply loses the relations or cuts their text; the drafter is not asked for the gist; the
lead is not told to be short.

NOT CUT: the requester test inside `_their_own_draft`. It is defence in depth behind `not_theirs`,
which refuses somebody else's draft before anything is consumed; cutting one leaves the other, so
no test can tell (found by running this plan: the cut stayed green, and rightly).
"""

TEST = "tests/test_a_requirement_is_recorded_as_the_conversation_goes.py"
PROPOSAL = "tests/test_a_staged_draft_shows_every_criterion.py"
RELATIONS = "tests/test_a_proposal_says_what_it_relies_on_in_one_line.py"

MUTATIONS = [
    ("\"that's it\" is no longer a plain yes",
     "beeverforge/language/assent.py",
     '"thats right", "that\'s it", "thats it", "that is it"),',
     '"thats right"),'),

    ("\"registar\" is no longer a word a yes may carry",
     "beeverforge/language/assent.py",
     '"registar", "regista", "guardar", "guarda", "salvar", "salva",',
     '"guardar", "guarda", "salvar", "salva",'),

    ("the role is not told when to propose",
     "beeverforge/product/role.py",
     'one asks somebody to confirm a requirement they never made. {REQUEST_WHEN}"',
     'one asks somebody to confirm a requirement they never made."'),

    ("the write refuses a person off the allowlist on their own behalf",
     "beeverforge/product/module.py",
     "        if not own and not may_act(self.project, actor, via=self._via):",
     "        if not may_act(self.project, actor, via=self._via):"),

    ("a person off the allowlist is refused at their own yes",
     "beeverforge/product/confirm.py",
     "    if (_their_own_draft(entry, user) or _their_own_question(entry, user)\n"
     "            or _their_own_answer(entry, user)):\n"
     "        return \"\"\n",
     "    if False:\n        return \"\"\n"),

    ("a person off the allowlist is written up as an admin",
     "beeverforge/product/confirm.py",
     "    own = not may_act(project, user)\n",
     "    own = False\n"),

    ("the reply of that yes does not say the state or who it waits for",
     "beeverforge/product/voice.py",
     "    return _naming(_pick(_WRITTEN_UP_AWAITING, language), approvers, language, title=title,",
     "    return _naming(_pick(_WRITTEN_UP_AWAITING, language), [], language, title=title,"),

    ("an admin cannot accept what a person off the allowlist asked for",
     "beeverforge/product/module.py",
     "    if project is not None and not may_act(project, who):\n        return \"\"\n",
     "    if False:\n        return \"\"\n"),

    ("a proposal that expired is forgotten in silence",
     "beeverforge/product/staging.py",
     "            if _is_draft(entry):\n"
     "                _LAPSED[thread] = (entry, \"expired\", False)\n",
     "            pass\n"),

    ("a proposal set aside by another act is forgotten in silence",
     "beeverforge/product/staging.py",
     "            if _is_draft(previous):\n"
     "                _LAPSED[thread] = (previous, \"set_aside\", False)\n",
     "            pass\n"),

    ("an assent after a lapse does not bring the proposal back",
     "beeverforge/product/engine.py",
     "            if is_yes(text, project=project) or brings_back(text):\n",
     "            if False:\n"),

    ("any other message after a lapse never hears about it",
     "beeverforge/product/engine.py",
     "            if not mentioned:\n",
     "            if False:\n"),

    ("the line about a lapse is said again and again",
     "beeverforge/product/engine.py",
     "                mention_lapsed(key)\n",
     "                pass\n"),

    ("\"record it\" no longer brings a lapsed proposal back",
     "beeverforge/product/staging.py",
     "    return bool(_BRING_BACK.match(said))",
     "    return False"),

    ("a guest records a request on their own behalf",
     "beeverforge/product/module.py",
     "own = bool(on_own_behalf and actor and not is_guest(actor))",
     "own = bool(on_own_behalf and actor)"),

    # ── the proposal is short; the whole text is one step away (2026-12-09) ─────────────────────
    ("the message is the whole frame again", "beeverforge/product/engine.py",
     "    return offer(project, thread, preamble + replaced + _the_short_proposal(project, draft))",
     "    return offer(project, thread, preamble + replaced + _the_whole_proposal(project, "
     "{\"answer\": answer}))", PROPOSAL),

    ("\"show it\" is not answered", "beeverforge/product/engine.py",
     "    if waiting and proposal_of(waiting, project) is not None and asks_to_see_all(",
     "    if False and waiting and proposal_of(waiting, project) is not None and asks_to_see_all(",
     PROPOSAL),

    ("any sentence holding the words is read as \"show it\"", "beeverforge/language/assent.py",
     "    return body in _flat(SHOW_IT)",
     "    return any(p in body for p in _flat(SHOW_IT))", PROPOSAL),

    ("the structured reply carries no proposal", "beeverforge/product/engine.py",
     "                 proposal=proposal_of(entry, project))", "                 proposal=None)",
     PROPOSAL),

    ("the structured reply cuts the criteria", "beeverforge/product/engine.py",
     "criteria=[str(c) for c in getattr(draft, \"must_be_true\", None) or []],",
     "criteria=[str(c) for c in getattr(draft, \"must_be_true\", None) or []][:2],", PROPOSAL),

    ("the chat API's data drops the proposal", "beeverforge/actions/catalog.py",
     "                proposal=(answer.proposal.framed()\n"
     "                          if answer is not None and answer.proposal else None))",
     "                proposal=None)", PROPOSAL),

    ("a draft with no summary is shown with nothing", "beeverforge/product/role.py",
     "        return list(self.summary) or first", "        return list(self.summary)", PROPOSAL),

    ("the drafter is not asked for the summary", "beeverforge/product/role.py",
     "  \"summary\": [str],\n", "", PROPOSAL),

    ("the whole frame cuts the criteria", "beeverforge/product/engine.py",
     "        title=draft.title, must_be_true=draft.must_be_true,\n"
     "        conflicts=[(c.kind, _conflict_line(c, lang)) for c in draft.conflicts], language=lang)\n"
     "        + still_open(",
     "        title=draft.title, must_be_true=draft.must_be_true[:2],\n"
     "        conflicts=[(c.kind, _conflict_line(c, lang)) for c in draft.conflicts], language=lang)\n"
     "        + still_open(", PROPOSAL),

    ("the whole frame leaves the open questions out", "beeverforge/product/engine.py",
     "        + still_open(questions=list(draft.questions or []), language=lang))\n\n\ndef _offer_again",
     "        )\n\n\ndef _offer_again", PROPOSAL),

    ("the message does not say how many criteria the text has", "beeverforge/product/voice.py",
     "    what = _counted(\"criteria\", criteria, language)", "    what = \"\"", PROPOSAL),

    ("the message does not say which language the record is in", "beeverforge/product/voice.py",
     "    if not recorded_base or recorded_base == spoken_base:", "    if True:", PROPOSAL),

    ("a conflict is left out of the short proposal", "beeverforge/product/voice.py",
     "            + relations_block(relations or [], language)\n            + \"\\n\\n\" + _pick(_SHORT_FULL",
     "            + \"\\n\\n\" + _pick(_SHORT_FULL", "tests/test_a_conflict_is_told_as_its_kind.py"),

    ("the short proposal speaks English to a Portuguese speaker", "beeverforge/product/voice.py",
     "    return (_pick(_SHORT_HEAD, language).format(title=title)",
     "    return (_SHORT_HEAD[\"en\"].format(title=title)", PROPOSAL),

    # ── what a proposal relies on is one line in the chat; the paragraphs stay in the record ────
    ("the chat carries the record's long explanation again", "beeverforge/product/engine.py",
     "        relations=[(c.kind, c.requirement, str(getattr(c, \"gist\", \"\") or \"\"))\n"
     "                   for c in draft.conflicts],",
     "        relations=[(c.kind, c.requirement, c.explanation) for c in draft.conflicts],",
     RELATIONS),

    ("a requirement that would be reversed is not warned of", "beeverforge/product/voice.py",
     "        if kind in reversed_words:", "        if False:", RELATIONS),

    ("the tie line is left out", "beeverforge/product/voice.py",
     "    if tied:\n        one, many", "    if False:\n        one, many", RELATIONS),

    ("the tie line names no requirement", "beeverforge/product/voice.py",
     "        lines.append(said.format(numbers=_numbers_said(tied, language)))",
     "        lines.append(said.format(numbers=\"\"))", RELATIONS),

    ("the structured reply loses the relations", "beeverforge/product/engine.py",
     "                    relations=[Relation(number=c.requirement, kind=c.kind, text=c.explanation)",
     "                    relations=[Relation(number=c.requirement, kind=c.kind, text=\"\")",
     RELATIONS),

    ("the whole frame says the gist in place of the explanation", "beeverforge/product/engine.py",
     "    return f\"{ref} — {conflict.explanation}\"", "    return f\"{ref} — {conflict.gist}\"",
     RELATIONS),

    ("the drafter is not asked for the gist", "beeverforge/product/role.py",
     "\"explanation\": str, \"gist\": str}]", "\"explanation\": str}]", RELATIONS),

    ("the lead before a proposal is not told to be short", "beeverforge/product/role.py",
     "in at most two sentences: what \"\n    \"you understood", "what \"\n    \"you understood",
     RELATIONS),
]
