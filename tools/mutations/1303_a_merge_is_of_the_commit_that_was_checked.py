"""A merge is of the commit that was checked (#1303, ADR-0003) — proven by breaking it.

THE CLAIMS. The job's own merge names its commit where the forge can arm a merge of one (rows 1-2).
A commit named to the `merge` action reaches the forge under the seal of the answer (rows 3-6). Each
forge merges that commit or refuses (rows 7-11). And two readings the same work corrected: the log
of the step that failed on Azure DevOps (row 12), and a diff whose empty lines lost their space
(row 13).
"""

TEST = "tests/test_a_merge_is_of_the_commit_that_was_checked.py"
LOG = "tests/test_a_repair_log_excerpt_carries_the_error.py"
LOOSENED = "tests/test_a_change_that_loosens_the_projects_checks_goes_to_a_person.py"

MACHINE = "beeverforge/orchestrator/machine.py"
GITHUB = "beeverforge/adapters/forge/github.py"
LOCAL = "beeverforge/adapters/forge/local.py"
AZURE = "beeverforge/adapters/forge/azure_devops.py"
VIEW = "beeverforge/runtime/temporal/view.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ACT = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("the job's merge names no commit", MACHINE,
     "            self.forge.merge_pr(pr=pr, **({\"head\": head} if head else {}))\n",
     "            self.forge.merge_pr(pr=pr)\n"),

    ("a commit is named to a forge that cannot arm it", MACHINE,
     "self._head(ws) if getattr(self.forge, \"arms_a_named_head\", False) else \"\"\n",
     "self._head(ws)\n"),

    ("the commit is not sent with the answer", VIEW,
     "    checked = [head] if head else []\n", "    checked = []\n"),

    ("the commit is sent outside the seal", VIEW,
     "handle.id, answer, instruction, by, *checked)\n", "handle.id, answer, instruction, by)\n"),

    ("the job does not ask that the commit be sealed", WORKFLOW,
     "gate.get(\"by\") or \"\", *([gate[\"head\"]] if gate.get(\"head\") else [])],\n",
     "gate.get(\"by\") or \"\"],\n"),

    ("the activity drops the commit", ACT,
     "            forge.merge_pr(pr=inp.pr_url, **({\"head\": inp.head} if inp.head else {}))\n"
     "            return \"\"",
     "            forge.merge_pr(pr=inp.pr_url)\n"
     "            return \"\""),

    ("GitHub is not told the commit", GITHUB,
     "        pinned = [\"--match-head-commit\", head] if head else []\n", "        pinned = []\n"),

    ("a push GitHub does not show yet is a refusal", GITHUB,
     "        for wait in (*(self._THE_PUSH_SHOWS if head else ()), None):\n",
     "        for wait in (None,):\n"),

    ("a merge GitHub refuses for another reason is asked again", GITHUB,
     "            if wait is None or self.pr_head_sha(pr=pr) == head:\n",
     "            if wait is None:\n"),

    ("the local forge takes a short name for the commit", LOCAL,
     "        if checked and self._sha(head, where) != checked:",
     "        if checked and not self._sha(head, where).startswith(checked):"),

    ("Azure DevOps arms the merge of a named commit", AZURE,
     "        if head:\n            client.call(\"PATCH\", path, body={\n",
     "        if False:\n            client.call(\"PATCH\", path, body={\n"),

    ("the job's whole log is read beside its failed step's", AZURE,
     "    return [r for r in failed if str(r.get(\"type\") or \"\").lower() == \"task\"] or failed\n",
     "    return failed\n", LOG),

    ("an empty line of a diff raises again", "beeverforge/policy/loosened.py",
     "if raw and raw[0] in \"+- \" else", "if raw[:1] in \"+- \" else", LOOSENED),
]
