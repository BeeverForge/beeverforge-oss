"""An answer about one card says each event once, in the person's words, and holds that card alone.

THE CHECK: a merge held twice by the record is said once (the commit or the minute), the review's
word comes from the catalogue, and the facts for a question about one card hold that card and the
cards it waits for.
"""

TEST = "tests/test_an_answer_about_one_card_holds_that_card_alone.py"
STORY = "beeverforge/lifecycle/story.py"
TOLD = "beeverforge/product/blockers_told.py"
CONV = "beeverforge/techlead/conversation.py"
COMMENTS = "beeverforge/techlead/comments.py"

MUTATIONS = [
    ("a merge is said every time the record holds it", STORY,
     "            same = _the_same_merge(row, merged)\n",
     "            same = None\n"),
    ("the same commit is not the same merge", STORY,
     "    return {m for m in (str(facts.get(\"sha\") or \"\"), "
     "str(getattr(row, \"ts\", \"\") or \"\")[:16]) if m}\n",
     "    return {m for m in (str(getattr(row, \"ts\", \"\") or \"\")[:16],) if m}\n"),
    ("the minute is not the same merge", STORY,
     "    return {m for m in (str(facts.get(\"sha\") or \"\"), "
     "str(getattr(row, \"ts\", \"\") or \"\")[:16]) if m}\n",
     "    return {m for m in (str(facts.get(\"sha\") or \"\"),) if m}\n"),
    ("the merge that names who is dropped", STORY,
     "                if who:\n                    lines[same] = line\n",
     "                pass\n"),
    ("the account tells the merge twice", STORY,
     "            if _the_same_merge(row, merged) is not None:\n                continue\n",
     "            if False:\n                continue\n"),
    ("the review's word is the platform's own", STORY,
     "word=verdict_said(facts[\"review\"], language)",
     "word=facts[\"review\"]"),
    ("the review's word is always English", STORY,
     "word=verdict_said(facts[\"review\"], language)",
     "word=verdict_said(facts[\"review\"], \"en\")"),
    ("an unknown word is said as it is", STORY,
     "    return said.get(str(word or \"\").strip().lower(), said[\"\"])\n",
     "    return said.get(str(word or \"\").strip().lower(), str(word))\n"),
    ("the account says the review's word as it is", STORY,
     "f\"{verdict_said(facts['review'], 'en')}.\"",
     "f\"{facts['review']}.\""),
    ("the facts for a card hold the whole list", TOLD,
     "    about = _cards_asked_about(module)\n",
     "    about = []\n"),
    ("a card's neighbours are not told", TOLD,
     "    mine = [i for i in read.items if i.card and canonical_ref(str(i.card)) in near]\n",
     "    mine = [i for i in read.items if i.card and canonical_ref(str(i.card)) in "
     "{canonical_ref(c) for c in cards}]\n"),
    ("the Tech Lead is handed every job", CONV,
     "    if about_card:\n        jobs = jobs_about(project, jobs, about_card)\n",
     "    if False:\n        jobs = jobs_about(project, jobs, about_card)\n"),
    ("the comment's card is not passed on", COMMENTS,
     "about_card=_ABOUT.get(), language=language or None)",
     "about_card=\"\", language=language or None)"),
    ("a card whose waits are unread keeps every job", CONV,
     "    return [j for j in jobs if canonical_ref(str(j.get(\"issue\") or \"\")) in wanted]\n",
     "    return jobs if len(wanted) == 1 else "
     "[j for j in jobs if canonical_ref(str(j.get(\"issue\") or \"\")) in wanted]\n"),
]
