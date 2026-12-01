"""A queue proposal names every card its confirmation queues, and a role sentence naming other
cards is not posted beside it (#475).

Run:  .venv/bin/python tools/mutate.py tools/mutations/475_a_queue_proposal_names_every_card.py

Rows 1-5 break the check on the role's sentence: the drop disabled (today's defect), the equality
weakened to a subset, the equality inverted, a card-free sentence dropped, a bare count read as a
card. Rows 6-7 break the list read from the staged numbers: the numbers ignored, and the bare line
for a staged number the proposal has no item for. Rows 8-9 drop the case fold on either side, so a
Jira key written in another case than the staged one reads as another card.

NOT A ROW: `_queue_reply` no longer passing `numbers=` to `queue_proposal`. On this path the
staged numbers are built from the proposal's items, in their order, so the list reads the same
either way and no test can turn that row red; rows 6-7 hold the keyword's behaviour itself.
"""

TEST = "tests/test_a_queue_proposal_names_every_staged_card.py"

EN = "beeverforge/product/engine.py"
VO = "beeverforge/product/voice.py"

MUTATIONS = [
    ("TODAY'S DEFECT: the role's sentence is always posted, whatever cards it names", EN,
     "        preamble = _preamble_beside(preamble, numbers, project=project)\n",
     "",
     TEST + "::test_a_sentence_naming_only_card_1_is_not_posted_beside_three_staged"),

    ("a sentence naming a subset of the staged cards is kept", EN,
     "    if not named or named == staged:\n",
     "    if not named or named <= staged:\n",
     TEST + "::test_a_sentence_naming_only_card_1_is_not_posted_beside_three_staged"),

    ("the equality is inverted, so a sentence naming exactly the staged cards is dropped", EN,
     "    if not named or named == staged:\n",
     "    if not named or named != staged:\n",
     TEST + "::test_a_sentence_naming_exactly_the_staged_cards_still_leads"),

    ("a sentence naming no card is dropped", EN,
     "    if not named or named == staged:\n",
     "    if named == staged:\n",
     TEST + "::test_a_sentence_naming_no_card_still_leads"),

    ("a number written without `#` counts as a card", EN,
     "        if match.isdigit():\n            continue\n",
     "",
     TEST + "::test_a_sentence_counting_cards_without_a_hash_still_leads"),

    ("the list ignores the staged numbers and reads the proposal's items", VO,
     "    if numbers is None:\n        return list(proposal.items)\n",
     "    if True:\n        return list(proposal.items)\n",
     TEST + "::test_every_staged_number_is_listed_even_one_the_proposal_items_lack"),

    ("a staged number the proposal has no item for gets no line", VO,
     "    return [items.get(canonical_ref(n)) or Proposed(ticket=str(n)) for n in numbers]\n",
     "    return [items[canonical_ref(n)] for n in numbers if canonical_ref(n) in items]\n",
     TEST + "::test_every_staged_number_is_listed_even_one_the_proposal_items_lack"),

    ("a key the sentence writes in lowercase is not folded", EN,
     "        named.add(canonical_ref(match).upper())\n",
     "        named.add(canonical_ref(match))\n",
     TEST + "::test_a_sentence_naming_the_staged_jira_keys_in_lowercase_still_leads"),

    ("a key staged in lowercase is not folded", EN,
     "    staged = {canonical_ref(n).upper() for n in numbers}\n",
     "    staged = {canonical_ref(n) for n in numbers}\n",
     TEST + "::test_a_sentence_in_capitals_matches_jira_keys_staged_in_lowercase"),
]
