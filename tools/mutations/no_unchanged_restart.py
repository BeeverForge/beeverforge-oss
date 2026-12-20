"""A card that stopped with nothing delivered is not started again unchanged; a refinement is the
product owner's, never the lane's; the roles are told the lane — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_card_that_stopped_unchanged_is_not_started_again.py` unless
a row names another target:

  1. **A start remembers how the card last ended**: an ending without delivery (a refinement, a
     skip, a stop) is recorded through the card's door with the reason, when and a digest of what
     the next run would read — from the box's hand-back, the workflow's refinement end, a person's
     skip and the job's own settle.
  2. **Every start door refuses a card unchanged since**: the digest is the same, nothing lifted the
     ending through the platform, no person commented since; it is turned away to the backlog with
     one comment per (card, digest), never taking the lane — the pickup, the scan, a start by name
     and the ask to queue alike; a product admin's force starts it, recorded; a history that cannot
     be read is said once by name and the card is judged as it always was.
  3. **A refinement ends the job**: the run that found the card needs refinement does not park; the
     card goes back to the backlog with the run's own finding, to the product owner and its
     requester, never parked for it; twice unchanged, to the product admins; a former build's
     parks are ended once by the operator command.
  4. **The roles are told the lane**, its holder and since when, what waits and what frees it — and
     the floor only as the deployment's ceiling, never as free slots for a full lane.
"""

TEST = "tests/test_a_card_that_stopped_unchanged_is_not_started_again.py"
WORKFLOW = "tests/test_temporal_workflow.py"
REFINED_WF = (f"{WORKFLOW}::test_a_run_that_found_its_card_needs_refinement_ends_the_job_and_"
              f"frees_the_lane")
DECISION_WF = (f"{WORKFLOW}::test_a_refinement_that_asks_a_decision_is_about_the_run_and_still_"
               f"parks")
CLAIM_WF = (f"{WORKFLOW}::test_a_job_that_ended_for_refinement_releases_its_claim_on_a_shared_"
            f"board")
READY = ("tests/test_a_card_starts_only_when_it_is_ready.py::"
         "test_a_pass_that_changed_nothing_says_the_builder_gave_no_reason_and_quotes_its_last_"
         "words")
REFINEMENT = "beeverforge/contracts/refinement.py"

ENDINGS = "beeverforge/runtime/endings.py"
TABLE = "beeverforge/lifecycle/table.py"
HANDED_BACK = "beeverforge/lifecycle/handed_back.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW_PY = "beeverforge/runtime/temporal/workflow.py"
CATALOG = "beeverforge/actions/catalog.py"
ASKS_TL = "beeverforge/product/techlead_asks.py"
LANES = "beeverforge/runtime/lanes.py"
MODEL = "beeverforge/product/model.py"
SIGHT = "beeverforge/techlead/sight.py"
BOARD = "beeverforge/product/board_view.py"
MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    # ── 1. the ending is recorded, with a digest of what the next run would read ─────────────────
    ("the digest forgets what the card waits for", ENDINGS,
     '        "waits": (None if decided is None else\n',
     '        "waits": (None if True else\n'),

    ("the digest forgets every line of the text its fields do not name", ENDINGS,
     '        "text": _norm(getattr(ticket, "raw", "")),\n',
     '        "text": "",\n'),

    ("the box's refusal is recorded with no ending", HANDED_BACK,
     "            facts[endings.ENDED] = endings.stamp_for(",
     "            facts['unrecorded'] = endings.stamp_for("),

    ("a refusal leaves the card in Needs Action, under its park", TABLE,
     '        return (Column("backlog"), *_said(facts), Forget())',
     '        return (Column("needs_refinement"), *_said(facts), Forget())'),

    ("a person's skip is recorded with no ending", CATALOG,
     "                                    tracker=tracker, board=board, facts=ended,\n"
     "                                    event_id=left.get(\"event_id\", \"\"))\n",
     "                                    tracker=tracker, board=board, facts=None,\n"
     "                                    event_id=left.get(\"event_id\", \"\"))\n"),

    ("the job's own skip is settled with no ending", ACTIVITIES,
     "        facts[endings.ENDED] = await asyncio.to_thread(",
     "        facts['unrecorded'] = await asyncio.to_thread("),

    # ── 2. every start door refuses a card unchanged since ─────────────────────────────────────
    ("a correction through the door no longer lifts it", ENDINGS,
     '_NEUTRAL = frozenset({"promoted", "reordered", "filed", "promised", "parked", "refused",',
     '_NEUTRAL = frozenset({"edited", "promoted", "reordered", "filed", "promised", "parked", '
     '"refused",'),

    ("nothing after an ending ever lifts it", ENDINGS,
     "        if row.event in _NEUTRAL:\n            continue\n        break\n",
     "        continue\n"),

    # re-pinned 2026-12-11: the door counts `said_since`, shared with the run's brief (K7)
    ("a person's comment since the end lifts nothing", ENDINGS,
     "        if cut is None or when is None or when > cut:\n            out.append(said)",
     "        if False:\n            out.append(said)"),

    ("the platform's own comment is taken for a person's", ENDINGS,
     "    for said in found:",
     "    for said in [{'created_at': getattr(c, 'created_at', '')} for c in thread or []]:"),

    # RE-AIMED 2026-12-13: the cut is `lifts_after` now (the end of the newest run, `_the_cut`); the
    # line below it is only the fallback for a Held built without one, so cutting it proved nothing.
    # PROVEN BY A RUN THAT READ THE COMMENT AND WAS THEN SKIPPED OR STOPPED: refined, a comment, a
    # run, its skip — the fallback cuts at the refinement and the comment lifts the card. Two
    # refinements in a row (the test this row named first) give the fallback the same answer.
    ("a comment before the newest run that needed refinement lifts it", ENDINGS,
     "        if self.lifts_after:\n            return self.lifts_after\n",
     "        if False:\n            return self.lifts_after\n",
     TEST + "::test_a_comment_a_run_already_read_does_not_lift_the_card_when_that_run_is_skipped_"
     "or_stopped"),

    # RE-AIMED 2026-12-13: deleting the raise proved nothing — the `None` still reached
    # `said_since`, which refuses it with the same `Unread` (its own row is in
    # `what_lifted_the_hold_reaches_the_builder.py`) — and the test this row named never calls
    # `judge`. The cut is the defect the label names: the start door reads the unread thread as an
    # empty one, and the card is held although nobody could look whether a person lifted it.
    ("a thread that could not be read is taken for one nobody commented on", ENDINGS,
     "    if thread is None:\n        raise Unread(",
     "    if thread is None:\n        thread = []\n    if False:\n        raise Unread("),

    ("an ending recorded with no digest is judged as changed, silently", ENDINGS,
     "    if any(not e.digest for e in endings):\n        raise Unread(",
     "    if False:\n        raise Unread("),

    ("an unread history is said on every poll", ENDINGS,
     "    if key in _SAID_UNREAD:\n        return\n",
     ""),

    ("the card is told again on every poll", ENDINGS,
     "    first = not held.said\n",
     "    first = True\n"),

    ("two doors at once each write the comment", ENDINGS,
     'event_id=_event_id(name, held.card, held.digest) if first else "")',
     'event_id="")'),

    ("the turned-away move says nothing on the card", TABLE,
     # re-pinned 2026-12-12 (merged): a capability's move and a settled card's carry their
     # comment too
     '        said = (Comment(),) if ((facts.get(TURNED_AWAY) or facts.get(CANNOT_YET)\n'
     '                                 or facts.get("settled"))\n'
     '                                and facts.get("note")) else ()',
     '        said = ()'),

    ("the poller starts a card unchanged since it ended", ACTIVITIES,
     "    admitted = await not_unchanged_since_it_ended(project, admitted, read, tracker=tracker,\n"
     "                                                  board=board)\n",
     ""),

    ("the manual scan starts a card unchanged since it ended", CATALOG,
     "    turned_away = [ref for ref in asked if ref not in kept]\n",
     "    turned_away = []\n"),

    ("a start by name starts a card unchanged since it ended", CATALOG,
     "    bad, as_it_is = await _unchanged_since_it_ended(found, issue, by=by, force=_said_yes(force))",
     "    bad, as_it_is = None, \"\""),

    ("anybody may force a card that stopped unchanged", CATALOG,
     "    if not _a_product_admin(found, by):\n        return refused(DENIED, f\"only a product admin "
     "of {found.name} (`product.admins`) may start \"",
     "    if False:\n        return refused(DENIED, f\"only a product admin "
     "of {found.name} (`product.admins`) may start \""),

    ("a forced start is not recorded", ENDINGS,
     '    log.warning("%s %s %s started unchanged since it %s on %s — %s forced it", FORCED,',
     '    log.info("%s %s %s started unchanged since it %s on %s — %s forced it", "",'),

    ("the ask to queue queues a card unchanged since it ended", ASKS_TL,
     '    said = await asyncio.to_thread(unchanged, ticket) if callable(unchanged) else ""',
     '    said = ""'),

    # ── 3. a refinement ends the job, and is the product owner's ─────────────────────────────────
    # RE-PINNED 2026-12-10 (both): whose a needs-refinement end is — the state, no decision to
    # answer, a cause the product owner owns — is asked of `refinement.goes_to_the_product_owner`
    ("a run that found its card needs refinement parks on the lane again", WORKFLOW_PY,
     "                if (refinement.goes_to_the_product_owner(result)\n",
     "                if (False\n",
     REFINED_WF),

    ("a refinement that asks a decision ends the job too", REFINEMENT,
     "            and not getattr(result, \"decision\", None)\n",
     "",
     DECISION_WF),

    ("an ending for refinement is journalled as a park to dismiss", WORKFLOW_PY,
     "        await self._journal_outcome(params, AWAITING_REFINEMENT if refined else "
     "result.state.value,",
     "        await self._journal_outcome(params, result.state.value,",
     REFINED_WF),

    ("an ending for refinement keeps the card's claim", WORKFLOW_PY,
     "        if refined or result.state not in _PARKS_KEEP_THE_CLAIM:",
     "        if result.state not in _PARKS_KEEP_THE_CLAIM:",
     CLAIM_WF),

    # RE-PINNED 2026-12-10: what the agent left is quoted as its last words, beside "the builder
    # gave no reason" — the builder's finding, when it gave one, speaks alone
    ("the finding is the generic remedy again, not what the agent left", MACHINE,
     '    left = (f" Its last words: “{said}”" if said else',
     '    left = (" Name the file or behaviour that should change." if said else',
     READY),

    # re-pinned 2026-12-11 (ready-before-the-lane): the proposed wording travels beside them
    ("the card awaiting refinement is parked for its question", ENDINGS,
     'park=False, group="gate", asked_of=admins,',
     'park=True, group="gate", asked_of=admins,'),

    ("the refinement is asked as a stopped card's question", ENDINGS,
     'park=False, group="gate", asked_of=admins,',
     'park=False, group="now", asked_of=admins,'),

    ("a refinement that came back twice goes to its requester again", ENDINGS,
     'park=False, group="gate", asked_of=admins,',
     'park=False, group="gate", asked_of=(),'),

    ("a refinement that comes back twice is never said twice", ENDINGS,
     "    twice = (len(endings) >= 2 and bool(endings[0].digest)",
     "    twice = (len(endings) >= 3 and bool(endings[0].digest)"),

    ("the operator command marks the card and leaves its job parked on the lane", CATALOG,
     '            await tv.act_job(client, name, issue, action="skip")\n',
     "            pass\n"),

    # ── 4. the roles are told the lane ────────────────────────────────────────────────────────
    ("a lane with its one card running is said to have room", LANES,
     '"full": len(live) >= int(lane), "holders": holders,',
     '"full": len(live) > int(lane), "holders": holders,'),

    ("the cards waiting behind the lane are not told", LANES,
     '"waiting": [str(c) for c in waits if str(c) not in running],',
     '"waiting": [],'),

    ("the card that holds the lane is not told", LANES,
     "    for holder in lane[\"holders\"]:\n        what = (",
     "    for holder in []:\n        what = ("),

    ("the floor's other slots are said free for a full lane", LANES,
     "        + f\"; it is not {project}'s limit: a project's cards wait on its own lane, whatever "
     "the \"",
     "        + \"; the other slots are free\" + f\"\""),

    ("the role is told the floor again, not the lane", MODEL,
     "    lines = (_lane_lines(lane, card=job.get(\"issue\")) if lane is not None else",
     "    lines = ([\"- it holds one of this deployment's job slots\"] if lane is not None else"),

    ("the Tech Lead is not told the lane", SIGHT,
     "        lines += [\"## The project's lane\", \"\", *lanes.told_lines(lane), \"\"]",
     "        lines += []"),

    ("the board says nothing of a card awaiting refinement", BOARD,
     "        card[\"awaiting_refinement\"] = (None if found is None else {",
     "        card[\"awaiting_refinement\"] = (None if True else {"),

    # the ending is dated when the run stopped (found on a deployment: a card parked for a day)
    ("the operators' command dates the ending at the command, not when the run stopped", CATALOG,
     'box_said=False, by=str(by), asking=None, at=str(parked.get("parked_at") or ""))',
     'box_said=False, by=str(by), asking=None)', TEST),

    ("an ending forgets when the run stopped", ENDINGS,
     "requirement=requirement, found_by=found_by, at=_when_it_stopped(at))",
     "requirement=requirement, found_by=found_by)", TEST),

    ("a park dated in the future dates its ending in the future", ENDINGS,
     "    if moment is None or moment > datetime.now(UTC):\n",
     "    if moment is None:\n"),

    ("a park dated unreadably dates its ending unreadably", ENDINGS,
     "    if moment is None or moment > datetime.now(UTC):\n        return \"\"\n",
     "    if moment is None:\n        return str(at)\n    if moment > datetime.now(UTC):\n"
     "        return \"\"\n"),

    # review fixes: a comment a run read does not lift the card again
    ("a skip or a stop after a run is cut at the older refinement, not at the run's end", ENDINGS,
     "        if i + 1 < len(endings) and any(\n",
     "        if False and i + 1 < len(endings) and any(\n"),

    ("a skip that ran nothing cuts at its own moment", ENDINGS,
     "        if i + 1 < len(endings) and any(\n                endings[i + 1].seq < r.seq < ending.seq",
     "        if i + 1 < len(endings) and any(\n                True or endings[i + 1].seq < r.seq < ending.seq"),

    # review fixes: the force is the product's admin check, never the channel's say-so
    ("the command line is not the only way past the product's admin list", CATALOG,
     '    if getattr(by, "via", "") == "cli":\n        return True\n    if by.has_role("product-owner"):\n',
     '    if getattr(by, "via", "") in ("cli", "panel"):\n        return True\n    if by.has_role("product-owner"):\n'),

    ("anybody may force an unchanged card", CATALOG,
     "    if not _a_product_admin(found, by):\n        return refused(DENIED, f\"only a product admin of {found.name} (`product.admins`) may start \"",
     "    if False:\n        return refused(DENIED, f\"only a product admin of {found.name} (`product.admins`) may start \""),
]
