"""A problem card the factory closed is closed once, proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_problem_card_the_factory_closed_is_closed_once.py

The claims, each a row:
  1. the local tracker finds an OPEN card by its title, as the port says — never the closed one;
  2. a card the search answers is read by its ref before it is believed open, so a search one close
     behind neither closes it again nor stands it in for a trouble that came back;
  3. a card that could not be read is not said to be closed: the search's word stands.
"""

TEST = "tests/test_a_problem_card_the_factory_closed_is_closed_once.py"
IMP = "beeverforge/ops/impediment.py"
LOCAL = "beeverforge/adapters/tracker/local.py"

MUTATIONS = [
    ("TODAY'S RUN: the local tracker finds the newest card of any state", LOCAL,
     "\"SELECT ref FROM cards WHERE project = ? AND title = ? AND state = 'open' \"",
     "\"SELECT ref FROM cards WHERE project = ? AND title = ? \"",
     f"{TEST}::test_the_local_tracker_finds_an_open_card_by_its_title_and_never_a_closed_one"),
    ("what the search answers is believed open unread", IMP,
     "        if found and not _reads_closed(trk, str(found)):", "        if found:",
     f"{TEST}::test_a_tracker_whose_search_still_answers_the_closed_card_has_it_left_alone"),
    ("a card that cannot be read is said to be closed", IMP,
     "        log.info(\"BEEVERFORGE_OPS_UNREADABLE ref=%s (%s) — the search's word for it stands\", ref,\n"
     "                 str(exc)[:160])\n        return False",
     "        log.info(\"BEEVERFORGE_OPS_UNREADABLE ref=%s (%s) — the search's word for it stands\", ref,\n"
     "                 str(exc)[:160])\n        return True"),
]
