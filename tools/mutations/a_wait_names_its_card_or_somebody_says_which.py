"""A wait written on a card names its card, or somebody says which card it means before the card
starts — proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_wait_names_its_card_or_somebody_says_which.py

THE CLAIMS, each held by `tests/test_a_wait_names_its_card_or_somebody_says_which.py`:

  1. **What an entry names**: a card and its explanation is that card; a position, a range, two
     cards, a requirement or a record's number is none.
  2. **The words are kept, never a decision**: apart in the fence, read back, ended by a decision,
     and inherited by a split's child.
  3. **A card is written again beside its breakdown**: shown every card, it says by position which it
     needs; a wait that names none goes back once, never refuses the card and is never a decision.
  4. **Somebody says which card the words mean before the card starts**: in the one judgement, from a
     bounded list, written once; a verdict taken before starts nothing; a person's words are asked of
     that person; what cannot be looked at starts nothing.
  5. **Every reader says them**: the board, the pickup, the Tech Lead, the product owner.
"""

TEST = "tests/test_a_wait_names_its_card_or_somebody_says_which.py"

REFS = "beeverforge/contracts/refs.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
AUTHORING = "beeverforge/product/authoring.py"
CONTRACT = "beeverforge/product/contract.py"
MODULE = "beeverforge/product/module.py"
WAITS = "beeverforge/runtime/waits.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
SIGHT = "beeverforge/techlead/sight.py"
MODEL = "beeverforge/product/model.py"
CARDS = "beeverforge/product/cards.py"
ASKS = "beeverforge/runtime/temporal/asks.py"
BASE = "beeverforge/adapters/agent/base.py"
TECHLEAD = "beeverforge/adapters/agent/techlead.py"

EXPLAINED = TEST + "::test_an_entry_that_begins_with_a_card_and_explains_it_is_that_card"
KEYED = (TEST + "::test_a_key_of_the_cards_own_project_is_a_card_and_any_other_word_with_a_number_"
         "is_not")
NO_ONE_CARD = TEST + "::test_an_entry_that_names_no_one_card_is_never_read_as_one"
READERS = TEST + "::test_every_reader_of_the_list_reads_the_card_an_explained_entry_names"
CIRCLE = TEST + "::test_a_persons_wait_is_refused_for_a_circle_through_an_explained_entry"
FILED = TEST + "::test_a_card_is_never_filed_decided_on_words_that_name_no_card"
ALONE = TEST + "::test_words_alone_are_kept_and_are_no_decision_to_wait_for_nothing"
ENDED = TEST + "::test_every_other_write_of_the_fence_keeps_the_words_and_a_decision_ends_them"
CHILD = TEST + "::test_a_child_of_a_split_keeps_the_words_of_its_parent_and_is_not_decided"
BORN_READY = TEST + "::test_a_card_with_words_nobody_read_is_never_born_ready"
CORRECTED = TEST + "::test_a_correction_by_a_person_says_the_words_it_replaces"
PICKUP = TEST + "::test_the_pickups_comment_says_the_wait_it_could_not_read"
BOARD = (TEST + "::test_the_board_says_in_each_language_that_a_wait_could_not_be_read_and_who_says_"
         "which")
UNDECIDED = (TEST + "::test_a_card_filed_undecided_says_its_words_on_the_board_and_names_nobody_as_"
             "deciding")
TECH_LEAD = TEST + "::test_the_tech_leads_lists_say_the_wait_that_could_not_be_read"
PRODUCT_OWNER = TEST + "::test_the_product_owner_reads_the_words_in_the_cards_file"

SHOWN = TEST + "::test_the_writer_of_a_second_draft_is_shown_every_card_of_the_breakdown"
LATER = (TEST + "::test_a_second_draft_that_needs_a_later_card_is_filed_after_it_and_waits_for_its_"
         "number")
NO_LIST = TEST + "::test_an_answer_with_no_positions_keeps_the_ones_the_first_draft_gave"
NEXT_ROUND = TEST + "::test_a_later_round_shows_the_cards_the_round_before_filed"
POSITION = TEST + "::test_a_position_that_names_no_other_card_of_the_list_is_no_card"
SENT_BACK = TEST + "::test_an_entry_that_names_no_card_goes_back_quoted_and_comes_back_as_a_position"
STILL_THERE = (TEST + "::test_an_entry_still_there_is_filed_undecided_with_its_words_and_nobody_is_"
               "asked")
ALONG = (TEST + "::test_what_the_review_found_and_a_wait_nobody_can_read_go_back_in_one_question")
AGAIN = TEST + "::test_a_wait_said_again_in_the_rewrite_is_not_asked_a_third_time"
BREAKS = TEST + "::test_an_answer_about_the_waits_that_breaks_the_card_is_not_taken"
JUDGED = (TEST + "::test_the_judge_is_shown_the_words_and_the_cards_they_can_mean_in_the_call_it_"
          "already_gets")
CANNOT_SAY = (TEST + "::test_what_the_judge_cannot_say_starts_nothing_and_after_a_few_tries_a_person_"
              "is_asked")
VERDICT = TEST + "::test_a_verdict_taken_before_anybody_could_read_the_wait_starts_nothing"
PERSON = TEST + "::test_a_persons_own_words_are_asked_of_that_person_and_never_judged"
BY_NAME = TEST + "::test_a_question_about_a_card_in_the_backlog_can_be_put_to_somebody_by_name"
NO_CARD = TEST + "::test_words_no_card_of_the_board_can_mean_go_to_a_person_with_no_model_asked"
NO_BOARD = TEST + "::test_a_board_that_cannot_be_read_is_not_a_board_with_no_card"
NOT_LOOKED = TEST + "::test_words_that_could_not_be_looked_at_start_nothing"
DELIVERED = TEST + "::test_words_that_mean_a_card_already_delivered_are_settled_and_hold_nothing"
MEANWHILE = (TEST + "::test_words_somebody_changed_while_the_judge_read_are_not_settled_with_the_old_"
             "answer")
BOTH_ASKED = (TEST + "::test_a_card_filed_undecided_is_asked_about_its_words_and_about_the_cards_its_"
              "text_names")
FEED = TEST + "::test_what_could_not_be_settled_is_in_the_feed_and_not_still_being_sized"
BRIEFS = TEST + "::test_both_briefs_carry_the_words_the_cards_and_the_instruction"
ANSWER = TEST + "::test_the_answer_about_words_is_read_typed_and_beside_the_one_about_cards"
ALREADY = TEST + "::test_words_for_a_card_it_waits_for_already_are_settled_as_that_card"
SAME_REQUIREMENT = TEST + "::test_the_cards_of_the_same_requirement_are_the_ones_it_can_mean"
NAMED_TOO = TEST + "::test_the_cards_and_the_requirement_the_words_name_are_offered_too"
WAITS_BACK = TEST + "::test_a_card_that_waits_for_this_one_is_never_what_this_one_waits_for"
BOUNDED = TEST + "::test_what_can_be_meant_is_bounded_open_cards_first_and_the_rest_is_counted"
SECOND_REPO = (TEST + "::test_a_card_of_a_second_repository_is_settled_and_asked_about_under_its_own_"
               "name")

MUTATIONS = [
    # ── 1. what an entry names ─────────────────────────────────────────────────────────────────
    ("TODAY'S DEFECT: a card and its explanation is no card", REFS,
     "    found = _EXPLAINED.fullmatch(\" \".join(str(entry or \"\").split()))\n",
     "    found = None\n",
     EXPLAINED),
    ("a range, or two cards, is read as the first of them", REFS,
     "    if (_ANOTHER_CARD.search(why) or (found[\"dash\"] and why[:1].isdigit())\n",
     "    if (False\n",
     NO_ONE_CARD),
    ("a range written with no second hash is read as its first card", REFS,
     " or (found[\"dash\"] and why[:1].isdigit())\n",
     "\n",
     NO_ONE_CARD),
    ("a requirement's number is read as a card of the board", REFS,
     "                                 or (keyed.group(1).upper() == \"REQ\" and \"REQ\" not in keys))\n",
     "                                 )\n",
     NO_ONE_CARD + "[REQ-12]"),
    ("a standard with a number is read as a card of a board that numbers its cards", REFS,
     "    if not is_card_ref(ref, keys) or (keyed and keyed.group(1).upper() not in keys):\n",
     "    if not is_card_ref(ref, keys):\n",
     KEYED),
    ("the column's order and the contract read the explanation", PARSE,
     "    return [card_named(d, keys) or str(d) for d in _depends_on(fm, card_id)]\n",
     "    return _depends_on(fm, card_id)\n",
     READERS),
    # re-pinned 2026-12-14: the board's graph reads each card as every reader does
    ("a circle through an explained entry is not seen", "beeverforge/runtime/circles.py",
     '            graph[key(t.number, default_repo)] = [key(w, default_repo) for w in waits_of(card)]\n',
     '            graph[key(t.number, default_repo)] = [key(w, default_repo) for w in waits_of(card)\n'
     '                                                  if f\'"{w}"\' in (t.body or \'\')]\n',
     CIRCLE),

    # ── 2. the words are kept, never a decision ────────────────────────────────────────────────
    ("TODAY'S DEFECT: words that name no card are filed as a decision", AUTHORING,
     "    if unread:\n        decided = False\n",
     "",
     FILED),
    ("the words are dropped when the card is filed", AUTHORING,
     "        keys.append(f\"{WAITS_UNREAD}: {json.dumps(unread, ensure_ascii=False)}\")\n",
     "        pass\n",
     FILED),
    ("the cards beside the words read as a decision with nobody's name", PARSE,
     "    if _waits_unread(fm) and not str(fm.get(DECIDED_BY) or \"\").strip():\n",
     "    if False:\n",
     FILED),
    # re-pinned 2026-12-14: the title of a part with no card is read with them
    ("the words are not read back", PARSE,
     '        waits_unread=_waits_for_no_card(fm, md),\n',
     '',
     ALONE),
    # re-pinned 2026-12-14: the section naming a part goes with them
    ("the words outlive the decision that settled them", AUTHORING,
     '    front.pop(WAITS_UNREAD, None)\n'
     '    rest = _without_the_waiting(rest)\n',
     '    rest = _without_the_waiting(rest)\n',
     ENDED),
    ("a split's child is decided on its parent's words", ACTIVITIES,
     "            front.pop(DECIDED_BY, None)\n            front.pop(DECIDED_AT, None)\n",
     "",
     CHILD),
    ("a card with words nobody read is born ready", CONTRACT,
     "                and not suspected and not unread_of(card))\n",
     "                and not suspected)\n",
     BORN_READY),
    ("a correction's note forgets the words it replaced", MODULE,
     "    return [*card.depends_on, *card.waits_unread]\n",
     "    return list(card.depends_on)\n",
     CORRECTED),

    # ── 3. a card is written again beside its breakdown ────────────────────────────────────────
    ("TODAY'S DEFECT: the second draft is not shown the other cards", MODULE,
     "                fronts=fronts(draft) if fronts is not None else None)\n",
     "                fronts=None)\n",
     SHOWN),
    ("a card of the breakdown is shown with no number though it is filed", MODULE,
     "                            ref=filed[i].ref if i in filed and filed[i].ok else \"\")\n",
     "                            ref=\"\")\n",
     SHOWN),
    ("a later round does not show what the round before filed", MODULE,
     "            return listed + [Front(",
     "            return listed or [Front(",
     NEXT_ROUND),
    ("what the second draft builds on is not read", CARDS,
     "    if isinstance(again.get(\"builds_on\"), list) and listed:\n",
     "    if False:\n",
     LATER),
    ("an answer that is no list of positions drops what the first draft builds on", CARDS,
     "    if isinstance(again.get(\"builds_on\"), list) and listed:\n",
     "    if \"builds_on\" in again and listed:\n",
     NO_LIST),
    # re-pinned 2026-12-14: what it waits for on the board is read again too
    ("a front whose second draft needs a later one is filed before it", MODULE,
     '            if filing.written_again is not None and (\n'
     '                    vetted.builds_on != draft.builds_on or vetted.depends_on != draft.depends_on):\n',
     '            if False:\n',
     LATER),
    ("a front put off is reviewed and written again a second time", MODULE,
     "                                                       vetted=index in put_off,\n",
     "                                                       vetted=False,\n",
     LATER),
    ("a position outside the list, or the card's own, is kept", CARDS,
     "        out[\"builds_on\"] = positions_of_others(IssueDraft._positions(again[\"builds_on\"]), own,\n"
     "                                               len(listed))\n",
     "        out[\"builds_on\"] = IssueDraft._positions(again[\"builds_on\"])\n",
     POSITION),
    ("a wait that names no card is never sent back", CARDS,
     "        if unread and not sent_back and redraft is not None:\n",
     "        if False:\n",
     SENT_BACK),
    ("a wait sent back with the rest is sent back a second time", CARDS,
     "        sent_back = sent_back or bool(unread)\n",
     "",
     AGAIN),
    ("a rewrite is not told of the wait that names no card", CARDS,
     "            + \"\\n\".join(f\"- {f}\" for f in [*feedback, *(_names_no_card(e) for e in unread)])\n",
     "            + \"\\n\".join(f\"- {f}\" for f in feedback)\n",
     ALONG),
    ("no answer about the waits loses the words", CARDS,
     "    if unread and out.get(\"depends_on\") is None:\n",
     "    if False:\n",
     STILL_THERE),
    ("an answer about the waits that contradicts the card is taken", CARDS,
     "                if not found_in(settled)[2]:\n",
     "                if True:\n",
     BREAKS),
    ("a card filed with words nobody could read is not said in the log", CARDS,
     "            log.warning(\"%s project=%s “%s” waits for %s — its writer could not say which card: it \"\n",
     "            log.debug(\"%s project=%s “%s” waits for %s — its writer could not say which card: it \"\n",
     STILL_THERE),

    # ── 4. somebody says which card the words mean before the card starts ──────────────────────
    ("TODAY'S DEFECT: the card starts on the part that could be read", ACTIVITIES,
     "    entries = waits.unread_of(ticket)\n    if not entries:\n        return waits.Unread()\n",
     "    entries = waits.unread_of(ticket)\n    if True:\n        return waits.Unread()\n",
     JUDGED),
    ("the judge is not shown the words", ACTIVITIES,
     "                            **({\"waits_unread\": words} if words else {}),\n",
     "",
     JUDGED),
    ("the Tech Lead's brief drops the question", TECHLEAD,
     "    parts += unread_waits_section(context, _brief_nonce(context, \"\"))\n",
     "",
     BRIEFS),
    ("the other harness's brief drops the question", BASE,
     "    parts += unread_waits_section(context, nonce)\n",
     "",
     BRIEFS),
    ("the answer about the words is not read", ACTIVITIES,
     "        if isinstance(entry, dict) and type(entry.get(\"wait\")) is int:\n",
     "        if False:\n",
     ANSWER),
    ("a card that was not offered is taken for what the words mean", WAITS,
     "        if not cards or any(c not in shown for c in cards):\n",
     "        cards = [c for c in cards if c in shown]\n        if not cards:\n",
     CANNOT_SAY),
    ("\"none of them\" is taken for a decision to wait for nothing", WAITS,
     "        if not cards or any(c not in shown for c in cards):\n",
     "        if any(c not in shown for c in cards):\n",
     CANNOT_SAY),
    ("the waits that could be read are lost when the words are settled", ACTIVITIES,
     "    waits_for = [*certain, *(c for c in dict.fromkeys([*waits_for, *settled])\n",
     "    waits_for = [*(c for c in dict.fromkeys([*waits_for, *settled])\n",
     JUDGED),
    ("a card settled as delivered is said to hold the card", ACTIVITIES,
     "    delivered = {c.ref for c in words.cards if not c.open} if words else set()\n",
     "    delivered = set()\n",
     DELIVERED),
    ("words somebody changed meanwhile are written over", ACTIVITIES,
     "    still_to_settle = bool(words) and left == as_read and not waits.by_a_person(ticket)\n",
     "    still_to_settle = bool(words)\n",
     MEANWHILE),
    ("a verdict recorded while the words were dropped starts the card", ACTIVITIES,
     "        if had is not None and (had.ready or had.shadow):\n            had = None\n",
     "",
     VERDICT),
    ("a person who started the card as it is is asked again", ACTIVITIES,
     "    if words and not (had is not None and had.kind == ready.FORCED\n"
     "                      and had.valid_for(digest, reach.code_commit, reach.context_commit, spoken)):\n",
     "    if words:\n",
     VERDICT),
    ("a person's own words are judged", WAITS,
     "    return decision is not None and decision.by not in (TECH_LEAD, PRODUCT_OWNER)\n",
     "    return False\n",
     PERSON),
    ("a person's own words are asked of somebody else", ASKS,
     "        requester = people[0] if people else tracker_requester_of(ticket)\n        to_person = [(q, None)",
     "        requester = tracker_requester_of(ticket)\n        to_person = [(q, None)",
     BY_NAME),
    ("a judge with no card to choose from is asked", ACTIVITIES,
     "        if not words.cards:\n",
     "        if False:\n",
     NO_CARD),
    ("a board that could not be read is a board with no card", ACTIVITIES,
     "        if words.board:\n",
     "        if False:\n",
     NO_BOARD),
    ("words that could not be looked at are nothing to settle", ACTIVITIES,
     "    if judging.get(\"unread\"):\n        return degrade(\"what the card waits for could not be read\")\n",
     "",
     NOT_LOOKED),
    ("a card it waits for already is asked about again", ACTIVITIES,
     # re-pinned for #1298: the rule moved to `_named_and_undecided`
     " for ref, sentence in named if ref_label(ref).lower() not in certain]\n",
     " for ref, sentence in named]\n",
     BOTH_ASKED),
    ("the feed goes on saying the card is being sized", ACTIVITIES,
     "        _pf_emit(events, inp.project, inp.issue, \"warning\", f\"not started — {out.reasons}\",\n"
     "                 verdict=out.verdict)\n",
     "",
     FEED),
    ("the words of a second repository's card are written on the default repository's", ACTIVITIES,
     "                judging[\"words\"] = _words_to_settle(project, tracker, _addressed(\n"
     "                    ticket if ticket is not None else tracker.get_ticket(inp.issue), inp.issue))\n",
     "                judging[\"words\"] = _words_to_settle(project, tracker, (\n"
     "                    ticket if ticket is not None else tracker.get_ticket(inp.issue)))\n"
     "                judging[\"asked\"], judging[\"ticket\"] = [], ticket\n",
     SECOND_REPO),
    ("the cards of the same requirement are not offered", WAITS,
     "        found += _executing(tickets, source.requirement, source.path)\n",
     "        pass\n",
     SAME_REQUIREMENT),
    ("a card closed without delivery is offered", WAITS,
     "            if ref != me and not withdrawn(t) and not waits_for_me(ref)]\n",
     "            if ref != me and not waits_for_me(ref)]\n",
     SAME_REQUIREMENT),
    ("a card that waits for this one is offered", WAITS,
     "            if ref != me and not withdrawn(t) and not waits_for_me(ref)]\n",
     "            if ref != me and not withdrawn(t)]\n",
     WAITS_BACK),
    ("a card it waits for already is not offered, and a person is asked for it", WAITS,
     "            if ref != me and not withdrawn(t) and not waits_for_me(ref)]\n",
     "            if ref not in {me, *map(_key, beside)} and not withdrawn(t) and not waits_for_me(ref)]\n",
     ALREADY),
    ("a range in the words offers its two ends alone", WAITS,
     "            *(str(n) for low, high in _RANGE.findall(words) if int(high) - int(low) <= 200\n"
     "              for n in range(int(low), int(high) + 1))]} | {\n",
     "            ]} | {\n",
     NAMED_TOO),
    ("the cards of a requirement the words name are not offered", WAITS,
     "        found += _executing(tickets, int(number))\n",
     "        pass\n",
     NAMED_TOO),
    ("the cards past the bound are dropped with no count", WAITS,
     "                  more=max(0, len(cards) - CARDS_SHOWN), beside=tuple(beside))\n",
     "                  more=0, beside=tuple(beside))\n",
     BOUNDED),

    # ── 5. every reader says them ──────────────────────────────────────────────────────────────
    ("TODAY'S DEFECT: the pickup says the card waits for the rest alone", ACTIVITIES,
     "                           unread=unread_of(read.get(ref)),\n",
     "",
     PICKUP),
    ("the board's cause is silent about a wait nobody could read", WAITS,
     "                          language=language, about=about, unread=unread)}\n",
     "                          language=language, about=about)}\n",
     BOARD),
    ("a person's words are said to be the Tech Lead's to settle", WAITS,
     "    who = (words[\"which_tech_lead\"] if by in (None, TECH_LEAD, PRODUCT_OWNER) else\n",
     "    who = (words[\"which_tech_lead\"] if True else\n",
     BOARD),
    ("a card filed undecided says nothing of its words on the board", WAITS,
     "        return None if not unread else {\n",
     "        return None if True else {\n",
     UNDECIDED),
    ("the Tech Lead's list of waits leaves out a card whose only wait is words", SIGHT,
     "        if not waits and not words:\n",
     "        if not waits:\n",
     TECH_LEAD),
    ("the Tech Lead's queue calls a card with words nobody read ready to start", SIGHT,
     "        if words:\n            tail += (",
     "        if False:\n            tail += (",
     TECH_LEAD),
    ("the product owner is told nobody decided, and not what the card says", MODEL,
     "    if parsed.waits_decided is None and not unread:\n",
     "    if parsed.waits_decided is None:\n",
     PRODUCT_OWNER),
]
