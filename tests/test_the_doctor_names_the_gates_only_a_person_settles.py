# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

#: Recorded from `gh api repos/<owner>/<repo>/rules/branches/main` on a live repository,
#: 2026-09-19 — with a required status check added, in the shape GitHub documents for that rule.
RULES = [
    {"type": "deletion", "parameters": {}},
    {"type": "non_fast_forward", "parameters": {}},
    {"type": "required_linear_history", "parameters": {}},
    {"type": "pull_request", "parameters": {"require_code_owner_review": False,
                                            "required_approving_review_count": 1,
                                            "required_review_thread_resolution": True}},
    {"type": "required_status_checks",
     "parameters": {"required_status_checks": [{"context": "test"}]}},
]


#: Recorded from `gh api repos/<owner>/<repo>/branches/main` on the same repository, the same
#: day: a branch a RULESET gates is `protected`, and `protection.enabled: false` says there is no
#: classic branch protection beside it (#206 — whose guard holds every other shape of this read).
BRANCH = {"name": "main", "protected": True, "protection": {
    "enabled": False,
    "required_status_checks": {"checks": [], "contexts": [], "enforcement_level": "off"}}}
