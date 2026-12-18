"""A card of a requirement that only its writer can mend is asked for again on the breakdown's
next round, bounded, and told to the operators when none is left; the person reads which card,
what happens next and that they need do nothing; a question the requirement leaves open is still
theirs — proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_card_only_its_writer_can_mend_is_never_the_persons_task.py

The claims, each a row:

  1. who mends what: the requester only an open question, the writer everything else;
  2. the module: a round left asks for the card again and says so; none left tells the operators,
     names the notice, and the person reads what happens next, never the cause;
  3. the round reaches the filing: the workflow hands it to each round, the worker and the module
     hand it on, and the row carries `retry` and `notice` back;
  4. the rounds: the next one runs when a card is asked for again, at most `BREAKDOWN_ROUNDS`,
     the last told none follows, and each round's telling under its own id;
  5. the acceptance whose card is retried is not told to ask again, and no sentence says "frente".
"""

TEST = "tests/test_a_card_only_its_writer_can_mend_is_never_the_persons_task.py"
CARDS = "beeverforge/product/cards.py"
MODULE = "beeverforge/product/module.py"
VOICE = "beeverforge/product/voice.py"
CONFIRM = "beeverforge/product/confirm.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
IO = "beeverforge/runtime/temporal/io.py"

MUTATIONS = [
    # 1. who mends what
    ("a question the requirement leaves open is taken away from the person", CARDS,
     '    return isinstance(why, Problem) and why.kind == "open_question"\n',
     "    return False\n"),
    ("every refusal is handed to the person as theirs", MODULE,
     "    if the_requesters(why):\n",
     "    if True:\n"),

    # 2. the module
    ("no card is ever asked for again", MODULE,
     "    if filing.rounds_left > 0:\n",
     "    if False:\n"),
    # re-pinned 2026-12-14: with what the checks found
    ("a card asked for again does not say so to the workflow", MODULE,
     '        return WriteResult(ok=False, refusal=NOT_VALID, retry=True, found=str(why),\n',
     '        return WriteResult(ok=False, refusal=NOT_VALID, retry=False, found=str(why),\n'),
    ("the person reads the cause instead of what happens next", MODULE,
     '                           detail=breakdown_said("rewriting", title=title, language=lang),\n',
     '                           detail=breakdown_said("not_vetted", title=title, why=why,\n'
     "                                                 language=lang),\n"),
    ("the operators are never told", MODULE,
     "    return notice.notify(project, seen=seen, conversation=filing.conversation,\n"
     "                         by=notice.PRODUCT, language=lang)\n",
     '    return notice.Notice(id="", token="", said="")\n'),
    # re-pinned 2026-12-14: with what the checks found
    ("the result does not name the notice", MODULE,
     '    return WriteResult(ok=False, refusal=NOT_VALID, notice=told.id, found=str(why),\n',
     '    return WriteResult(ok=False, refusal=NOT_VALID, notice="", found=str(why),\n'),
    ("the operators read nothing of the card's requirement", MODULE,
     '                          number=f"REQ-{int(number):04d}" if number is not None else "?")\n',
     '                          number="?")\n'),

    # 3. the round reaches the filing, and comes back
    ("the filing is never told a round follows", MODULE,
     "                                                       rounds_left=rounds_left,\n",
     ""),
    ("the module's door drops the round", MODULE,
     "                                conversation=conversation, requester=requester,\n"
     "                                rounds_left=rounds_left, asked_for=asked_for)\n",
     "                                conversation=conversation, requester=requester,\n"
     "                                asked_for=asked_for)\n"),
    ("the worker drops the round", ACTIVITIES,
     "                                   conversation=inp.conversation, requester=inp.requester,\n"
     "                                   rounds_left=inp.rounds_left)\n",
     "                                   conversation=inp.conversation, requester=inp.requester)\n"),
    ("the worker's module call drops the round", ACTIVITIES,
     "                                                        requester=requester,\n"
     "                                                        rounds_left=rounds_left)\n",
     "                                                        requester=requester)\n"),
    ("the row drops the retry", ACTIVITIES,
     '            "retry": bool(getattr(r, "retry", False)),\n',
     '            "retry": False,\n'),
    ("the row drops the notice", ACTIVITIES,
     '            "notice": str(getattr(r, "notice", "") or "")}',
     '            "notice": ""}'),

    # 4. the rounds
    ("no next round ever runs", WORKFLOW,
     '                if rounds_left <= 0 or not any(isinstance(r, dict) and r.get("retry")\n',
     '                if True or not any(isinstance(r, dict) and r.get("retry")\n'),
    ("every round is told another follows it", WORKFLOW,
     # RE-PINNED 2026-12-18: the call sits inside the try that runs a round again
     '                        inp.model_copy(update={"rounds_left": rounds_left}),\n',
     '                        inp.model_copy(update={"rounds_left": 1}),\n'),
    ("a breakdown runs one round only", IO,
     "BREAKDOWN_ROUNDS = 2\n",
     "BREAKDOWN_ROUNDS = 1\n"),
    ("every round is told under one id, and the second is dropped", ACTIVITIES,
     '        again = f"-left{inp.rounds_left}" if inp.rounds_left else ""\n',
     '        again = ""\n'),

    # 5. the telling
    ("the acceptance whose card is retried is told to ask again", CONFIRM,
     '    if asked_for or any(getattr(r, "ok", False) or getattr(r, "retry", False)\n'
     '                        or getattr(r, "notice", "") for r in results):\n',
     '    if asked_for or any(getattr(r, "ok", False) for r in results):\n'),
    ("a held card is a front again", VOICE,
     '"segurei o cartão “{title}”:',
     '"segurei a frente “{title}”:'),
]
