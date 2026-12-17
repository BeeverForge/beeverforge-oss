"""A part is never refused for its title's length: the judge's reasons about it are dropped.

THE CHECK: the judge reads the card under its whole title; `without_title_length` drops the
findings (and their `told`) about a title's length or shortening, and a card nothing else is found
against passes; any other reason still refuses.
"""

TEST = "tests/test_a_shortened_title_is_never_a_reason_to_refuse_a_card.py"
CARDS = "beeverforge/product/cards.py"

MUTATIONS = [
    ("the judge reads the board's label, not the whole title", CARDS,
     "card=f\"# {fields.get('title_whole') or card.title}\\n\\n{body}\",\n",
     "card=f\"# {card.title}\\n\\n{body}\",\n"),
    ("the judge's verdict is taken as it is", CARDS,
     "    if said is None or not any(about_the_titles_length(f) for f in said.findings):\n",
     "    if True:\n"),
    ("a reason about the shortening is not about the length", CARDS,
     "    return bool(_CHARACTERS.search(text) or (_TITLE.search(text) and _SIZE.search(text)))\n",
     "    return bool(_CHARACTERS.search(text))\n"),
    ("a card nothing else is found against stays refused", CARDS,
     "    return replace(said, findings=(), told=(), critical=(), because=(), passed=True)\n",
     "    return replace(said, findings=(), told=())\n"),
    ("the dropped reason is dropped in silence", CARDS,
     "    log.warning(\"BEEVERFORGE_CARD_JUDGE_TITLE_LENGTH_IGNORED project=%s",
     "    log.debug(\"BEEVERFORGE_CARD_JUDGE_TITLE_LENGTH_IGNORED project=%s"),
    ("every finding goes when one is about the title", CARDS,
     "    kept = tuple(f for i, f in enumerate(said.findings) if i not in drop)\n",
     "    kept = ()\n"),
]
