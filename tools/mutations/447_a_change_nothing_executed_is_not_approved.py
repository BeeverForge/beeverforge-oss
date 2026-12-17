"""A change whose acceptance criteria nothing executed is not announced as approved (#447)."""

TEST = "tests/test_a_change_nothing_executed_is_not_approved.py"
EVIDENCE = "beeverforge/review/evidence.py"
VERDICT = "beeverforge/review/verdict.py"
POLICY = "beeverforge/orchestrator/merge_policy.py"
MACHINE = "beeverforge/orchestrator/machine.py"
VOICE = "beeverforge/product/voice.py"
HARNESS = "beeverforge/adapters/reviewer/harness.py"

MUTATIONS = [
    # ── the platform decides what executed ─────────────────────────────────────────────────────
    ("the reviewer's own `executed_by` is trusted", EVIDENCE,
     "        name = next((passed[g] for g in cited(check.evidence) if g in passed), None)\n",
     "        name = check.executed_by or next((passed[g] for g in cited(check.evidence)\n"
     "                                          if g in passed), None)\n"),
    ("a gate that failed counts as having executed the evidence", EVIDENCE,
     "              if v.passed and not v.unrunnable}\n",
     "              if not v.unrunnable}\n"),
    ("a bare gate name in prose counts as a citation", EVIDENCE,
     'CITATION = re.compile(r"\\bgate:\\s*`?([A-Za-z0-9_.\\-]+)`?", re.IGNORECASE)\n',
     'CITATION = re.compile(r"\\b(?:gate:\\s*)?`?([A-Za-z0-9_.\\-]+)`?", re.IGNORECASE)\n'),
    # re-pinned 2026-12-12: a planned test or gate is executed by the plan (proof at the source)
    ("a passed criterion counts as verified whatever executed it", VERDICT,
     '        elif executed and (status == "passed" or proof in ("test", "gate")):\n',
     '        elif status == "passed" or proof in ("test", "gate"):\n'),
    # ── the stance is computed ─────────────────────────────────────────────────────────────────
    ("the reviewer's decision word decides again", VERDICT,
     "    if not_verified(verdict):\n",
     "    if False:\n"),
    ("a failed criterion under an approval stays an approval", VERDICT,
     '    if tally["checked"] and tally["failed"]:\n',
     "    if False:\n"),
    ("a review that mapped no criterion counts as verified", VERDICT,
     '    return tally["total"] == 0 or tally["unverified"] > 0\n',
     '    return tally["unverified"] > 0\n'),
    ("a verdict made before the check is judged by data it never carried", VERDICT,
     '    if not tally["checked"] or tally["failed"]:\n',
     '    if tally["failed"]:\n'),
    # ── every surface ──────────────────────────────────────────────────────────────────────────
    ("a change nobody verified merges by itself", POLICY,
     # re-pinned 2026-12-11 (K8): a reading verified by being read is the one exception
     # re-pinned 2026-12-12: the hold of a result with no plan (proof at the source)
     # re-pinned for #1200: the hold has a second exception, a NAMED check passed on the head
     "    elif (result.review is not None and _not_verified(result.review)\n"
     "            and not verified_in_its_kind(result)\n",
     "    elif (False\n            and not verified_in_its_kind(result)\n"),
    # re-pinned for #1200: the hold has one exception, a NAMED check that passed on the head, and
    # the cut that reaches that clause runs against the test that pins it
    ("a change nobody verified merges whenever a check is named, passed or not", POLICY,
     "            and not (check_settles and manifest.merge_verified_by)):\n",
     "            and not manifest.merge_verified_by):\n",
     "tests/test_a_named_check_settles_not_verified_for_the_merge.py"),
    # re-pinned 2026-12-12: settled against the plan too (proof at the source)
    ("a review bypasses the evidence check", MACHINE,
     # re-pinned 2026-12-13: every reading is settled in `_settled`
     "        return self._settled(review_input.ticket, review,\n"
     "                             review_input.validations if ran is None else ran)\n",
     "        return review\n"),
    ("the pull request heads with the reviewer's word over no evidence", MACHINE,
     "        unverified = not unread and _verdict.not_verified(r.model_dump())\n",
     "        unverified = False\n"),
    ("the requester has no sentence for an unverified change", VOICE,
     '    "not_verified": {"pt-BR": " — a revisão automática não conseguiu verificar: nada '
     'executou o "\n',
     '    "_not_verified": {"pt-BR": " — a revisão automática não conseguiu verificar: nada '
     'executou o "\n'),
    # re-pinned 2026-10-04: the verdict query's projection is `verdict.of_result` (#414)
    ("the verdict query drops whether the evidence was checked", VERDICT,
     '        "evidence_checked": bool(getattr(review, "evidence_checked", False)),\n',
     '        "evidence_checked": False,\n'),
    ("the reviewer is never told how to cite a gate", HARNESS,
     # re-pinned for #627: the written-answer rule follows it, and stays
     '        _INSTRUCTIONS + " " + EVIDENCE_RULE + " " + WRITTEN_ANSWER_RULE,\n',
     '        _INSTRUCTIONS + " " + WRITTEN_ANSWER_RULE,\n'),
]
