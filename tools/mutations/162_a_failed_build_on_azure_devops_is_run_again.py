"""A failed build on Azure DevOps is run again: only a blocking build policy whose latest run failed
is re-queued, by its evaluation id, and every refusal and every build left over is said.

THE CHECK: `AzureReposForge.rerun_failed` re-queues (`PATCH policy/evaluations/{id}`) the blocking,
build-kind policy evaluations whose status is red; a failed build with no evaluation id is `left`, a
refusal by the service is raised in its words after every build was asked, and the row declares the
capability the merge watch asks for.
"""

TEST = "tests/test_a_failed_build_on_azure_devops_is_run_again_before_the_card_parks.py"
ADO = "beeverforge/adapters/forge/azure_devops.py"

MUTATIONS = [
    ("an optional policy is re-queued too", ADO,
     "            if _policy_blocks(ev) and _policy_kind(ev) == \"code\"\n"
     "            and _POLICY_BUCKET.get(",
     "            if _policy_kind(ev) == \"code\"\n"
     "            and _POLICY_BUCKET.get("),
    ("a policy that is not a build is re-queued too", ADO,
     "            if _policy_blocks(ev) and _policy_kind(ev) == \"code\"\n",
     "            if _policy_blocks(ev)\n"),
    ("a running or green build is re-queued too", ADO,
     "pending\") == \"fail\"]\n",
     "pending\") != \"\"]\n"),
    ("a build whose log was not read is re-queued too", ADO,
     "        keep = set(named[:_BUILD_LOGS_READ])\n", "        keep = set(named)\n"),
    ("a refusal is swallowed", ADO,
     "        if refusals:\n            done = ",
     "        if False:\n            done = "),
    ("an evaluation with no id is not reported in left", ADO,
     "                left.append(name)\n                continue\n            try:\n"
     "                answer = client.call(",
     "                continue\n            try:\n                answer = client.call("),
    ("the capability is not declared", ADO,
     "    def rerun_failed(self, *, pr: str) -> Reran:\n",
     "    def _rerun_failed_unused(self, *, pr: str) -> Reran:\n"),
]
