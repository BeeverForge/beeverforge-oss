"""Lot 3 slice S2 (PBIs 76542, 76576), proven by breaking it — a card's dependencies hold it, and
its split can be corrected.

SIX CLAIMS:

  1. **A breakdown writes `depends_on`** from `builds_on`, in the fence, for the bases it filed.
  2. **The pickup reads what a legacy card's criteria name** (TAR #53), never the card itself, and
     a declared `depends_on` wins over the criteria.
  3. **A held card says which card it waits for, once** — and a wait that can never end (a card
     closed without delivery, or not found) is reported and does not hold.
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
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
VOICE = "beeverforge/product/voice.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # ── 1. depends_on is written ───────────────────────────────────────────────────────────────
    ("the fence never carries depends_on, so the queue cannot see what a card builds on", AUTHORING,
     '        [f"depends_on: {json.dumps(waits, ensure_ascii=False)}"] if waits else [])',
     '        [])'),

    ("the breakdown hands no base to the card it files, so builds_on stays prose", MODULE,
     "                                depends_on=filing.depends_on,\n",
     "                                depends_on=(),\n"),

    ("a base that was not filed is declared too, as a ref nobody can find", MODULE,
     "                bases = tuple(filed[b - 1].ref for b in getattr(draft, \"builds_on\", None) or []\n"
     "                              if b - 1 in filed and filed[b - 1].ok and filed[b - 1].ref)",
     "                bases = tuple(f\"#{b}\" for b in getattr(draft, \"builds_on\", None) or [])"),

    # ── 2. the criteria are read ───────────────────────────────────────────────────────────────
    ("a card that declares nothing is never read for the cards its criteria name", WAITS,
     "    if declared:\n        return declared",
     "    if True:\n        return declared"),

    ("a card that declares its waits is read for its criteria too", WAITS,
     "    if declared:\n        return declared",
     "    if False:\n        return declared"),

    ("a card is held by itself when its criterion names its own number", WAITS,
     "            if ref.lstrip(\"#\").lower() == mine or ref in found:",
     "            if ref in found:"),

    ("a card named in a URL fragment or a word is a wait", WAITS,
     "_CARD_REF = re.compile(r\"(?<![\\w/&#.-])((?:[\\w.-]+/[\\w.-]+)?#\\d+)\\b(?!\\.\\d)\")",
     "_CARD_REF = re.compile(r\"((?:[\\w.-]+/[\\w.-]+)?#\\d+)\\b(?!\\.\\d)\")"),

    # ── 3. the board says it ───────────────────────────────────────────────────────────────────
    ("a card that waits never says which card it waits for", ACTIVITIES,
     "        if tracker is not None:\n            spelled = written(ref)",
     "        if False:\n            spelled = written(ref)"),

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
     "                if verdict is None:\n                    continue",
     "                if True:\n                    continue"),

    ("a card closed as completed is reported as a dead wait", ACTIVITIES,
     "dead[dep] = True if closed and withdrawn(card) else None",
     "dead[dep] = True if closed else None"),

    ("a card the tracker does not know is never reported", ACTIVITIES,
     "                    if _not_found(exc):",
     "                    if False:"),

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
     "        if kind != \"requirement\":\n            if kind:",
     "        if False:\n            if kind:"),

    ("a card of a requirement replaced or dropped is split-corrected", MODULE,
     "        if requirement is None or not requirement.is_live:",
     "        if requirement is None:"),

    ("a card the factory has is split-corrected", MODULE,
     "            if not stage or has_started(stage):\n                return WriteResult(ok=False, ref=f\"#{number}\", refusal=NOT_WAITING,",
     "            if not stage:\n                return WriteResult(ok=False, ref=f\"#{number}\", refusal=NOT_WAITING,"),

    ("anybody may correct a split", MODULE,
     "        if not may_act(self.project, actor, via=self._via):\n            return WriteResult(ok=False, detail=unauthorized_message(self.project),\n                               refusal=NOT_YOURS)\n        ctx = self.context()\n        if not ctx.available:\n            return self._cannot_see_the_product()\n\n        tickets, error = self._read_board()\n        if error:\n            return _could_not(card_said(\"board_unreadable\", language=lang),\n                              act=f\"correct the split of #{number}\"",
     "        ctx = self.context()\n        if not ctx.available:\n            return self._cannot_see_the_product()\n\n        tickets, error = self._read_board()\n        if error:\n            return _could_not(card_said(\"board_unreadable\", language=lang),\n                              act=f\"correct the split of #{number}\""),

    ("a verification is written for a criterion the card does not have", MODULE,
     "            if stray is not None:",
     "            if False:"),

    ("a correction that changes nothing writes and comments anyway", MODULE,
     "        if not (criteria_changed or waits_changed or verified_changed):\n            return WriteResult(ok=True, existed=True, ref=f\"#{number}\")",
     "        if False:\n            return WriteResult(ok=True, existed=True, ref=f\"#{number}\")"),

    # ── 5. a wait is for a card that exists, not itself, in no circle ──────────────────────────
    ("a card may wait for itself", MODULE,
     "        if canon(ref) == number:\n            return f\"itself ({ref})\"",
     "        if False:\n            return f\"itself ({ref})\""),

    ("a card may wait for a card the board does not hold", MODULE,
     "        if canon(ref) not in held:",
     "        if False:"),

    ("two cards may wait for each other", MODULE,
     "            if at == number:\n                return f\"{ref}, which already waits for it\"",
     "            if False:\n                return f\"{ref}, which already waits for it\""),

    ("the dependency is written without the fence's other keys", AUTHORING,
     "        front[\"depends_on\"] = waits\n    else:",
     "        front = {\"depends_on\": waits}\n    else:"),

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

    ("an empty depends_on given on purpose is read as left out", CATALOG,
     "        depends_on=waits if (waits or _clears_the_waits(depends_on)) else None,",
     "        depends_on=waits or None,"),
]
