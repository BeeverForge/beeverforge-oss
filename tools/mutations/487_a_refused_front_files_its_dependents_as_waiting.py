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
     refusal's kind, carried onto the result, and asked in the summary.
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
     "                if waits is not None and filed[index].ok:\n",
     "                if waits is not None:\n",
     WAITS + "::test_a_waiting_front_the_review_refuses_is_its_own_front_not_filed"),

    # 2. the mark on the card
    ("the card filed waiting does not say what it waits on", AUTHORING,
     "    if not title:\n        return \"\"\n    return (f\"\\n\\n## Waiting on",
     "    if True:\n        return \"\"\n    return (f\"\\n\\n## Waiting on",
     FILED_WAITING),
    ("the breakdown never tells the card what its front waits on", MODULE,
     "                fence.waiting_on = fronts[waits].title.strip() if waits is not None"
     " else \"\"\n",
     '                fence.waiting_on = ""\n',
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
     "    return replace(result, front=draft.title.strip(),\n",
     '    return replace(result, front="",\n',
     SUMMARY),
    ("the summary names no front waiting on the one not filed", CONFIRM,
     "                  [w.front for w in landed if w.waiting_on == r.front],\n",
     "                  [],\n",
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
]
