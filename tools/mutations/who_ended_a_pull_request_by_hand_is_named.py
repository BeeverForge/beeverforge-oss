"""Who completed, abandoned or closed a pull request by hand is named, as its forge records it.

THE CHECK: Azure Repos reads `closedBy` again in the pull request's own repository when the
project-wide read names nobody, then the auto-complete's account for a completion; GitHub names the
actor of the last `closed` event of a pull request closed without merging.
"""

TEST = "tests/test_who_ended_a_pull_request_by_hand_is_named.py"
ADO = "beeverforge/adapters/forge/azure_devops.py"
GITHUB = "beeverforge/adapters/forge/github.py"

MUTATIONS = [
    ("the pull request is never read in its own repository", ADO,
     "            full = self._pr_in_its_repository(pr, data)\n",
     "            full = {}\n"),
    ("an auto-complete names an abandonment", ADO,
     "        if not who and status == \"completed\":\n",
     "        if not who:\n"),
    ("a read that names nobody is silent", ADO,
     "            log.warning(\"BEEVERFORGE_PR_ENDED_BY_UNNAMED pr=%s status=%s — no read of it "
     "named an \"\n",
     "            log.debug(\"BEEVERFORGE_PR_ENDED_BY_UNNAMED pr=%s status=%s — no read of it "
     "named an \"\n"),
    ("a close without a merge names nobody on GitHub", GITHUB,
     "        return merged or self._closed_by(pr)\n",
     "        return merged\n"),
    ("the first close is named, not the last", GITHUB,
     "        return str(((closed[-1].get(\"actor\") or {}) if closed else {}).get(\"login\") "
     "or \"\")\n",
     "        return str(((closed[0].get(\"actor\") or {}) if closed else {}).get(\"login\") "
     "or \"\")\n"),
]
