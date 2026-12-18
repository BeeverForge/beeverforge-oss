"""A card whose change merged with no job behind it is finished — proven by breaking it.

THE CLAIMS:

  1. **The round finishes a merged card no job holds**, through its own door, in a work column; an
     operator's check does the same for a project that declares no deploy and no chain after it.
  2. **Never twice, never under a job, never over a red deploy**: a job on the card, a watch that
     runs, a watch that ended, a deploy that went red and waits for a green run, an engine that
     could not be read: nothing is started or closed, and the log says which.
  3. **Two looks at once make one watch and one delivery.**
"""

TEST = "tests/test_a_card_whose_change_merged_with_no_job_is_finished_by_the_round.py"
ROUNDS = "tests/test_a_project_s_rounds_run_whatever_its_pickup_says.py"
CHECK = "tests/test_the_techlead_acts_when_asked.py"

CATALOG = "beeverforge/actions/catalog.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    # ── 1. what is finished ────────────────────────────────────────────────────────────────────
    ("the round does not look at a work column", CATALOG,
     "in_work = applying and _said_yes(finish_merged) and key in WORK_KEYS",
     "in_work = False"),

    ("a card a job still holds is taken for one no job holds", CATALOG,
     "if state.kind == card_state.MERGED and not state.job_state:",
     "if state.kind == card_state.MERGED:"),

    ("a project with a chain after the merge has the merge for its delivery", CATALOG,
     "if watch is None and getattr(manifest, \"environments\", None):",
     "if False:", CHECK),

    ("a project with no deploy is refused as before", CATALOG,
     "    if watch is None:\n"
     "        return await _the_merge_is_the_delivery(proj, str(issue), str(pr), by=by)\n",
     "    if watch is None:\n        return refused(INVALID, \"nothing to check\")\n"),

    ("the look at a later green run does not take the merged pull request for the merge", CATALOG,
     "                                                 held_by_the_facts=True)",
     "                                                 held_by_the_facts=False)"),

    ("the hourly round never asks for merged cards", ACTIVITIES,
     "    await _the_rounds_merged_cards(project)\n",
     "", ROUNDS),

    ("the round's step does not ask to finish them", ACTIVITIES,
     "                                    only_work=True, finish_merged=True, by=actions.Actor(",
     "                                    only_work=True, by=actions.Actor("),

    ("the round asks for no restriction, so it settles needs-action cards too", ACTIVITIES,
     "                                    only_work=True, finish_merged=True, by=actions.Actor(",
     "                                    finish_merged=True, by=actions.Actor("),

    ("`only_work` still looks at the needs-action columns", CATALOG,
     "if (key not in WAITING_ON_A_PERSON_KEYS or _said_yes(only_work)) and not in_work:",
     "if (key not in WAITING_ON_A_PERSON_KEYS or False) and not in_work:"),

    ("the round's step lets the act's failure through", ACTIVITIES,
     "    except Exception as exc:  # noqa: BLE001 — the round goes on; said by name\n"
     "        activity.logger.warning(\"BEEVERFORGE_MERGED_CARDS_FAILED",
     "    except KeyError as exc:  # noqa: BLE001 — the round goes on; said by name\n"
     "        activity.logger.warning(\"BEEVERFORGE_MERGED_CARDS_FAILED"),

    ("a card the round delivered is also listed as one that stays", CATALOG,
     "                    finished.append(row)\n                    continue\n",
     "                    finished.append(row)\n"),

    ("a card whose state could not be told is skipped in silence", CATALOG,
     "            elif state.kind in (card_state.UNKNOWN, card_state.UNREADABLE):",
     "            elif False:"),

    ("a job list that cannot be read is a conflict for the check", CATALOG,
     "        # AN UNREAD SOURCE IS `unavailable`, which can safely be asked again\n"
     "        return refused(UNAVAILABLE, job.cannot_tell)",
     "        return refused(CONFLICT, job.cannot_tell)"),

    ("a job list that fails at the door is a conflict", CATALOG,
     "            return refused(UNAVAILABLE, job.cannot_tell)\n        if job.running:\n"
     "            return refused(CONFLICT, f\"#{issue} has a job on it again",
     "            return refused(CONFLICT, job.cannot_tell)\n        if job.running:\n"
     "            return refused(CONFLICT, f\"#{issue} has a job on it again"),

    ("the delivery's line on the card says nothing of why", CATALOG,
     "        facts={\"note\": after_merge.NOTHING_FOLLOWS, \"job_state\": \"done\"},",
     "        facts={\"job_state\": \"done\"},"),

    # ── 2. what is left alone ──────────────────────────────────────────────────────────────────
    ("a job on the card does not stop a check from here", CATALOG,
     "    if job.running:\n        return refused(CONFLICT, f\"#{issue} has a job on it, and the",
     "    if False:\n        return refused(CONFLICT, f\"#{issue} has a job on it, and the"),

    ("a card red at its deploy is finished over it", CATALOG,
     "    if reading.held_by_its_deploy(history):",
     "    if False:"),

    ("a deploy watch of the card, running or ended, does not stop the round", CATALOG,
     "    if watches:\n        return leave(\"a deploy watch of it \"",
     "    if False:\n        return leave(\"a deploy watch of it \""),

    ("an engine that could not be read is taken for a card with no watch", CATALOG,
     "    if watches is None:\n        return leave(",
     "    if False:\n        return leave("),

    ("a running watch does not stop a second one from a check", CATALOG,
     "    if any(status == \"running\" for _id, status in watches):",
     "    if False:"),

    ("an engine that could not be read does not stop a check", CATALOG,
     "    if watches is None:\n        return refused(UNAVAILABLE,",
     "    if False:\n        return refused(UNAVAILABLE,"),

    ("each delivery at the merge is a decision of its own, so two looks deliver twice", CATALOG,
     "        event_id=f\"delivered-at-the-merge-{_one_per(pr)}\")",
     "        event_id=\"\")"),

    ("a delivery the door answered with the first one's record is journalled and logged again",
     CATALOG,
     "    if not moved.replayed:\n",
     "    if True:\n"),

    # ── 3. one watch per merge ─────────────────────────────────────────────────────────────────
    ("each look names its watch anew, so two at once start two", CATALOG,
     "-recheck-{_one_per(str(pr))}\"",
     "-recheck-{uuid.uuid4().hex[:8]}\""),

    ("the engine's refusal of a second watch is a failure, not a conflict", CATALOG,
     "    except WorkflowAlreadyStartedError:\n        return refused(CONFLICT,",
     "    except KeyError:\n        return refused(CONFLICT,"),
]
