# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
from types import SimpleNamespace

DOCS = "https://docs.github.com/rest/branches/branch-protection#get-branch-protection"


#: LIVE — a topic branch of the same repository.
BRANCH_UNPROTECTED = {"name": "topic", "protected": False, "protection": {
    "enabled": False,
    "required_status_checks": {"checks": [], "contexts": [], "enforcement_level": "off"}}}


#: LIVE — `cli/cli@trunk`, read as a non-admin: what classic protection shows to everybody.
BRANCH_UNDER_CLASSIC_PROTECTION = {"name": "trunk", "protected": True, "protection": {
    "enabled": True,
    "required_status_checks": {
        "checks": [{"app_id": None, "context": "build (macos-latest)"},
                   {"app_id": None, "context": "build (ubuntu-latest)"}],
        "contexts": ["build (macos-latest)", "build (ubuntu-latest)"],
        "enforcement_level": "non_admins"}}}


#: DOCUMENTED — the example GitHub's REST description gives for a readable protection, its lists
#: of users, teams and apps trimmed, and `required_signatures` added as its schema spells it.
PROTECTION = {
    "url": "https://api.github.com/repos/octocat/Hello-World/branches/master/protection",
    "required_status_checks": {
        "contexts": ["continuous-integration/travis-ci"],
        "enforcement_level": "non_admins"},
    "enforce_admins": {"enabled": True},
    "required_pull_request_reviews": {
        "dismiss_stale_reviews": True, "require_code_owner_reviews": True,
        "required_approving_review_count": 2, "require_last_push_approval": True},
    "required_linear_history": {"enabled": True},
    "allow_force_pushes": {"enabled": True},
    "allow_deletions": {"enabled": True},
    "required_conversation_resolution": {"enabled": True},
    "required_signatures": {"enabled": True},
    "lock_branch": {"enabled": False},
    "allow_fork_syncing": {"enabled": True},
}


def _answer(body, *, returncode=0, stderr=""):
    return SimpleNamespace(returncode=returncode, stderr=stderr,
                           stdout=body if isinstance(body, str) else json.dumps(body))


def _refusal(message: str, status: int):
    """What `gh api` hands back for an HTTP error: the JSON body on stdout, the sentence on
    stderr, exit status 1. LIVE for the two 404s; the 403s are the documented messages."""
    return _answer({"message": message, "documentation_url": DOCS, "status": str(status)},
                   returncode=1, stderr=f"gh: {message} (HTTP {status})")


NOT_FOUND = _refusal("Not Found", 404)                                    # live: a non-admin


NOT_PROTECTED = _refusal("Branch not protected", 404)                     # live: an admin


FINE_GRAINED = _refusal("Resource not accessible by personal access token", 403)   # documented
