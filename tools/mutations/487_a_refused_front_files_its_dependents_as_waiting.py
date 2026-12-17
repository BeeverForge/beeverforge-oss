"""A refused front files its dependents as waiting, and the breakdown reports one short summary
with whole titles (#487), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/487_a_refused_front_files_its_dependents_as_waiting.py

One row per new check, each aimed at the test that proves it:

  1. the waiting rule in the filing loop, down the chain to the front not filed, and a waiting
     front that is itself refused is its own front not filed;
  2. the waiting mark on the card's body;
  3. the two `[:80]` cuts that went (out of time, a card filed meanwhile);
  4. the summary: used by the reply, carrying each front's title, its cause and the fronts
     waiting on it;
  5. the open question: the rubric's critical failure, the judge's proposed answer read, the
     refusal's kind, carried onto the result, and asked in the summary;
  6. #576's concern, kept: the queue proposal leaves out a card filed waiting while the front it
     waits on is not on the board, and names it with what it waits on; and the summary matches a
     waiting front to the front it waits on by position, never by title; the mark reads back a
     title that carries a closing quote whole;
  7. review of PR #867: a front already on the board is neither recorded as waiting nor counted as
     filed, and is said in its own sentence; the panel's rows carry the front's fields, so the
     panel says the same summary; a card filed waiting is not ready work; the card left out says
     how to release it when its front was filed under another title.
"""

TEST = "tests/test_a_refused_front_files_its_dependents_as_waiting.py"
WAITS = "tests/test_a_front_waits_on_the_front_it_builds_on.py"

MODULE = "beeverforge/product/module.py"
AUTHORING = "beeverforge/product/authoring.py"
CONFIRM = "beeverforge/product/confirm.py"
VOICE = "beeverforge/product/voice.py"
CARDS = "beeverforge/product/cards.py"
RUBRIC = "beeverforge/org_defaults/cards/rubric.yaml"

FILED_WAITING = TEST + "::test_the_fronts_on_a_refused_one_are_filed_in_the_backlog_waiting_on_it"
SUMMARY = TEST + "::test_the_breakdown_is_told_as_one_short_summary"
OPEN_QUESTION = TEST + "::test_an_open_question_refusal_asks_it_with_a_proposed_answer"
NAMESAKE = TEST + "::test_a_front_waits_under_the_front_it_builds_on_not_under_its_namesake"
QUEUE_LEFT = TEST + "::test_the_queue_proposal_offers_no_waiting_front_and_names_it"
QUEUE = "beeverforge/product/queue.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
ON_THE_BOARD = TEST + "::test_a_front_already_on_the_board_is_not_recorded_as_waiting"
SAID_ALREADY = TEST + "::test_a_front_already_on_the_board_is_said_as_already_there_not_as_filed"
NOT_READY = TEST + "::test_a_card_filed_waiting_is_not_ready_work"
RELEASED = TEST + "::test_the_proposal_says_how_to_release_a_card_whose_front_came_back_renamed"
PANEL = ("tests/test_a_breakdown_says_what_did_not_land_on_every_surface.py"
         "::test_the_acceptance_says_the_same_summary_as_the_conversation")

MUTATIONS = [
    # 1. the waiting rule
    ("TODAY'S DEFECT: a front on a refused one is filed with no waiting mark", MODULE,
     "                waits = _waited_on(draft, filed, root)\n",
     "                waits = None\n",
     FILED_WAITING),
    ("a front down the chain does not wait on the front not filed", MODULE,
     "        if base in root:\n            return root[base]\n",
     "",
     FILED_WAITING),
    ("a waiting front the review refused is still counted as waiting", MODULE,
     "                if waits is not None and filed[index].ok and not filed[index].existed:\n",
     "                if waits is not None and not filed[index].existed:\n",
     WAITS + "::test_a_waiting_front_the_review_refuses_is_its_own_front_not_filed"),

    # 2. the mark on the card
    # re-pinned 2026-12-14: the section is written, read and taken out in one module
    ("the card filed waiting does not say what it waits on", "beeverforge/contracts/waiting.py",
     "    if not title:\n        return \"\"\n    return (f\"\\n\\n## Waiting on",
     "    if True:\n        return \"\"\n    return (f\"\\n\\n## Waiting on",
     FILED_WAITING),
    ("the breakdown never tells the card what its front waits on", MODULE,
     "                waiting_on = fronts[waits].title.strip() if waits is not None else \"\"\n",
     '                waiting_on = ""\n',
     FILED_WAITING),

    # 3. whole titles
    ("the out-of-time sentence cuts the title at 80", MODULE,
     '                    breakdown_said("out_of_time", title=draft.title.strip(), language=lang),',
     '                    breakdown_said("out_of_time", title=draft.title.strip()[:80], '
     'language=lang),',
     TEST + "::test_a_front_out_of_time_is_named_whole"),
    ("the sentence of a card filed meanwhile cuts the title at 80", MODULE,
     '        return _because(_held(breakdown_said("carried_meanwhile", title=draft.title.strip(),',
     '        return _because(_held(breakdown_said("carried_meanwhile", '
     'title=draft.title.strip()[:80],',
     TEST + "::test_a_front_held_by_a_card_filed_meanwhile_is_named_whole"),

    # 4. the summary
    ("the reply is the chain of sentences again", CONFIRM,
     '    return bool(failed) and all(getattr(r, "front", "") for r in results)\n',
     "    return False\n",
     SUMMARY),
    ("a result carries no front, so the summary is never reached", MODULE,
     "    return replace(result, front=fronts[index].title.strip(),\n",
     '    return replace(result, front="",\n',
     SUMMARY),
    ("the summary names no front waiting on the one not filed", CONFIRM,
     "                  [w.front for w in landed if getattr(w, \"waiting_at\", 0) == at],\n",
     "                  [],\n",
     SUMMARY),
    ("two fronts of one title are matched by title, and mixed up", CONFIRM,
     "                  [w.front for w in landed if getattr(w, \"waiting_at\", 0) == at],\n",
     "                  [w.front for w in landed if w.waiting_on == r.front],\n",
     NAMESAKE),
    ("a front filed waiting carries no position of the front it waits on", MODULE,
     "                   waiting_at=waits + 1 if waits is not None else 0)\n",
     "                   waiting_at=0)\n",
     SUMMARY),
    ("the review's cause is not carried, so the summary says the whole sentence", MODULE,
     '                       because=str(why), question=asks.get("question", ""),\n',
     '                       because="", question=asks.get("question", ""),\n',
     SUMMARY),

    # 5. the open question
    ("the shipped rubric has no open-question failure", RUBRIC,
     "  - id: decides_open_question\n",
     "  - id: decides_an_open_question\n",
     OPEN_QUESTION),
    ("the judge's proposed answer is not read", CARDS,
     '                  proposed=_one_line(raw.get("proposed")),\n',
     "",
     OPEN_QUESTION),
    ("an open question refuses as a plain review refusal", CARDS,
     "    if said is None or OPEN_QUESTION not in said.critical or not said.ask:\n",
     "    if True:\n",
     OPEN_QUESTION),
    ("the refusal's question is dropped from the result", MODULE,
     '                       because=str(why), question=asks.get("question", ""),\n',
     '                       because=str(why), question="",\n',
     OPEN_QUESTION),
    ("the summary does not ask the question", VOICE,
     "        if question:\n            out += said(",
     "        if False:\n            out += said(",
     OPEN_QUESTION),

    # 6. #576's concern, kept: a card filed waiting is never offered for the queue
    # re-pinned 2026-12-14: a card in a circle of waits is left out beside it
    ("TODAY'S DEFECT: the queue proposal offers a card waiting on a front not filed", MODULE,
     '    candidates = [t for t in candidates if t.number not in left and t.number not in round_]\n',
     '    candidates = [t for t in candidates if t.number not in round_]\n',
     QUEUE_LEFT),
    # re-pinned 2026-12-14: moved with the section
    ("the waiting mark is not read back from the card", "beeverforge/contracts/waiting.py",
     "    return \" \".join(found.group(1).split()) if found else \"\"\n",
     "    return \"\"\n",
     QUEUE_LEFT),
    # RE-PINNED 2026-12-12: a title is compared as a person reads it (`queue._as_titled`)
    ("a card waits on for ever, even once its front is on the board", QUEUE,
     "            if title and _as_titled(title) not in on_the_board}\n",
     "            if title}\n",
     QUEUE_LEFT),
    ("the proposal does not say which cards it left out, nor on what they wait", MODULE,
     "        proposal.left_waiting = said_waiting\n",
     "",
     QUEUE_LEFT),
    # re-pinned 2026-12-14: moved with the section
    ("the waiting mark stops at the first closing quote inside the title", "beeverforge/contracts/waiting.py",
     '^## Waiting on[ \\t]*\\n+This card builds on “([^\\n]+?)”, a part of ",\n',
     '^## Waiting on[ \\t]*\\n+This card builds on “([^”]+)”",\n',
     TEST + "::test_the_waiting_mark_reads_back_a_title_that_carries_a_closing_quote"),

    # 7. review of PR #867
    ("a front already on the board is recorded as waiting on the refused one", MODULE,
     "                if waits is not None and filed[index].ok and not filed[index].existed:\n",
     "                if waits is not None and filed[index].ok:\n",
     ON_THE_BOARD),
    ("a card already on the board is counted as filed", CONFIRM,
     "    out = head + breakdown_summary(len(fresh), len(results), not_filed, language=lang,\n",
     "    out = head + breakdown_summary(len(landed), len(results), not_filed, language=lang,\n",
     SAID_ALREADY),
    ("the card already on the board is not handed to the summary", CONFIRM,
     "                                   already=already)\n",
     "                                   already=())\n",
     SAID_ALREADY),
    ("the summary does not say the card already on the board", VOICE,
     "                                             refs=_joined([ref_label(r) for r in already],\n"
     "                                                          said(\"and\")))",
     "                                             refs=\"\")",
     SAID_ALREADY),
    ("the panel's rows carry no front, so the panel says the old sentences", ACTIVITIES,
     "            **{name: str(getattr(r, name, \"\") or \"\") for name in _FRONT_FIELDS},\n",
     "",
     PANEL),
    ("the panel's rows carry no position of the front waited on", ACTIVITIES,
     # re-pinned when the row learned `retry` and `notice`, which follow it
     "            \"waiting_at\": int(getattr(r, \"waiting_at\", 0) or 0),\n",
     "",
     PANEL),
    ("a card filed waiting is counted as ready work", QUEUE,
     "    out.ready = [n for n in out.ready if n not in held]\n",
     "",
     NOT_READY),
    ("the card left out says no remedy for a front filed under another title", VOICE,
     "        + _pick(_QUEUE_RELEASE_MANY if len(cards) > 1 else _QUEUE_RELEASE_ONE, language)\n",
     "",
     RELEASED),
]
