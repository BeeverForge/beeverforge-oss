Platform actions this change relies on, and how each failure is handled:

- Forge: list the pull request's checks (`gh pr checks --json name,bucket,state,link,workflow,description`). New field: `description`, which carries the status's words ("Inconclusive"). An unreadable answer raises, as before; the watch treats it as pending and says so.
- Forge: list the pull request's comments and head (`gh pr view --json headRefOid,comments`), read as in part (a). A comment that names an older head is now WAITED for (45 minutes, restarted when the head moves) after a CI repair; an unreadable forge, a missing comment, a deleted one or a stranger's still ask a person with the cause.
- Forge: dispatch the declared review workflow (`gh workflow run <rerun_workflow> --repo <repo> -f <rerun_input>=<n>`), or the forge's own `rerun_failed` when none is declared. Once per head the watch is on; one attempt, never retried into a second dispatch. A refusal (403 for an App without `Actions: write`, a workflow without `workflow_dispatch`, a pull request number that is not one) is handed to the person asked, in the forge's words, and the check is not waited on. An exception in the activity is the same answer.
- Forge: push the repair branch (`repair_ci`, unchanged).
- Tracker: comment on the card with the tech lead's take (unchanged action). Its brief now says the findings are in the declared comment, and a `skip` recommendation for a declared check is replaced, in code, by the option marked recommended.
- Worker: read the project's manifest from its synced checkout (`_forge_reading_declared_checks`, unchanged); an unreadable manifest reads the checks as before.

Upgrade: no state is migrated. New fields default empty (`CiDecision.declared`, `CiDecision.head`, `CoordinatorItem.declared_checks`, `CheckDecl.inconclusive`, `CheckDecl.rerun_workflow`). The new wait and re-run branches are behind `workflow.patched("a-review-check-is-waited-for-and-re-run")`, evaluated only where a decision is `stale-findings` after a repair or `inconclusive`. Replayed: a history recorded on main with an `adjust` spent on review findings.

Counting: the repairs were already counted by the loop's `attempts` against `_CI_REPAIR_MAX`; this change adds the test that two of them leave `adjust_passes` whole and shows the first lines of the findings in the park note when the budget is spent.
