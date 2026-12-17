"""Lot 3 slice S2 (#1015, #1025), proven by breaking it — a card's dependencies hold it, and
its split can be corrected.

SIX CLAIMS:

  1. **A breakdown writes `depends_on`** from `builds_on`, in the fence, for the bases it filed.
  2. **The pickup reads what a legacy card's criteria name** (card #53), never the card itself, and
     a declared `depends_on` wins over the criteria.
  3. **A held card says which card it waits for, once** — and a wait that no delivery will end (a
     card closed without delivery, or not found) holds it and says that, until a person says what
     it waits for (RE-PINNED 2026-12-14: it used to be reported and not hold).
  4. **`correct_split` loses no criterion of the requirement**: it refuses what no other card
     carries, and what it cannot tell apart from that, and leaves the old text in a comment.
  5. **A wait is only for a card that exists, is not the card itself and makes no circle.**
  6. **The two paths are said**: a refusal of a requirement's card names the requirement and the
     split; the catalogue row is the one door.

The guard under test is `tests/test_a_cards_dependencies_hold_it_and_its_split_can_be_corrected.py`.
"""

TEST = "tests/test_a_cards_dependencies_hold_it_and_its_split_can_be_corrected.py"

AUTHORING = "beeverforge/product/authoring.py"
MODULE = "beeverforge/product/module.py"
WAITS = "beeverforge/runtime/waits.py"
PREDECESSORS = "beeverforge/runtime/predecessors.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
VOICE = "beeverforge/product/voice.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # ── 1. depends_on is written ───────────────────────────────────────────────────────────────
    ("the fence never carries depends_on, so the queue cannot see what a card builds on", AUTHORING,
     '        [f"depends_on: {json.dumps(waits, ensure_ascii=False)}"] if waits or waits_by else [])',
     '        [])'),

    ("the breakdown hands no base to the card it files, so builds_on stays prose", MODULE,
     "                                depends_on=filing.depends_on, waits_by=filing.waits_by,\n",
     "                                depends_on=(), waits_by=filing.waits_by,\n"),

    ("a base that was not filed is declared too, as a ref nobody can find", MODULE,
     "                bases = tuple(filed[b - 1].ref for b in getattr(draft, \"builds_on\", None) or []\n"
     "                              if b - 1 in filed and filed[b - 1].ok and filed[b - 1].ref)",
     "                bases = tuple(f\"#{b}\" for b in getattr(draft, \"builds_on\", None) or [])"),

    # ── 2. what a card's text names ─────────────────────────────────────────────────────────────
    # RETIRED 2026-12-13 (#1187): "a card that declares nothing is never read for the cards its
    # criteria name", "a card that declares its waits is read for its criteria too" and "a card is
    # held by itself when its criterion names its own number" cut the reading of a card's criteria
    # for its waits, which is gone: `waits_of` reads the decision only, held by the rows of
    # `waits_are_decisions.py`.
    ("a card is asked about itself when its text names its own number", WAITS,
     "                if key in (own, parent) or key in seen:",
     "                if key in seen:",
     f"{TEST}::test_what_a_card_names_is_read_by_one_pure_function_and_only_to_ask_the_judge"),

    ("a card named in a URL fragment or a word is a wait", WAITS,
     "_CARD_REF = re.compile(r\"(?<![\\w/&#.-])((?:[\\w.-]+/[\\w.-]+)?#\\d+)\\b(?!\\.\\d)\")",
     "_CARD_REF = re.compile(r\"((?:[\\w.-]+/[\\w.-]+)?#\\d+)\\b(?!\\.\\d)\")"),

    # ── 3. the board says it ───────────────────────────────────────────────────────────────────
    # re-pinned 2026-12-14: a card of a circle is told the circle first
    # re-pinned 2026-12-17: …and a part whose earlier part's pull request was closed unmerged is
    # told that before it is told it waits (#1160)
    ("a card that waits never says which card it waits for", ACTIVITIES,
     "            elif tracker is not None:\n"
     "                # A PART BEFORE THIS ONE STILL OPEN BUT WITH ITS PULL REQUEST CLOSED",
     "            elif False:\n"
     "                # A PART BEFORE THIS ONE STILL OPEN BUT WITH ITS PULL REQUEST CLOSED"),

    ("a wait is said again at every tick", ACTIVITIES,
     "    if key in _WAITS_SAID:\n        return",
     "    if False:\n        return"),

    ("a restarted worker says the wait again because it never reads the thread", ACTIVITIES,
     "        if not any(sentence == (getattr(c, \"body\", \"\") or \"\").strip() for c in thread or []):",
     "        if True:"),

    ("a comment that cannot be posted stops the scan", ACTIVITIES,
     "    except Exception as exc:  # noqa: BLE001 — the wait holds the card whether or not it was said",
     "    except ZeroDivisionError as exc:  # noqa: BLE001 — the wait holds the card whether or not it was said"),

    ("a wait on a card closed without delivery is never reported", ACTIVITIES,
     "        if tracker is not None:\n"
     "            await asyncio.to_thread(_say_on_the_card, project, tracker, ref,\n"
     "                                    said_blocked(",
     "        if False:\n"
     "            await asyncio.to_thread(_say_on_the_card, project, tracker, ref,\n"
     "                                    said_blocked("),

    ("a card closed as completed is reported as a dead wait", PREDECESSORS,
     "    if closed and withdrawn(card):\n", "    if closed:\n"),

    ("a card the tracker does not know is never reported", PREDECESSORS,
     "            if not_found(exc):\n", "            if False:\n"),

    ("a card the tracker could not be asked about is reported as not found", ACTIVITIES,
     "    if isinstance(exc, (LookupError, FileNotFoundError)):\n        return True\n    said = str(exc).lower()",
     "    return True\n    said = str(exc).lower()"),

    # ── 4. no criterion of the requirement is lost ─────────────────────────────────────────────
    ("a criterion no other card carries can be dropped", MODULE,
     "    lost = [asked[k] for k in asked if k in before and k not in after]",
     "    lost = []"),

    ("what the card itself carried after the change is counted as carried before it", MODULE,
     "    after = others | {norm_criterion(c) for c in new_criteria}",
     "    after = others | {norm_criterion(c) for c in old_criteria}"),

    ("a criterion that may be the requirement's in other words is dropped", MODULE,
     "    if stranger and any(k not in after for k in asked):",
     "    if False:"),

    ("the criteria are compared as written, so a case or a checkbox makes two criteria", AUTHORING,
     "    return \" \".join(said.split()).rstrip(\".\").casefold()",
     "    return said"),

    ("the old text is not written in the comment", VOICE,
     "    if criteria is not None:\n        note += (words[\"was_criteria\"]",
     "    if False:\n        note += (words[\"was_criteria\"]"),

    ("a card that is not a requirement's is split-corrected", MODULE,
     "        if kind != \"requirement\" and not only_the_waits:\n            if kind:",
     "        if False:\n            if kind:"),

    ("a card of a requirement replaced or dropped is split-corrected", MODULE,
     "        if not only_the_waits and (requirement is None or not requirement.is_live):",
     "        if not only_the_waits and requirement is None:"),

    ("a card the factory has is split-corrected", MODULE,
     "            if has_started(stage):\n                # the card's REAL state decides, never the column's name (T1)\n",
     "            if False:\n                # the card's REAL state decides, never the column's name (T1)\n"),

    # RE-PINNED 2026-12-13: what the card itself meets is read in `_what_a_split_meets`
    ("anybody may correct a split", MODULE,
     "        if not may_act(self.project, actor, via=self._via):\n"
     "            return WriteResult(ok=False, detail=unauthorized_message(self.project),\n"
     "                               refusal=NOT_YOURS)\n"
     "        ctx = self.context()\n        if not ctx.available:\n"
     "            return self._cannot_see_the_product()\n\n"
     "        only_the_waits = ",
     "        ctx = self.context()\n        if not ctx.available:\n"
     "            return self._cannot_see_the_product()\n\n"
     "        only_the_waits = "),

    ("a verification is written for a criterion the card does not have", MODULE,
     "            if stray is not None:",
     "            if False:"),

    ("a correction that changes nothing writes and comments anyway", MODULE,
     "        if not (criteria_changed or waits_changed or verified_changed):\n            return WriteResult(ok=True, existed=True, ref=f\"#{number}\")",
     "        if False:\n            return WriteResult(ok=True, existed=True, ref=f\"#{number}\")"),

    # ── 5. a wait is for a card that exists, not itself, in no circle ──────────────────────────
    # re-pinned 2026-12-14: cards are compared by `circles.key`
    # RE-PINNED 2026-12-15: the reason is a `WaitRefused`, said in the person's language
    ("a card may wait for itself", MODULE,
     '        if circles.key(ref, default_repo) == me:\n'
     '            return WaitRefused("itself", ref)\n',
     '        if False:\n'
     '            return WaitRefused("itself", ref)\n'),

    # re-pinned 2026-12-14: cards are compared by `circles.key`
    ("a card may wait for a card the board does not hold", MODULE,
     '        if circles.key(ref, default_repo) not in known:\n',
     '        if False:\n'),

    # re-pinned 2026-12-14: the circle is `circles.through`'s
    ("two cards may wait for each other", MODULE,
     '        found = circles.through({**graph, me: [circles.key(ref, default_repo)]}, me)\n'
     '        if found:\n',
     '        found = circles.through({**graph, me: [circles.key(ref, default_repo)]}, me)\n'
     '        if False:\n'),

    # re-pinned 2026-12-14: waits still in words are written beside it
    ("the dependency is written without the fence's other keys", AUTHORING,
     '    front["depends_on"] = waits\n'
     '    if unread:\n',
     '    front = {"depends_on": waits}\n'
     '    if unread:\n'),

    # ── 6. the two paths are said, and the row is the one door ─────────────────────────────────
    ("the refusal of a requirement's card does not say it can be realigned", VOICE,
     "change starts in the requirement, and then I realign the card to it. If only how \"",
     "change starts in the requirement. If only how \""),

    ("the refusal of a requirement's card does not offer the split", VOICE,
     "what it waits for — the requirement stays as it is and I correct the split of the \"\n               \"card.\")},",
     "what it waits for — the requirement stays as it is.\")},"),

    ("the row corrects without consent", CATALOG,
     "    if not _said_yes(yes):\n        return refused(INVALID, f\"nothing was changed: #{ref} stays as it is without `yes`.\")\n    bar = [",
     "    bar = ["),

    ("the row drops the criteria it was given", CATALOG,
     "        ref, actor=by.id, criteria=bar or None,",
     "        ref, actor=by.id, criteria=None,"),

    ("the word none, given on purpose, is read as left out", CATALOG,
     "        depends_on=waits if (waits or clears) else None,",
     "        depends_on=waits or None,"),

    # ── a prerequisite open in Backlog holds, and another repository's card is not this one's ────
    # re-pinned 2026-12-14: one line since a circle holds its cards
    ("a card open in no column the scan reads and not running holds nothing again", ACTIVITIES,
     "                if d in in_column or d in running or (d in found and not found[d].delivered)]\n",
     "                if d in in_column or d in running or (d in found and found[d].kind not in (\n"
     "                    predecessors.OPEN, predecessors.DELIVERED))]\n"),

    # a prerequisite that cannot be read holds the scan, and is said nowhere (review of #1082)
    # re-pinned 2026-12-14: one line since a circle holds its cards
    ("a prerequisite that could not be read holds nothing again (a rate limit starts the card)",
     ACTIVITIES,
     "                if d in in_column or d in running or (d in found and not found[d].delivered)]\n",
     "                if d in in_column or d in running or (d in found and found[d].kind not in (\n"
     "                    predecessors.UNREAD, predecessors.DELIVERED))]\n"),

    ("a prerequisite that could not be read is said on the card as open", ACTIVITIES,
     "        is_open = [d for d in held_by if d not in found\n"
     "                   or (found[d].kind == predecessors.OPEN and not found[d].part)]\n",
     "        is_open = list(held_by)\n"),

    # RETIRED 2026-12-13 (#1187): "a card whose criteria name a card is told it waits for nothing"
    # cut the refusal `named_in_criteria`, which is gone: such a card CAN be told it waits for
    # nothing (`test_a_card_whose_criterion_names_another_is_corrected_to_wait_for_nothing`).

    ("a card that is open is never recorded as open", PREDECESSORS,
     "        return Verdict(DELIVERED)\n    return Verdict(OPEN)\n",
     "        return Verdict(DELIVERED)\n    return Verdict(DELIVERED)\n"),

    ("the cards outside the column are not asked before they are held", ACTIVITIES,
     "            for dep, named in spelled.items():\n                if dep in in_column",
     "            for dep, named in []:\n                if dep in in_column"),

    # re-pinned 2026-12-14: cards are compared by `circles.key`
    ("another repository's card is read as this board's card of the same number", "beeverforge/runtime/circles.py",
     '    return (bare if own else f"{repo}#{bare}").upper()\n'
     '\n'
     '\n'
     'def of_the_board(',
     '    return bare.upper()\n'
     '\n'
     '\n'
     'def of_the_board('),

    # an empty depends_on is "unchanged"; clearing says none (review of the flow-v2 PR)
    ("an empty depends_on clears every dependency again", CATALOG,
     "    return [w.lower() for w in _listed(value)] == [_NO_WAITS]",
     "    return value is not None and not [w for w in _listed(value) if w.lower() != _NO_WAITS]"),

    ("none beside a card is guessed instead of refused", CATALOG,
     "    elif _NO_WAITS in {w.lower() for w in waits}:", "    elif False:"),

    ("the prose says an empty depends_on waits for nothing again", "beeverforge/actions/base.py",
     '"what it waited for; `none` makes it wait for nothing, empty or left out is "\n'
     '                   "unchanged"),',
     '"what it waited for; empty waits for nothing, left out is unchanged"),'),
]
