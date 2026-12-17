"""The answer for the Tech Lead is composed from the dialogue, and every block has its session
(flow v2 lot 5, follow-up).

The claims, each held by a test this plan cuts under:

  - the PO stages an answer only when its one model call judges the point settled, and the call is
    handed the whole dialogue and the latest message;
  - the `will-stop` finding opens a `soon` session only for a block a person can settle, once per
    card and situation, and settles it when the block clears; the watch round does it;
  - a requirement proposed with open questions opens a `gate` session, and a proposal without
    questions opens none; the answer to it is a decision on the requirement.
"""

TEST = "tests/test_a_needs_action_dialogue_ends_in_one_answer_and_every_block_has_a_session.py"
SESSIONS = "beeverforge/product/action_sessions.py"
ENGINE = "beeverforge/product/engine.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
MODULE = "beeverforge/product/module.py"
SIGHT = "beeverforge/techlead/sight.py"

MUTATIONS = [
    ("a point the PO judged not settled is staged anyway", ENGINE,
     "        if composed is None:\n            return None\n",
     "        if composed is None:\n            composed = {\"record\": text, \"shown\": text}\n"),

    ("any reply of the model is a settled point", SESSIONS,
     "    if not got or got.get(\"settled\") is not True:\n",
     "    if not got:\n"),

    ("the model is not handed the dialogue", SESSIONS,
     "    prompt = _PROMPT.format(question=question, dialogue=dialogue.strip() or \"(nothing yet)\",\n",
     "    prompt = _PROMPT.format(question=question, dialogue=\"(nothing yet)\",\n"),

    ("a block the card's writer can fix opens a session", SESSIONS,
     "            if card is None or not _person_blocked(found):\n",
     "            if card is None:\n"),

    ("a situation already raised is raised again", SESSIONS,
     "            if item is not None and ((item.about.get(\"marker\") == mark\n",
     "            if item is not None and ((item.about.get(\"marker\") != mark\n"),

    ("a block that cleared leaves its session open", SESSIONS,
     "                    and not item.about.get(\"settled_at\") and item.about.get(\"card\") not in live\n",
     "                    and not item.about.get(\"settled_at\") and item.about.get(\"card\") in live\n"),

    ("a round that could not judge a card settles its session", SESSIONS,
     "                    and (item.about.get(\"card\") in judged\n",
     "                    and (True or item.about.get(\"card\") in judged\n"),

    ("a queue read in part settles the cards it did not list", SESSIONS,
     "                         or (complete and item.about.get(\"card\") not in by_ref))):\n",
     "                         or item.about.get(\"card\") not in by_ref)):\n"),

    ("a block that cleared and returned stays settled", SESSIONS,
     "                                      and not _settled_by_a_move(item))\n",
     "                                      )\n"),

    ("a block a person answered is asked again", SESSIONS,
     "    return bool(item.about.get(\"settled_at\")) and where in {*MOVED_ON.values(), \"cleared\"}\n",
     "    return bool(item.about.get(\"settled_at\"))\n"),

    ("a card with nobody to ask opens a soon session", SESSIONS,
     "            if not requester:\n",
     "            if False:\n"),

    ("a session about nothing is opened", SESSIONS,
     "    if not card and not requirement.isdigit():\n",
     "    if False:\n"),

    ("the check's raised card counts as judged", SIGHT,
     "            if judged is not None and (blocking or gates is not None\n",
     "            if judged is not None and (True or blocking or gates is not None\n"),

    ("the watch round never opens the sessions", ACTIVITIES,
     "    action_sessions.sync_expected(project, found, cards, judged=judged, complete=not why,\n"
     "                                  language=str(getattr(project, \"language\", \"\") or \"\"))\n",
     "    pass\n"),

    ("a proposal without questions opens a session too", SESSIONS,
     "    if not questions or not getattr(result, \"ok\", False) or getattr(result, \"existed\", False):\n",
     "    if False:\n"),

    ("a proposal never opens its session", MODULE,
     "        action_sessions.after_a_proposal(self.project, result, answer.draft,\n"
     "                                         asked_by=asked_by or actor, language=lang)\n",
     "        pass\n"),
]
