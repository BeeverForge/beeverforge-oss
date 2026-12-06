"""#725, proven by breaking it — a job writes ITS card, in the card's own repository.

THREE CUTS: the qualification itself, the factory's wrapping, and the default-repository exemption.
"""

TEST = "tests/test_a_card_of_a_second_repository_writes_to_its_own_card.py"

SCOPED = "beeverforge/adapters/tracker/card_scoped.py"
FACTORY = "beeverforge/factory.py"

MUTATIONS = [
    ("the qualification is cut: a bare ref of the card goes through bare, onto the default "
     "repository's card of the same number", SCOPED,
     "        if not repo and canonical_ref(bare) == self._card_bare:\n",
     "        if False:\n"),

    ("the runner's tracker is not wrapped: the job writes the bare id again", FACTORY,
     "        tracker = scoped_to_card(tracker, card)\n", "        pass\n"),

    ("every bare ref is qualified, another card of the default repository included", SCOPED,
     "        if not repo and canonical_ref(bare) == self._card_bare:\n",
     "        if not repo:\n"),
]
