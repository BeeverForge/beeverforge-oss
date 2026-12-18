"""What a card delivers into the context repository, after the review of the step — proven by
breaking it.

THE CLAIMS, each held by a named test:

  1. **A record nothing read is held, not carried to the merge**: rejected, a criterion not met,
     no review (`test_a_record_of_a_card_of_code_and_a_record_that_nothing_found_correct_is_held_
     not_carried`).
  2. **A paused card of documents only pushes no branch.**
  3. **A link is never followed**: as the outbox, inside it, or written back through.
  4. **A repository that cannot be read stops a card that delivers a document**, and a code card
     is still run.
  5. **Only a request for a record is a delivery of documents**, and a technology's name is no
     file (`tests/test_the_words_that_decide_where_a_card_is_delivered_fire_only_on_a_delivery.py`).
"""

TEST = "tests/test_a_document_card_is_delivered_into_the_context_repository.py"
CORPUS = "tests/test_the_words_that_decide_where_a_card_is_delivered_fire_only_on_a_delivery.py"

DELIVERY = "beeverforge/product/delivery.py"
MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    ("a record is carried whatever the review said", MACHINE,
     "        unread = _a_record_nothing_found_correct(result.review)\n        if unread:\n",
     "        unread = _a_record_nothing_found_correct(result.review)\n        if False:\n"),

    ("a record is carried with no review at all", MACHINE,
     "    if review is None:\n        return \"this project's review is off, so nothing read",
     "    if review is None:\n        return \"\"  # \"nothing read"),

    ("a record the review rejected is carried", MACHINE,
     "    if review.decision == \"rejected\":\n        return f\"the review rejected it",
     "    if False:\n        return f\"the review rejected it"),

    ("a record is carried though a criterion was not found met", MACHINE,
     "    if not review.acceptance or unmet:\n",
     "    if False:\n"),

    ("a paused card of documents only pushes its branch", MACHINE,
     "                if not self._delivers_only_documents() else resume_handle\n",
     "                if True else resume_handle\n"),

    ("an outbox that is a link is followed", DELIVERY,
     "    if top.is_symlink():\n",
     "    if False:\n"),

    ("a link inside the outbox is followed", DELIVERY,
     "        if linked:\n",
     "        if False:\n"),

    ("the documents of an earlier attempt are written through a link", MACHINE,
     "        if root.is_symlink():\n            log.warning(\"BEEVERFORGE_OUTBOX_NOT_RESTORED",
     "        if False:\n            log.warning(\"BEEVERFORGE_OUTBOX_NOT_RESTORED"),

    # RETIRED AT THE MERGE: "a context repository that cannot be read" is decided where the card's
    # delivery is decided (`delivery_of` raises `Undecided`, and the run holds on it), so the two
    # rows that cut this plan's own pre-check have nothing left to cut. The rows that prove the
    # hold are in the plan of the unreadable context repository.

    ("a title that opens with the record does not ask for it", DELIVERY,
     "    r\"^\\W*ADR\\b",
     "    r\"^\\W*ADRX\\b", CORPUS),

    ("a record is asked for by a word that only mentions it", DELIVERY,
     "    r\"(?<!\\w)(?:write|draft|propose|create|author|prepare|produce|compose|escrev",
     "    r\"(?<!\\w)(?:write|draft|propose|create|author|prepare|produce|compose|show|escrev",
     CORPUS),

    ("a list of the records is taken for a record asked for", DELIVERY,
     "(?!\\s+(?:list|page|view|screen|panel|tab|column|field|link|filter|search|table\"\n"
     "    r\"|section|index|count))\"",
     "(?!\\s+(?:zzz1|zzz2|zzz3|zzz4|zzz5|zzz6|zzz7|zzz8|zzz9|zzz10|zzz11\"\n"
     "    r\"|zzz12|zzz13|zzz14))\"", CORPUS),

    ("a technology's name in prose is a file of the code", DELIVERY,
     "r\"|`(?:\\./)?([\\w\\-]+\\.\" + _ENDING + r\")`\", re.IGNORECASE)",
     "r\"|(?:\\./)?([\\w\\-]+\\.\" + _ENDING + r\")\\b\", re.IGNORECASE)", CORPUS),

    ("a file written in backticks is no sign of code", DELIVERY,
     "r\"|`(?:\\./)?([\\w\\-]+\\.\" + _ENDING + r\")`\", re.IGNORECASE)",
     "r\"|`(?:\\./)?([\\w\\-]+\\.ZZZ)`\", re.IGNORECASE)", CORPUS),

    ("a rejected document earns no repair in a blocking project", MACHINE,
     "               and attempts < self.manifest.review_repair_max_attempts\n"
     "               and _actionable_review(result.review) and not not_a_verdict(result.review)\n"
     "               and not self._over_cost_ceiling(total_cost)):\n            attempts += 1\n"
     "            self._set_state(ticket, JobState.REPAIRING)\n            rep = self._repair(ws, "
     "self._build_context(ticket, ws),\n                               _review_repair_brief",
     "               and False\n"
     "               and _actionable_review(result.review) and not not_a_verdict(result.review)\n"
     "               and not self._over_cost_ceiling(total_cost)):\n            attempts += 1\n"
     "            self._set_state(ticket, JobState.REPAIRING)\n            rep = self._repair(ws, "
     "self._build_context(ticket, ws),\n                               _review_repair_brief"),

    ("the repaired document is not the one carried", MACHINE,
     "            result.documents = documents\n            result.review = read_them()\n",
     "            result.review = read_them()\n"),

    ("a repair that empties the outbox is not held", MACHINE,
     "            if cannot or not documents:\n                return self._hold(ticket, owner, "
     "f\"after review-repair",
     "            if False:\n                return self._hold(ticket, owner, "
     "f\"after review-repair"),
]
