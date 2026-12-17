"""One failure of one card is one notice, whichever role raises it."""

TEST = "tests/test_one_failure_is_one_notice_whoever_raises_it.py"
NOTICE = "beeverforge/ops/notice.py"

MUTATIONS = [
    ("a raiser that gave no card is never taken to be about the card its words name", NOTICE,
     "    card = canonical_ref(card) if card else _the_one_card_named(seen)\n",
     "    card = canonical_ref(card) if card else \"\"\n"),
    ("words that name several cards are about the first", NOTICE,
     "    return cards[0] if len(cards) == 1 else \"\"\n",
     "    return cards[0] if cards else \"\"\n"),
]
