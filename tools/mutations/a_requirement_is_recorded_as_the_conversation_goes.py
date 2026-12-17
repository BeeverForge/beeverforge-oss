"""A requirement is recorded as the conversation goes — the cuts that bring the step back (#1012).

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
ROW 12b: "record it" over a newer draft drops that draft in silence, or keeps it unsaid.
ROWS 13 to 25 (2026-12-09, the proposal is short and the whole text one step away): the message is
the whole frame again; "show it" does nothing, or reads any sentence holding its words; the
structured reply loses the proposal, or cuts its criteria; the summary has no fallback or is not
asked for; the count, the record's language or a conflict is left out of the message; the whole
frame cuts the criteria; the frame is not in the person's language.
ROWS 26 to 33 (2026-12-09, what it relies on is one line): the chat carries the record's long
paragraph again; a reversal is not warned; the tie line is dropped or loses its numbers; the
structured reply loses the relations or cuts their text; the drafter is not asked for the gist; the
lead is not told to be short.
ROWS 34 to 45 (2026-12-09, a draft that waits on an answer asks ONE question, in the person's
language): every pending question is listed again; the questions are asked in the record's words
though the person's were written; the drafter is not asked for them; Portugal reads Brazil's frame
(the default "você", the pt-PT sentences gone); the count of those behind is dropped; a lead that
already asks is asked again; "show it" no longer lists them all.

NOT CUT: the requester test inside `_their_own_draft`. It is defence in depth behind `not_theirs`,
which refuses somebody else's draft before anything is consumed; cutting one leaves the other, so
no test can tell (found by running this plan: the cut stayed green, and rightly).
"""

TEST = "tests/test_a_requirement_is_recorded_as_the_conversation_goes.py"
PROPOSAL = "tests/test_a_staged_draft_shows_every_criterion.py"
RELATIONS = "tests/test_a_proposal_says_what_it_relies_on_in_one_line.py"
ASKING = "tests/test_no_proposal_is_staged_while_its_text_waits_on_an_answer.py"

MUTATIONS = [
    ("\"that's it\" is no longer a plain yes",
     "beeverforge/language/assent.py",
     'CHANNEL_ONLY_PHRASES: dict[str, tuple[str, ...]] = {"en": ("that\'s it", "thats it", "that is it")}',
     'CHANNEL_ONLY_PHRASES: dict[str, tuple[str, ...]] = {}'),

    ("\"exactly\" or \"that's it\" becomes the floor's merge gesture",
     "beeverforge/language/assent.py",
     'normalised in core_words() or normalised in core_phrases()',
     'normalised in core_words() | channel_only_words() | channel_only_phrases()\\\n'
     '        or normalised in core_phrases()'),

    ("\"registar\" is no longer a word a yes may carry",
     "beeverforge/language/assent.py",
     '"registar", "regista", "guardar", "guarda", "salvar", "salva",',
     '"guardar", "guarda", "salvar", "salva",'),

    ("the role is not told when to propose",
     "beeverforge/product/acts.py",
     'one asks somebody to confirm a requirement they never made. {REQUEST_WHEN}"',
     'one asks somebody to confirm a requirement they never made."'),

    ("the write refuses a person off the allowlist on their own behalf",
     "beeverforge/product/module.py",
     "        if not own and not may_act(self.project, actor, via=self._via):",
     "        if not may_act(self.project, actor, via=self._via):"),

    ("a person off the allowlist is refused at their own yes",
     "beeverforge/product/confirm.py",
     # re-pinned 2026-12-11 (K3): the line also reads a person's own files
     "    if (_their_own_draft(entry, user) or _their_own_question(entry, user)\n"
     "            or _their_own_answer(entry, user) or _their_own_files(entry, user)):\n"
     "        return \"\"\n",
     "    if False:\n        return \"\"\n"),

    ("a person off the allowlist is written up as an admin",
     "beeverforge/product/confirm.py",
     "    own = not may_act(project, user, via=getattr(module, \"_via\", \"api\"))\n",
     "    own = False\n"),

    ("the draft gate forgets the transport the yes came through",
     "beeverforge/product/confirm.py",
     "    own = not may_act(project, user, via=getattr(module, \"_via\", \"api\"))\n",
     "    own = not may_act(project, user)\n"),

    ("\"record it\" is read as a yes to the displacer while it waits",
     "beeverforge/product/engine.py",
     "    if waiting and brings_back(text):\n",
     "    if False:\n"),

    ("the lapsed line is marked said before it is shown",
     "beeverforge/product/engine.py",
     "                # marked said by `_answer`, once the line is on a reply the person reads\n",
     "                mention_lapsed(key)\n"),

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
     # re-pinned 2026-12-11: a bare yes brings it back only right after the line about it (K2)
     "            if ((is_yes(text, project=project) and asked.answers(last_asked.STAGED))\n",
     "            if (False\n"),

    ("any other message after a lapse never hears about it",
     "beeverforge/product/engine.py",
     "            if not mentioned:\n",
     "            if False:\n"),

    ("the line about a lapse is said again and again",
     "beeverforge/product/engine.py",
     "    if ex.lapsed_key:\n        mention_lapsed(ex.lapsed_key)\n",
     "    pass\n"),

    ("\"record it\" no longer brings a lapsed proposal back",
     "beeverforge/product/staging.py",
     "    return bool(_BRING_BACK.match(said))",
     "    return False"),

    ("a guest records a request on their own behalf",
     "beeverforge/product/module.py",
     "own = bool(on_own_behalf and actor and not is_guest(actor))",
     "own = bool(on_own_behalf and actor)"),

    ("the newer draft \"record it\" takes the place of is dropped in silence",
     "beeverforge/product/engine.py",
     "            over = waiting if waiting_key == key and waiting is not entry else None\n",
     "            over = None\n"),

    ("the newer draft is set aside but the reply does not say so",
     "beeverforge/product/engine.py",
     "        aside = proposal_lapsed_line(title=over[\"answer\"].draft.title,"
     " why=\"set_aside\",\n",
     "        aside = \"\" and proposal_lapsed_line(title=over[\"answer\"].draft.title,"
     " why=\"set_aside\",\n"),

    ("the newer draft is kept but never offered back",
     "beeverforge/product/staging.py",
     "        _LAPSED[key] = ({k: v for k, v in entry.items() if k != \"staged_at\"},"
     " \"set_aside\", True)\n",
     "        pass\n"),

    ("the newer draft's line is said again after the reply that showed it",
     "beeverforge/product/staging.py",
     "if k != \"staged_at\"}, \"set_aside\", True)\n",
     "if k != \"staged_at\"}, \"set_aside\", False)\n"),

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
     # RE-PINNED 2026-12-12: the reply carries a batch beside the proposal
     "                 proposal=proposal_of(entry, project), batch=batch_of(entry, project))",
     "                 proposal=None, batch=batch_of(entry, project))",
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
     "reply is at most two sentences: what you understood", "reply is what you understood",
     RELATIONS),

    ("the phrase every staging marker shares tells a defect or a card about a summary it has not",
     "beeverforge/product/role.py",
     "    \"Before the marker, say in your reply what you understood; do NOT offer to write it up or \"\n",
     "    \"Before the marker, say in your reply what you understood, in at most two sentences: what \"\n"
     "    \"you understood that the proposal's summary will not say, and nothing the summary repeats; \"\n"
     "    \"do NOT offer to write it up or \"\n", RELATIONS),

    ("a duplicate is told under the header of a change of what was decided",
     "beeverforge/product/voice.py",
     "    lines = [heads[kind] + \"\\n\"", "    lines = [heads[\"contradicts\"] + \"\\n\"", RELATIONS),

    ("a gist is told whole, however long", "beeverforge/product/voice.py",
     "{_one_line(gist) or reversed_words[kind]}", "{gist.strip() or reversed_words[kind]}",
     RELATIONS),

    ("a Brazilian reads the European word order", "beeverforge/product/voice.py",
     "\"Está ligado ao requisito {numbers}, sem alterá-lo.\"",
     "\"Liga-se ao requisito {numbers}, sem o alterar.\"", RELATIONS),

    # ── a draft that waits on an answer asks ONE question, in the person's language ──────────────
    ("every pending question is listed again", "beeverforge/product/voice.py",
     "        head = f\"{_pick(_ASKED_FIRST_LISTED, language)} {questions[0]}\"",
     "        head = _pick(_ASKED_FIRST_LISTED, language) + \" \" + \" \".join(questions)",
     ASKING),

    ("the questions are asked in the record's words", "beeverforge/product/engine.py",
     "                  if str(q).strip()] or first", "                  if str(q).strip()][:0] or first",
     ASKING),

    ("the drafter is not asked for the questions in the person's language",
     "beeverforge/product/role.py", "  \"ask_first_spoken\": [str],\n", "", ASKING),

    ("the drafter's spoken questions are not read", "beeverforge/product/role.py",
     "    ask_first_spoken: list[str] = Field(default_factory=list)\n", "", ASKING),

    ("Portugal is given Brazil's frame", "beeverforge/product/voice.py",
     "    \"pt-PT\": (\"Ainda não escrevi a proposta: depende da sua resposta. Quando responder, escrevo \"\n"
     "              \"o texto e mostro-lho para confirmar.\"),\n", "", ASKING),

    ("Portugal's lead-in is Brazil's", "beeverforge/product/voice.py",
     "_ASKED_FIRST_LISTED = {\"pt-BR\": \"Preciso saber:\", \"pt-PT\": \"Preciso de saber:\",",
     "_ASKED_FIRST_LISTED = {\"pt-BR\": \"Preciso saber:\", \"pt-PT\": \"Preciso saber:\",", ASKING),

    ("the line counting the questions behind is dropped", "beeverforge/product/voice.py",
     "    if behind > 0:", "    if False:", ASKING),

    ("the count behind is of every question", "beeverforge/product/engine.py",
     "            questions=shown, more=len(unasked) - len(shown), language=lang)",
     "            questions=shown, more=len(spoken), language=lang)", ASKING),

    ("a lead that already asks is asked again", "beeverforge/product/engine.py",
     "        shown = unasked[:1] if len(unasked) == len(spoken) else []",
     "        shown = spoken[:1]", ASKING),

    ("\"show it\" no longer lists the pending questions", "beeverforge/product/engine.py",
     "        if waits:\n            return Settled(asked_all(", "        if False:\n            return Settled(asked_all(",
     ASKING),

    ("\"show it\" lists only the first question", "beeverforge/product/voice.py",
     "    items = \"\\n\".join(f\"{n}. {q}\" for n, q in enumerate(questions, 1))\n    return f\"{_pick(_ASKED_FIRST_LISTED",
     "    items = \"\\n\".join(f\"{n}. {q}\" for n, q in enumerate(questions[:1], 1))\n    return f\"{_pick(_ASKED_FIRST_LISTED",
     ASKING),
]
