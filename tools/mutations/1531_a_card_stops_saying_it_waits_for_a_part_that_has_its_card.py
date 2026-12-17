"""A card stops saying it builds on a part "not filed yet" once that part has a card, proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/1531_a_card_stops_saying_it_waits_for_a_part_that_has_its_card.py

The claims, each a row:

  1. a closed card is brought up to date as an open one is — the settle skipped it, and that was
     the cause;
  2. the sentence names the card the part has, never a guess between two, and the one a breakdown's
     outcome says covers it;
  3. it is taken out when the requirement is out of force;
  4. the change is bounded per round, written once, and recorded as the platform's with why, and the
     card stays where it was;
  5. the hourly round and the breakdown that files the part both do it.
"""

TEST = "tests/test_a_card_stops_saying_it_waits_for_a_part_that_has_its_card.py"
WAITS = "beeverforge/product/unfiled_waits.py"
CONTRACT = "beeverforge/contracts/waiting.py"
MODULE = "beeverforge/product/module.py"
TABLE = "beeverforge/lifecycle/table.py"
ENDINGS = "beeverforge/runtime/endings.py"

MUTATIONS = [
    # 1. a closed card
    ("a closed card is left as it was", WAITS,
     "        if queued and not closed and _to_be_settled(t):\n",
     "        if queued or closed:\n"),
    ("a card under a job is left to the settle that cannot write it", WAITS,
     '("backlog", "todo", "")', '("backlog", "todo", "in_progress", "")'),

    # 2. which card
    ("two cards that carry the part are guessed between", WAITS,
     "            refs = refs if len(refs) == 1 else []\n",
     "            refs = refs[:1]\n"),
    ("the card a breakdown says covers the part is not the one named", WAITS,
     "                for r in [(covered or {}).get((n, key))] if r and r not in given_up]\n",
     "                for r in [None] if r]\n"),

    # 3. out of force
    ("the sentence stays when the requirement is out of force", WAITS,
     "                if n is not None and not known(n)"
     " and not _cannot_say(known, n)]\n",
     "                if n is not None and not known(n)"
     " and not _cannot_say(known, n) and False]\n"),
    ("the sentence still reads as a wait once it names the card", CONTRACT,
     "\\n\\n## Built on\\n\\nThe part “{title}”, which this card builds on, is filed as ",
     "\\n\\n## Waiting on\\n\\nThis card builds on “{title}”, a part of the same requirement, "
     "is filed as "),

    # 4. bounded, once, the platform's, with why, in place
    ("a round rewrites every card at once", WAITS,
     "    for one in list(found)[:max(0, limit)]:\n",
     "    for one in list(found):\n"),
    ("a card changed meanwhile is written over", WAITS,
     "            if as_titled(title_in(body)) != as_titled(one.title):\n"
     "                continue\n",
     ""),
    ("the change is not recorded as the platform's", WAITS,
     "by=BY_THE_PLATFORM, why=said,", "by=\"a person\", why=said,"),
    ("the change is recorded with no why", WAITS,
     "by=BY_THE_PLATFORM, why=said,", "by=BY_THE_PLATFORM, why=\"\","),
    ("a sentence brought up to date lifts the card's ending", ENDINGS,
     '"instructed", "amended"})', '"instructed"})'),
    ("a card that is closed cannot be amended", TABLE,
     "                                  State.WAITING_ON_A_PERSON, State.MERGED, State.STAGED,\n"
     "                                  State.DELIVERED, State.CLOSED}),",
     "                                  State.WAITING_ON_A_PERSON, State.MERGED, State.STAGED}),"),

    # 5. the two doors
    ("the hourly round leaves the sentences alone", WAITS,
     "    amend_by_the_platform(project)\n    return found\n",
     "    return found\n"),
    ("a breakdown that files the part leaves the sentences alone", MODULE,
     "    _the_sentences_are_amended(module, whole, tracker=tracker, board=board)\n\n\n"
     "def _the_sentences_are_amended",
     "\n\ndef _the_sentences_are_amended"),
]
