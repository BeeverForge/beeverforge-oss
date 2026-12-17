"""What holds a product is one list, read from every fact that says it, proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/what_holds_a_product_is_one_list.py
"""

TEST = "tests/test_every_source_of_a_blocker_is_read.py"
LIST = "tests/test_every_blocker_of_a_product_is_one_list.py"
BLOCKERS = "beeverforge/product/blockers.py"
NOTICE = "beeverforge/ops/notice.py"
OUTSIDE_TEST = "tests/test_what_somebody_outside_must_do_is_written_until_it_is_done.py"
OUTSIDE = "beeverforge/product/outside.py"
CATALOG = "beeverforge/actions/catalog.py"
TOLD_TEST = "tests/test_the_product_owner_knows_what_holds_the_product.py"
TOLD = "beeverforge/product/blockers_told.py"
ROLE = "beeverforge/product/role.py"

OPENS = ("    if read.counts[blockers.YOU] and not _about_a_card(module) "
         "and _first_of_the_day(module):\n")

MUTATIONS = [
    # ── the list ───────────────────────────────────────────────────────────────────────────────
    ("a source that could not be read is nothing", BLOCKERS,
     "        except CouldNotRead as exc:\n            f.could_not(exc.what, exc)\n"
     "        except Exception as exc:  # noqa: BLE001 — one source never hides another\n",
     "        except CouldNotRead:\n            pass\n"
     "        except Exception as exc:  # noqa: BLE001 — one source never hides another\n", LIST),
    ("one cause is listed twice", BLOCKERS,
     "        kept = out.get(item.key)\n", "        item = replace(item, key=f'{len(out)}')\n"
     "        kept = out.get(item.key)\n", LIST),
    ("what holds the lane is not first", BLOCKERS,
     "    return (not item.lane, -len(item.holds),", "    return (item.lane, len(item.holds),", LIST),
    ("an act the reader may not take is offered as theirs", BLOCKERS,
     "                \"may\": bool(may),\n", "                \"may\": True,\n", LIST),
    ("only what a job waits on a person for is listed", BLOCKERS,
     "        if waits_on_a_person(row) or _acting(row):\n", "        if waits_on_a_person(row):\n"),
    ("a job somebody answered is still asked of the reader", BLOCKERS,
     "    if need != \"wedged\" and card in f.answered:\n", "    if False:\n"),
    ("a card closed without delivery holds nobody", BLOCKERS,
     "        for waited in place.undelivered:\n", "        for waited in ():\n"),
    ("a card the tracker does not know holds nobody", BLOCKERS,
     "            if asked[key] in predecessors.A_PERSON_ENDS:\n", "            if False:\n"),
    ("a predecessor that could not be read is not said", BLOCKERS,
     "                if verdict.kind == predecessors.UNREAD:\n", "                if False:\n"),
    ("a notice about a card that is over is listed", BLOCKERS,
     "        if card and f.over(card):\n", "        if False:\n"),
    ("an older notice does not say what it is about", NOTICE,
     "record.get(\"seen\") or _seen_in(ask.text)", "record.get(\"seen\")"),
    ("a part that became a card is still missing", BLOCKERS,
     "if not (title and f.a_card(title))]\n", "]\n"),
    ("a card waits behind itself", BLOCKERS,
     "        cards = list(dict.fromkeys(\n            str(c) for c in (about.get(\"card\"), "
     "*(about.get(\"cards\") or [])) if c))\n",
     "        cards = [str(c) for c in (about.get(\"card\"), *(about.get(\"cards\") or [])) if c]\n",
     LIST),
    ("the missing part is counted and not named", BLOCKERS,
     "    if n == 1:\n        return (words[\"what_named\"]", "    if n == 0:\n        return (words[\"what_named\"]"),
    ("an older part has no title", BLOCKERS,
     "p.get(\"front\") or _title_in(said))", "p.get(\"front\"))"),
    ("a deploy that did not end well is not listed", BLOCKERS,
     "        if not reading.held_by_its_deploy(history):\n            continue\n",
     "        continue\n"),
    ("what git said of a repository is shown to the operators only", BLOCKERS,
     "    detail = failure_evidence.scrubbed(_one_line(why))[:300] if why else \"\"\n",
     "    detail = failure_evidence.scrubbed(_one_line(why))[:300] if why and f.operator else \"\"\n"),
    ("a source is taken out of the list", BLOCKERS, "    \"notices\": _notices,\n", ""),
    ("a kind of message is neither read nor declared", BLOCKERS,
     "    \"told\": \"it asks nothing\",\n", ""),
    ("a kind of the ledger is neither read nor declared", BLOCKERS,
     "    \"context\": \"what a survey of the code could not tell: nothing waits for it\",\n", ""),
    # ── what somebody outside has to do ─────────────────────────────────────────────────────────
    ("the same action is written twice", OUTSIDE,
     "    if there is not None:\n        return _of(there), False\n", "", OUTSIDE_TEST),
    ("a row the ledger did not take is said as recorded", OUTSIDE,
     "    if store.write(name, [row]) < 1:\n", "    if store.write(name, [row]) < 0:\n",
     OUTSIDE_TEST),
    ("anybody says that it is done", CATALOG,
     "    if not module.may_resume_parked(by.id, vouched=_vouched(by)):\n"
     "        return refused(DENIED, outside.said(\"denied\", project=proj),\n",
     "    if False:\n        return refused(DENIED, outside.said(\"denied\", project=proj),\n",
     OUTSIDE_TEST),
    # re-pinned 2026-12-15: the act reads what holds the card, then sends it on by that
    ("the card it held is not looked at again", CATALOG,
     "    if state is not None:\n        back = await _sent_on(", "    if False:\n        "
     "back = await _sent_on(", OUTSIDE_TEST),
    ("a card that is not stopped is sent back", CATALOG,
     "    return state if state.kind == card_state.PARKED or state.stranded else None\n",
     "    return state\n", OUTSIDE_TEST),
    ("who said that it was done is not kept", OUTSIDE,
     "    loop = replace(loop, context={**loop.context, \"done_by\": _cut(by), "
     "\"done_at\": _now()})\n", "", OUTSIDE_TEST),
    ("asked again it keeps its old date", OUTSIDE,
     "    row = replace(loop, state=CHASED, chased_ts=_now(), context={\n",
     "    row = replace(loop, state=CHASED, context={\n", OUTSIDE_TEST),
    ("the card it stopped is an item of its own", BLOCKERS,
     "sorted(_with_what_is_outside(_joined(found)), key=_rank)", "sorted(_joined(found), key=_rank)",
     OUTSIDE_TEST),
    # ── what the product owner is told ──────────────────────────────────────────────────────────
    ("a list that was not read whole says that nothing is blocked", TOLD,
     "    if read.nothing:\n", "    if not read.items:\n", TOLD_TEST),
    ("every answer opens with what waits", TOLD,
     OPENS,
     "    if read.counts[blockers.YOU]:\n", TOLD_TEST),
    ("the day's first answer opens with nothing", TOLD,
     OPENS, "    if False:\n",
     TOLD_TEST),
    ("the day is counted in UTC", TOLD,
     "    zone, _name = clock.zone_of(module.project)\n",
     "    zone = __import__('datetime').UTC\n", TOLD_TEST),
    ("a person is named to somebody else", TOLD,
     "    return finish(text, Names(", "    return text\n    return finish(text, Names(", TOLD_TEST),
    ("the items left out are not counted", TOLD,
     "    if len(read.items) > TOLD:\n", "    if False:\n", TOLD_TEST),
    ("the turn does not carry the list", "beeverforge/product/module.py",
     "        role.blocked = blockers_told.for_the_role(self)\n", "", TOLD_TEST),
    ("the lean prompt drops the list", ROLE,
     "\"parked\": self._parked_briefed(), \"blocked\": self.blocked,\n",
     "\"parked\": self._parked_briefed(),\n", TOLD_TEST),
    ("the reply's outside action is not written", "beeverforge/product/engine.py",
     "    lines = outside.written(ex.project, getattr(answer, \"outside\", None) or [],\n",
     "    lines = outside.written(ex.project, [],\n", TOLD_TEST),
    ("the Tech Lead claims one it could not read", "beeverforge/techlead/conversation.py",
     "        lines.append(acts_not_done([\"outside\"], language=language))\n",
     "        pass\n", TOLD_TEST),
]
