"""Asked what happened on a card, the platform says the key lines of its record under the reply,
and the reply does not open with what waits for the person.

THE CHECK: the repair, each pass with who asked and its files, the review's word and the merge are
under the reply in the person's language; a line already said is not said twice; a question about
a card is not opened with the day's list.
"""

TEST = "tests/test_what_happened_on_a_card_is_said_by_the_platform_under_the_reply.py"
ENGINE = "beeverforge/product/engine.py"
STORY = "beeverforge/lifecycle/story.py"
TOLD = "beeverforge/product/blockers_told.py"

MUTATIONS = [
    ("the reply goes out without the record's key lines", ENGINE,
     "                                        _the_story_facts(ex, said), _the_list_said(ex)) "
     "if x)\n",
     "                                        \"\", _the_list_said(ex)) if x)\n"),
    ("a line the reply already says is said again", ENGINE,
     'rest = [x for x in lines[1:] if x.removeprefix("- ") not in said]',
     "rest = list(lines[1:])"),
    ("the pass does not say who asked for it", STORY,
     'n=number, by=by or "?", what=what))', 'n=number, by="?", what=what))'),
    ("the repair is not said", STORY,
     "        if repair:\n            line = said", "        if False:\n            line = said"),
    ("the platform says its lines in English whatever the language", STORY,
     "    said = _pick(_KEY, language)\n", "    said = _KEY[\"en\"]\n"),
    ("a question about a card is opened with the day's list", TOLD,
     "if read.counts[blockers.YOU] and not _about_a_card(module) and _first_of_the_day(module):",
     "if read.counts[blockers.YOU] and _first_of_the_day(module):"),
]
