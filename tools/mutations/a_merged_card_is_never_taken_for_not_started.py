"""A merged card is never taken for "not started" — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_merged_card_is_never_taken_for_not_started.py`:
  1. Before "not started", every fact: the tracker's state, the platform's own notes on the card
     (every version of them), the pull request of the card's branch; what they do not settle is
     unknown.
  2. `settle_stranded` writes nothing unless asked to apply.
  3. `recheck_held` reads a card from the same facts, named cards included, and the door delivers
     from the Backlog only with the proof.
"""

TEST = "tests/test_a_merged_card_is_never_taken_for_not_started.py"

STATE = "beeverforge/runtime/card_state.py"
AFTER_MERGE = "beeverforge/after_merge.py"
CATALOG = "beeverforge/actions/catalog.py"
CARD = "beeverforge/lifecycle/card.py"

MUTATIONS = [
    # ── 3b. a card named is always looked at, whatever its record holds ──────
    ("a named card whose record holds its merge is left out of the answer", CATALOG,
     "    looked = [c for c in dict.fromkeys([*named, *waiting]) if c not in held]\n",
     "    looked = [c for c in dict.fromkeys([*waiting]) if c not in held]\n"),

    # ── 1. every fact before "not started" ────────────────────────────────────────────────────
    ("a silent record is taken for not started again", STATE,
     "        found = _beyond_the_record(project, card, tracker=tracker, thread=thread)\n",
     "        found = None\n"),

    ("the platform's own note is not read", STATE,
     "                        and after_merge.says_merged(body):\n",
     "                        and False:\n"),

    ("an older version's note is not recognised", AFTER_MERGE,
     "    r\"^\\s*(?:The change is merged\\b|Merged\\b|The \\S+ deploy (?:failed|was not seen to "
     "finish)\\b)\")\n",
     "    r\"^\\s*(?:The change is merged\\b|Merged\\b)\")\n"),

    ("a merged pull request is not read", STATE,
     "    elif pull[0] == \"merged\":\n",
     "    elif False:\n"),

    ("what could not be read is taken for not started", STATE,
     "    if unread:\n        return UNKNOWN, \"could not read \" + \", \".join("
     "dict.fromkeys(unread))\n",
     ""),

    ("a closed card is taken for not started", STATE,
     "                return CLOSED, \"the tracker has it closed\"\n",
     "                pass\n"),

    # ── 2. a dry run unless asked ─────────────────────────────────────────────────────────────
    ("settle_stranded writes on a dry run", CATALOG,
     "        elif state.stranded and not applying:\n",
     "        elif False:\n"),

    # ── 3. recheck_held reads the same facts, and the door wants the proof ─────────────────────
    ("recheck_held reads only the record", CATALOG,
     "        if state.kind == card_state.MERGED:\n            by_the_facts.append(card)\n",
     "        if False:\n            by_the_facts.append(card)\n"),

    ("a card named is not read", CATALOG,
     "    named = [canonical_ref(c) for c in re.split(r\"[\\s,]+\", str(cards or \"\")) "
     "if c.strip()]\n",
     "    named = []\n"),

    ("a delivery with its proof is refused off the park", CARD,
     "                and seen.state in _WHERE_A_PROOF_DELIVERS and _proven(facts)):\n",
     "                and False):\n"),

    ("a delivery without the proof leaves the Backlog", CARD,
     "    return (isinstance(deploy, Mapping) and str(deploy.get(\"status\") or \"\") == "
     "\"success\"\n",
     "    return True or (isinstance(deploy, Mapping) and str(deploy.get(\"status\") or \"\") "
     "== \"success\"\n"),
]
