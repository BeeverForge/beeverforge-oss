"""A breakdown is handed the cards that already execute its requirement, and files each card
through the semaphore after asking again (#563, ADR-0051 D18 slice 18d; #567's last slice),
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/563d_the_breakdown_asks_what_its_requirement_has.py

The claims, each a row:

  1. the decomposition is handed the cards that execute the requirement, open and closed, in their
     own words and in its own prompt — an older role is called as before — and a front a closed
     one carries is reused, with nothing noted on a card that already says it executes it;
  2. a card of the requirement that appeared since the breakdown began holds every front not yet
     filed, naming it;
  3. the breakdown's own cards are never strangers to the re-read;
  4. the re-read and the write run under the semaphore, the vet before it;
  5. a board that cannot be read files as before, and says so.
"""

TEST = "tests/test_the_breakdown_asks_what_its_requirement_has.py"
MODULE = "beeverforge/product/module.py"
ROLE = "beeverforge/product/role.py"
PARSE = "beeverforge/adapters/tracker/parse.py"

MUTATIONS = [
    # 1. what the decomposition is handed
    # Re-pinned by #486: the keywords moved into `_breakdown_inputs`, beside the ADRs and gates.
    ("the decomposition is handed nothing", MODULE,
     '    out = {"carrying": carrying} if _takes(issues_for, "carrying") else {}\n',
     "    out = {}\n"),
    ("an older role is handed what it does not take", MODULE,
     'out = {"carrying": carrying} if _takes(issues_for, "carrying") else {}',
     'out = {"carrying": carrying} if True else {}'),
    ("a closed card of the requirement is not counted as carrying it", MODULE,
     '    return [t for t in tickets or [] if _cited_requirement(getattr(t, "body", "") or "") '
     "== number]",
     '    return [t for t in tickets or [] if getattr(t, "state", "") != "closed"\n'
     '            and _cited_requirement(getattr(t, "body", "") or "") == number]'),
    ("a front a closed carrier carries is filed again", MODULE,
     "                          | {t.number for t in carrying_work or []})\n",
     "                          )\n"),
    # RE-PINNED (#490): the check reads the requirement's file too
    ("a card that already executes the requirement is told so again", MODULE,
     "                path=getattr(requirement, \"path\", \"\"))}:\n"
     "            return claimed\n",
     "                path=getattr(requirement, \"path\", \"\"))}:\n"
     "            pass\n"),
    # re-pinned 2026-12-14: the parts with no card follow the cards
    ("the prompt carries no card", ROLE,
     '            + carried\n'
     '            + _missing_section(missing, only=only_missing)\n',
     '            + _missing_section(missing, only=only_missing)\n'),
    ("the prompt does not say what the cards mean", ROLE,
     # re-pinned by #486: the sizing rules now follow this clause
     "               \"delivered work twice.\" if carried else \"\")\n",
     "               \"delivered work twice.\" if False else \"\")\n"),
    # RE-PINNED: the box is taken off once, where the card is parsed, for every reader
    ("a criterion is shown with its markdown checkbox", PARSE,
     '    bare = _BOX.sub("", text, count=1)\n',
     "    bare = text\n"),

    # 2. a card that appeared meanwhile
    ("TODAY'S RUN: a card filed by hand meanwhile stops nothing", MODULE,
     "        if not arrived:\n            return None\n",
     "        if True:\n            return None\n"),
    # re-pinned 2026-12-14: a circle of waits is asked about first
    ("a stopped breakdown files the fronts it has not reached", MODULE,
     '            elif fence.stopped is not None:\n',
     '            elif False:\n'),

    # 3. its own cards
    ("its own cards are strangers to its re-read", MODULE,
     "                   if canonical_ref(t.number) not in self.known | self.own]",
     "                   if canonical_ref(t.number) not in self.known]"),
    ("the fence is never told what the breakdown filed", MODULE,
     "                fence.filed(result)\n", ""),

    # 4. the lock
    ("the re-read and the write run outside the semaphore", MODULE,
     "            written = self._checked_write(\n"
     "                act=f\"file work: {title[:60]}\", kind=\"ticket\", text=title, seen=None,\n"
     "                write=_write, saved=_saved_on_the_board, against=_CARD_KINDS,\n"
     "                found=_the_card_just_asked_for)",
     "            written = _write()"),
    ("the vet, a model call, runs under the semaphore", MODULE,
     "            vetted, why = vet(draft)\n",
     "            from beeverforge.product import semaphore as _semaphore\n"
     "            with _semaphore.held(self.project):\n"
     "                vetted, why = vet(draft)\n"),

    # 5. a board that cannot be read
    ("a board unread before a card is filed in silence", MODULE,
     "        if error:\n            log.warning(\"BEEVERFORGE_PRODUCT_BREAKDOWN_UNFENCED",
     "        if False:\n            log.warning(\"BEEVERFORGE_PRODUCT_BREAKDOWN_UNFENCED"),
    ("a board unread when it began is fenced against nothing it knows", MODULE,
     "        if self.known is None:\n            return None\n",
     "        if False:\n            return None\n"),
]
