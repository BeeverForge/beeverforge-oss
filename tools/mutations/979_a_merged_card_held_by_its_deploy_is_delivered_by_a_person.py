"""A merged card its watched deploy held is delivered by a person, and a close never records merged
work as withdrawn (#979).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/979_a_merged_card_held_by_its_deploy_is_delivered_by_a_person.py

The claims:

  · the note the watch leaves on a card it holds names the act that delivers it, with the card's
    project and number, and that act — `card_move` into Done, as written, by the real CLI, or the
    board's drag by the column's own name — delivers it: Done and closed as delivered, through the
    card's door as `delivered`, the person named on the card, the delivery announced to whoever
    asked, the job's ending journalled;
  · it is refused, moving and recording nothing, for a card whose pull request did not merge, for a
    merged card its deploy does not hold (still watched, at a production gate, queued again, taken
    up again by a job), for one a job waits on, and where the deployment keeps no record;
  · the record's readings: the job's telling stands for where the card is in neither order, only
    the job's own settle at the merge is the merge a deploy's hold follows, and a later change or a
    reopen ends the merged reading;
  · a close of a merged card records it as delivered — the board's, on the door's path and the
    product role's, and the product view's own control — and the close control asks the same
    reading, so it says so before it is pressed, a merged card back in the queue included; a merged
    card is never removed;
  · the job settles a card `merged` only where the watched deploy is the last stage, which is the
    one settle the gate trusts.

The last row cuts the workflow's call, which only the engine runs, so its target is the engine
test in `test_delivered_means_the_last_declared_stage.py`.
"""

TEST = "tests/test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person.py"
ENGINE_TEST = ("tests/test_delivered_means_the_last_declared_stage.py::"
               "test_a_held_card_is_delivered_by_the_act_its_note_names_once_the_change_is_live")

CATALOG = "beeverforge/actions/catalog.py"
READING = "beeverforge/lifecycle/reading.py"
AFTER_MERGE = "beeverforge/after_merge.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    # ── the act ──────────────────────────────────────────────────────────────────────────────
    ("THE DEFECT ITSELF: a person's move into Done is refused for every card", CATALOG,
     "    if await asyncio.to_thread(_into_done, board, wanted):\n",
     "    if False:\n"),
    ("the note's neutral key is not read, so on a board that renamed its Done the command on the "
     "card answers that there is no such column", CATALOG,
     '    return wanted.strip().casefold() == after_merge.INTO or stage_key(board, wanted) == '
     '"done"\n',
     '    return stage_key(board, wanted) == "done"\n'),
    ("the move is recorded as a withdrawal, and the requester told it will not be built", CATALOG,
     "        proj, issue, CardEvent.DELIVERED, by=by,\n",
     "        proj, issue, CardEvent.CLOSED, by=by,\n"),
    ("the card does not say who said the change is live", CATALOG,
     "    note = after_merge.deployed_by_hand(str(by))\n",
     '    note = ""\n'),
    ("the journal goes on saying the job is on hold", CATALOG,
     "    await asyncio.to_thread(_journal_the_delivery, proj, canonical_ref(issue), by=by, "
     "note=note)\n",
     ""),
    ("the engine is not asked, so a card a job waits on is delivered from under it", CATALOG,
     "        facts={\"note\": note, \"job_state\": \"done\"}, act=no_job_waits, tracker=tracker, "
     "board=board,\n",
     "        facts={\"note\": note, \"job_state\": \"done\"}, act=None, tracker=tracker, "
     "board=board,\n"),

    # ── the refusals ─────────────────────────────────────────────────────────────────────────
    ("the column is not asked, so a card a job took up again is delivered under it", CATALOG,
     '    if stage.key != "needs_action":\n',
     "    if False:\n"),
    ("the merge is not asked, so a card parked before any merge is refused for the wrong reason",
     CATALOG,
     "    if not reading.its_pull_request_merged(history):\n        return f\"{opening} {issue}'s "
     "record holds no merge",
     "    if False:\n        return f\"{opening} {issue}'s record holds no merge"),
    ("the deploy's hold is not asked, so a card at a production gate is delivered past its "
     "release", CATALOG,
     "        return f\"{opening} {issue}'s record holds no merge of its pull request. {closing}\"\n"
     "    if not reading.held_by_its_deploy(history):\n",
     "        return f\"{opening} {issue}'s record holds no merge of its pull request. {closing}\"\n"
     "    if False:\n"),
    ("a deployment with no record is told the card did not merge, not that nothing can say",
     CATALOG,
     "    history, unread = _the_cards_record(proj, issue)\n    if history is None:\n        "
     "return (f\"{opening}",
     "    history, unread = _the_cards_record(proj, issue)\n    if False:\n        "
     "return (f\"{opening}"),

    # ── the record's readings ────────────────────────────────────────────────────────────────
    ("the job's telling stands for where the card is, so a card told after its park is never "
     "delivered", READING,
     "             if str(getattr(row, \"event\", \"\") or \"\") not in MOVES_NOTHING and not "
     "_a_telling(row)]\n",
     "             if str(getattr(row, \"event\", \"\") or \"\") not in MOVES_NOTHING]\n"),
    ("any merge is the job's settle, so a box's merge and a park read as a deploy's hold", READING,
     '    settled = [i for i, row in enumerate(moves) if _settled(row, "merged", "merged")]\n',
     '    settled = [i for i, row in enumerate(moves) if row.event == "merged"]\n'),
    ("any park after the merge is the watch's, whoever parked it and why", READING,
     '            and _settled(after[0], "parked", "on_hold"))',
     '            and after[0].event == "parked")'),
    ("a later change, or a reopen, does not end the merged reading", READING,
     '_WHICH_CHANGE = frozenset({"pr_opened", "merged", "reopened"})\n',
     '_WHICH_CHANGE = frozenset({"merged"})\n'),

    # ── the close ────────────────────────────────────────────────────────────────────────────
    ("merged work closes as withdrawn again, its requester told it will not be built", CATALOG,
     "    return has_finished(key) or _its_pull_request_merged(proj, issue)\n",
     "    return has_finished(key)\n"),
    ("the board's close reads the column alone", CATALOG,
     "    delivered = await asyncio.to_thread(_closes_delivered, proj, stage.key, issue)\n",
     "    delivered = has_finished(stage.key)\n"),
    ("the product view's close reads the column alone", CATALOG,
     "    delivered = not removing and await asyncio.to_thread(_closes_delivered, proj, stage.key,\n"
     "                                                         stage.ref or ref)\n",
     "    delivered = not removing and stage.key == \"done\"\n"),
    ("the close control asks a narrower question than the close, so a merged card back in the "
     "queue is said to close as not done and is recorded as delivered", CATALOG,
     "    closes_delivered = _closes_delivered(proj, key, ref)\n",
     "    closes_delivered = finished or (started and _closes_delivered(proj, key, ref))\n"),
    ("a merged card back in the backlog is removed, erasing what it shipped", CATALOG,
     "        if await asyncio.to_thread(_its_pull_request_merged, proj, stage.ref or issue):\n",
     "        if False:\n"),

    # ── which settle the gate trusts ─────────────────────────────────────────────────────────
    ("the job settles a card merged whatever follows its merge, so a chain's card reads as held "
     "by a deploy", WORKFLOW,
     "            if deploy_is_last:\n                # IN REVIEW, SAID ON THE CARD",
     "            if True:\n                # IN REVIEW, SAID ON THE CARD"),

    # ── the note ─────────────────────────────────────────────────────────────────────────────
    ("the note names an act that is refused", AFTER_MERGE,
     'DELIVER_IT = "card_move"\n',
     'DELIVER_IT = "card_close"\n'),
    ("the watch's note names no card, so the command it prints cannot be run as written",
     WORKFLOW,
     "                                              project=inp.project, issue=inp.issue))\n",
     "                                              ))\n",
     ENGINE_TEST),
]
