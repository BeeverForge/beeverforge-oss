"""The Tech Lead sees the factory, speaks first and acts when asked (S5(b), S5(c); #1026, #1027).

One sentence per cut naming the PROPERTY it breaks. Every row must come out red.
"""

TEST = "tests/test_the_techlead_acts_when_asked.py"
SEES = "tests/test_the_techlead_sees_the_factory_and_speaks_first.py"

FI = "beeverforge/actions/floor_intents.py"
CAT = "beeverforge/actions/catalog.py"
WATCH = "beeverforge/techlead/watch.py"
SIGHT = "beeverforge/techlead/sight.py"

MUTATIONS = [
    # -- acting: the matcher
    ("a negated or ambiguous sentence maps to a verb again (issue #966)", FI,
     "    if doubt_of(body):\n        return None\n    for name, pattern in _PATTERNS:",
     "    for name, pattern in _PATTERNS:"),
    ("a Portuguese summary (`resumo`) is read as the verb resume again", FI,
     '"resume": r"(?<![\\w-])(?:resum(?:e|es|ed|ing)|retom\\w+)\\b",',
     '"resume": r"(?<![\\w-])(?:resum\\w*|retom\\w+)\\b",'),
    ("a refusal word is no longer a doubt", FI,
     '    if _REFUSES.search(body):\n        return "negated"\n',
     "    if False:\n        return \"negated\"\n"),
    ("two different verbs are no longer ambiguous", FI,
     '    return "ambiguous" if len(verbs) >= 2 else None',
     "    return None"),
    ("a question is read as a doubt and never reaches the Tech Lead", FI,
     '    if "?" in body or len(body) > _DOUBT_CHARS:\n        return None\n',
     "    if len(body) > _DOUBT_CHARS:\n        return None\n"),
    ("a production approval is no longer recognised as one", FI,
     '    return bool(_PRODUCTION.search(body)) and "?" not in body and not _REFUSES.search(body)',
     "    return False"),
    # -- acting: the routing
    ("a merge is performed without the one confirmation", CAT,
     "    if confirm_first and intent in _CONFIRMED_ONCE:\n"
     "        return _confirm_once(project, intent, str(issue), by)\n",
     ""),
    ("a stop is performed without the one confirmation", CAT,
     '        if confirm_first and intent == "stop":\n            return _confirm_once(project, intent, ref, by)\n',
     ""),
    ("a refusal no longer names who may", CAT,
     "        if _door_refused(outcome):\n"
     "            said += f\" {_who_may(project, row, getattr(by, 'id', ''))}\"",
     "        pass"),
    ("the result is not said as what was done", CAT,
     '        said = f"I did {intent} {subject}: {outcome.message}"',
     "        said = outcome.message"),
    ("a requeue moves the card to the wrong column", CAT,
     '("card_move", {"column": "todo"})',
     '("card_move", {"column": "backlog"})'),
    ("a typed reorder is performed without its yes", CAT,
     "                                          numbers=numbers, yes=True)",
     "                                          numbers=numbers)"),
    ("the instruction runs with another credential than the asker's", CAT,
     '        outcome = await _acts.perform(row, by=by, project=project, issue=ref, **extra)',
     '        outcome = await _acts.perform(row, by=_acts.SYSTEM, project=project, issue=ref,\n'
     '                                      **extra)'),
    ("a caller that forgets the flag merges, discards or stops unconfirmed", CAT,
     "                                  confirm_first: bool = True) -> Outcome | None:",
     "                                  confirm_first: bool = False) -> Outcome | None:"),
    ("the project's gates are not handed to the start check", SIGHT,
     # RE-PINNED 2026-12-10: the call also hands the product's reach (builder-has-the-product),
     # asked for each card at the commit its run would be lent
     "            found = module.readiness(card, around, gates=gates, builder_reach=None,",
     "            found = module.readiness(card, around, gates=None, builder_reach=None,",
     SEES),
    # -- speaking first
    ("a stop holding two cards is announced as news", WATCH,
     "HELD_QUEUE_CARDS = 3\n", "HELD_QUEUE_CARDS = 1\n", SEES),
    ("the held queue says how many cards wait, not which", WATCH,
     "                             cards=_held_cards(job.behind)),", "                             cards=\"\"),",
     SEES),
    ("the round hands the stop a count, not the cards", WATCH,
     "        oldest.holds, oldest.behind = len(queued), list(queued)\n",
     "        oldest.holds = len(queued)\n", SEES),
    ("every held card is named, however many", WATCH,
     "for ref in behind[:HELD_NAMED])", "for ref in behind)", SEES),
    ("a held queue is said again in every round", WATCH,
     "HELD_QUEUE: 5.0,\n", "HELD_QUEUE: 0.0,\n", SEES),
    ("a card that will stop is said again in every round", WATCH,
     "WILL_STOP: 1e9}", "WILL_STOP: 0.0}", SEES),
    ("a card that passes the start check is announced as one that will stop", SIGHT,
     "            out[ref] = (NotReady(ref=ref, title=str(getattr(card, \"title\", \"\") or \"\"),\n"
     "                                 reason=module.start_reason(blocking, language),\n"
     "                                 kinds=tuple(p.kind for p in blocking),\n"
     "                                 about=tuple(tuple(p.refs) for p in blocking))\n"
     "                        if blocking else None)\n",
     "            out[ref] = (NotReady(ref=ref, title=str(getattr(card, \"title\", \"\") or \"\"),\n"
     "                                 reason=module.start_reason(blocking, language),\n"
     "                                 kinds=tuple(p.kind for p in blocking),\n"
     "                                 about=tuple(tuple(p.refs) for p in blocking))\n"
     "                        if True else None)\n", SEES),
    # -- seeing
    ("an unreadable queue reads as an empty one", SIGHT,
     '    if cards is None:\n        return ("# The TO-DO queue\\n\\nThe queue could not be read"',
     '    if cards is None:\n        cards = []\n    if False:\n'
     '        return ("# The TO-DO queue\\n\\nThe queue could not be read"', SEES),
    ("the product's record is not mounted in the pack", "beeverforge/techlead/pack.py",
     "        if record is not None and Path(record).is_dir():",
     "        if False:", SEES),
    ("the queue, the edges and the holds are not written in the pack", "beeverforge/techlead/pack.py",
     ",\n                           *sorted((extras or {}).items())):", "):", SEES),
    ("the guidance stops sending the Tech Lead to the record", "beeverforge/techlead/conversation.py",
     "under `record/` (requirements,", "under `elsewhere/` (requirements,", SEES),
    ("the role forbids again what the catalogue performs", "beeverforge/org_defaults/roles/techlead.md",
     "- Never say you did something you did not.", "- Never claim to have taken an action.", SEES),

    # -- review of #1050: two orders in verbs the word list has none for, who refused, the watch
    ("an order the matcher would read, in a verb `_VERB_WORDS` lacks, is not counted", FI,
     '    verbs |= {name for name, rx in _PATTERNS if name != "adjust" and rx.search(body)}\n',
     ""),
    ("a refusal names the product's admins, who did not refuse", CAT,
     "    if spec is None or spec.scope != PRODUCT:\n        return (f\"Who may: {', '.join(floor)}.\"",
     "    if False:\n        return (f\"Who may: {', '.join(floor)}.\""),
    # -- review of #1050, second round: a failed check is never "ready", two orders past the
    # doubt's length, who may on the staged path
    ("a card whose start check raised is counted as judged", SIGHT,
     "            if judged is not None and (blocking or gates is not None\n",
     "            if judged is not None and (True or gates is not None\n", SEES),
    ("a card cleared without the project's gates is counted as judged", SIGHT,
     "            if judged is not None and (blocking or gates is not None\n",
     "            if judged is not None and (blocking or True\n", SEES),
    ("a card the check could not judge is rendered as ready to start", SIGHT,
     '                   else "ready to start" if judged is None or ref in judged\n',
     '                   else "ready to start" if True\n', SEES),
    # RE-PINNED on the integration tree: the pack's queue is also handed the order's places and
    # the cards it could not read
    ("the pack's queue is rendered without what the check judged", "beeverforge/techlead/conversation.py",
     "places=queue.places, unread=unread,\n                                               judged=judged),",
     "places=queue.places, unread=unread),", SEES),
    ("two orders past the doubt's length perform one of them", FI,
     '    if len(_orders_in(body)) >= 2:\n        return "ambiguous"\n', ""),
    ("a bare verb's clause is not counted as an order", FI,
     "            found.add((name, str(m.groupdict().get(\"ref\") or \"\").strip(\" .\")))\n",
     "            pass\n"),
    ("a person who may not merge is asked for a yes the door will refuse", CAT,
     "    if spec is not None and ((spec.needs_admin and not by.admin) or not by.may_enter(spec.scope)):",
     "    if False:"),
    ("a yes the door refused on the staged path does not say who may", CAT,
     '        outcome = Outcome(ok=False, message=f"{outcome.message} {_who_may(project, action, by.id)}",',
     '        outcome = Outcome(ok=False, message=outcome.message,'),
    # RE-PINNED on the integration tree: the tracker is reached inside the queue's own read
    ("a tracker that cannot be reached fails the read of the queue", SIGHT,
     "                tracker = tracker_for(project)\n            except Exception as exc:",
     "                tracker = tracker_for(project)\n            except ZeroDivisionError as exc:",
     SEES),
    ("a queue the watch cannot judge fails the whole round", "beeverforge/runtime/temporal/activities.py",
     "    except Exception as exc:  # noqa: BLE001 — one unreadable queue must not fail the whole round\n",
     "    except ZeroDivisionError as exc:  # noqa: BLE001\n"),
    # -- review of #1050, third round: the list that refused is the list named, and an order
    # beside the production words is said
    ("a refusal the product made is given the project's admins as well", CAT,
     '    return outcome.code == DENIED and not outcome.data.get("refusal")',
     "    return outcome.code == DENIED"),
    ("a refusal that is no denial is given the project's admins", CAT,
     '    return outcome.code == DENIED and not outcome.data.get("refusal")',
     '    return not outcome.data.get("refusal")'),
    ("an order beside the production words is dropped without a word", CAT,
     '"else." + _the_order_beside(match_floor_intent(said), said),', '"else.",'),
    ("the order beside the production words is said without its cards", CAT,
     '    subject = " ".join(f"#{n}" for n in numbers) or (f"#{ref}" if ref else "")',
     '    subject = ""'),
    # -- review of #1050, fourth round: who may is decided by the scope of the row refused
    ("a product row the door refuses names the project's admins, whom the row refuses", CAT,
     "    if spec is None or spec.scope != PRODUCT:\n        return (f\"Who may: {', '.join(floor)}.\"",
     "    if True:\n        return (f\"Who may: {', '.join(floor)}.\""),
    ("somebody on both lists is passed over for every approver of the product", CAT,
     "    names = [a for a in approvers if a in floor] or [a for a in approvers if a != asker]",
     "    names = [a for a in approvers if a != asker]"),
    ("a product admin the door refused is sent to themselves", CAT,
     "    names = [a for a in approvers if a in floor] or [a for a in approvers if a != asker]",
     "    names = [a for a in approvers if a in floor] or list(approvers)"),
    ("with nobody to name for a product row, the project's admins are named", CAT,
     '            else "Who may: nobody yet. It takes an admin of this project who is also one of the "\n'
     '                 "product\'s approvers.")',
     "            else f\"Who may: {', '.join(floor)}.\")"),
    ("the chat does not say which row was refused, so the floor's list is named for every row", CAT,
     "            said += f\" {_who_may(project, row, getattr(by, 'id', ''))}\"",
     '            said += f" {_who_may(project)}"'),
    ("the yes to a staged row names by no row", CAT,
     '        outcome = Outcome(ok=False, message=f"{outcome.message} {_who_may(project, action, by.id)}",',
     '        outcome = Outcome(ok=False, message=f"{outcome.message} {_who_may(project)}",'),
    ("a verb beside a production release is passed over without a word", CAT,
     "        if not verbs_named(said):\n            return \"\"",
     "        if True:\n            return \"\""),
    ("the production refusal adds that nothing else was done to a sentence with no other verb", CAT,
     "        if not verbs_named(said):\n            return \"\"",
     "        if False:\n            return \"\""),
]
