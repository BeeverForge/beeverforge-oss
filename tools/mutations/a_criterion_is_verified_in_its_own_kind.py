"""A criterion is verified in its own kind: a check executed, a reading read and met — proven by
breaking it.

THE CLAIMS, each held by `tests/test_a_document_card_is_verified_by_being_read.py`:

  1. **A reading read and met counts**: a document read against every criterion, and the mixed
     case — six executed, one reading read — merge.
  2. **A check not executed still holds**, and so does a reading unjudged, a review that judged
     nothing, rejected, or could not be read.
  3. **Which criteria are readings**: declared so, or a document card's prose content; a change
     that is not only prose (a configuration with its validation) is checks.
  4. **The machine says it**, and the run keeps what the card delivers and how it is proved.
  5. **The requester is told where to read the document.**
"""

TEST = "tests/test_a_document_card_is_verified_by_being_read.py"

POLICY = "beeverforge/orchestrator/merge_policy.py"
READINESS = "beeverforge/product/readiness.py"
#: the kind of a criterion is the Core's since 2026-12-12 (ADR-0033: the review's port reads it)
CRITERIA = "beeverforge/contracts/criteria.py"
MACHINE = "beeverforge/orchestrator/machine.py"
FOLLOWUP = "beeverforge/product/followup.py"
LOOPS = "beeverforge/lifecycle/loops.py"

MUTATIONS = [
    ("a reading read against its criterion still never merges", POLICY,
     # re-pinned for #1200: the named check's exception follows on its own line
     "            and not verified_in_its_kind(result)\n",
     "            and not False\n"),

    # RE-PINNED 2026-12-12: a reading is also the check placed by its number (proof at the source)
    ("a check nothing executed counts as read", POLICY,
     "        if _flat(check.criterion) not in reading and id(check) not in readings:\n"
     "            return False\n",
     ""),

    ("a reading not judged counts", POLICY,
     "        if check.status != \"passed\":\n            return False\n",
     "        if check.status == \"failed\":\n            return False\n"),

    ("a review that judged nothing counts", POLICY,
     "    if not review.acceptance:\n        return False\n    reading = ",
     "    reading = "),

    ("a review that could not be read counts", POLICY,
     "    if review is None or not_a_verdict(review) or review.decision == \"rejected\":\n",
     "    if review is None or review.decision == \"rejected\":\n"),

    ("a review that rejected it counts", POLICY,
     "    if review is None or not_a_verdict(review) or review.decision == \"rejected\":\n",
     "    if review is None or not_a_verdict(review):\n"),

    ("a configuration file in the documentation folder is prose", POLICY,
     "    return all(p.lower().endswith(PROSE_EXTENSIONS) and p.startswith(roots) for p in "
     "touched)",
     "    return all(p.startswith(roots) for p in touched)"),

    ("a prose file outside the documentation folder is a document's", POLICY,
     "    return all(p.lower().endswith(PROSE_EXTENSIONS) and p.startswith(roots) for p in "
     "touched)",
     "    return all(p.lower().endswith(PROSE_EXTENSIONS) for p in touched)"),

    # RE-PINNED 2026-12-12: a declared proof is read by its form (`parse`), proof at the source
    ("a declared reading is read as a check", CRITERIA,
     "    return proof is not None and proof.kind in (READING, MANUAL_VERIFY)",
     "    return False"),

    ("a declared check is read as a reading", CRITERIA,
     "    return proof is not None and proof.kind in (READING, MANUAL_VERIFY)",
     "    return True"),

    # re-pinned 2026-12-12: the prose-only inference is the fallback for a card with no kind at all
    ("an undeclared criterion of any card is a reading", READINESS,
     "    return [str(c.text) for c in criteria if document and prose_only is True]\n",
     "    return [str(c.text) for c in criteria]\n"),

    ("an undeclared criterion of a document that also changed code is a reading", READINESS,
     "    return [str(c.text) for c in criteria if document and prose_only is True]\n",
     "    return [str(c.text) for c in criteria if document]\n"),

    ("the machine never says which criteria are readings", MACHINE,
     "        result.reading_criteria = reading_criteria(getattr(self, \"_criteria\", ()) or (),\n",
     "        result.reading_criteria = (lambda *_a, **_k: [])(getattr(self, \"_criteria\", ()) or (),\n"),

    ("the run never keeps how each criterion is proved", MACHINE,
     "            self._criteria = list(ticket.acceptance_criteria)\n",
     ""),

    ("the announcement does not say where to read the document", FOLLOWUP,
     "            + documents_line(loop, language=language))",
     "            )"),

    ("a delivered document card is not found", LOOPS,
     "            delivered = change.what_a_change_delivered(project, ref)\n"
     "            only = only and",
     "            delivered = None\n"
     "            only = only and"),
]
