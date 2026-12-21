"""Cut each guard of the computed review decision, one at a time (#1195).

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/1195_the_review_decision_follows_from_the_findings.py
"""

TEST = "tests/test_the_review_decision_follows_from_the_findings.py"

_MACHINE = "beeverforge/orchestrator/machine.py"
_EVIDENCE = "beeverforge/review/evidence.py"

MUTATIONS = [
    ("settle: a failed criterion no longer makes the decision rejected",
     _EVIDENCE,
     "    blocking = (any(c.status == \"failed\" for c in review.acceptance)\n"
     "                or any(",
     "    blocking = (False\n"
     "                or any("),
    ("settle: an out-of-scope high finding rejects too (scope is not read)",
     _EVIDENCE,
     "any(f.in_scope and f.severity in (\"high\", \"critical\")",
     "any(f.severity in (\"high\", \"critical\")"),
    ("settle: a critical finding does not reject, only high",
     _EVIDENCE,
     "f.severity in (\"high\", \"critical\")",
     "f.severity in (\"high\",)"),
    ("settle: a high finding does not reject, only critical",
     _EVIDENCE,
     "f.severity in (\"high\", \"critical\")",
     "f.severity in (\"critical\",)"),
    ("settle: the computed decision is never applied",
     _EVIDENCE,
     "    decision = \"rejected\" if blocking else review.decision",
     "    decision = review.decision"),
    ("settle: the model's own word is not kept",
     _EVIDENCE,
     "\"decision\": decision, \"model_decision\": review.model_decision or review.decision})",
     "\"decision\": decision})"),
    ("settle: a review that did not complete is computed on too",
     _EVIDENCE,
     "    if not_a_verdict(review):\n        return review\n    blocking",
     "    blocking"),
    ("the repair brief hands over out-of-scope findings as well as in-scope ones",
     _MACHINE,
     "    shown = [f for f in review.findings if f.in_scope]\n",
     "    shown = list(review.findings)\n"),
    ("the repair brief falls back to out-of-scope findings even when a criterion failed",
     _MACHINE,
     "    if not shown and not _failed_criteria(review):\n",
     "    if not shown:\n"),
    ("the repair brief does not name the failed criteria",
     _MACHINE,
     "    for c in _failed_checks(review):\n"
     "        evidence = f\": {c.evidence}\" if c.evidence else \"\"\n"
     "        found.append(f\"- [criterion not met] {c.criterion}{evidence}\")\n",
     ""),
    ("a review rejected only on a failed criterion is not actionable (the job escalates)",
     _MACHINE,
     "    return bool(review.findings) or bool(_failed_criteria(review))",
     "    return bool(review.findings)"),
    ("a model-rejected review with only out-of-scope findings is not actionable",
     _MACHINE,
     "    return bool(review.findings) or bool(_failed_criteria(review))",
     "    return any(f.in_scope for f in review.findings) or bool(_failed_criteria(review))"),
    ("the review repair runs in advisory mode too",
     _MACHINE,
     "    if advisory:\n"
     "        return bool(_failed_criteria(review))\n",
     "    if advisory:\n"
     "        return review.decision == \"rejected\"\n"),
    ("the body does not show the model's word beside a different computed decision",
     _MACHINE,
     "        differs = bool(r.model_decision) and r.model_decision != r.decision",
     "        differs = False"),
]
