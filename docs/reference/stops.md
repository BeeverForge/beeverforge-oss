# What a stopped job stopped on

A job that stops says so in a sentence for people, and beside it as data: a code of the registry
below, its cause, and what was already tried. The code is what is counted and what the tech lead
goes by; the sentence is never read back to find out what happened.

Where it is read:

- a stopped job's `action.stop` (the jobs of the API, and what the tech lead is handed): the code,
  what the table says of it, `data` (the check, the file, the criterion, the commit, the run, as the
  kind has them) and `tried` (`{what: how many}`);
- `factory.waiting` of [the health answer](health.md) and the list of what holds the product's work
  (`product_blockers`): `stops`, `{code: how many}`;
- the card's record, on its `parked` row (`facts.stop`).

A job that stopped before this version has no code: it is counted as `no-code`, and read by its words
as it always was.

**acts first**: who acts on it once what the factory may try by itself is over (`factory`,
`tech_lead`, `person`: somebody of the product, `operators`). **may be tried**: what the factory does
before that: `nothing`, `once` (the same run, ten minutes later), `once_from_the_work` (only where it
goes on from what was written), `wait_and_again`, `until_it_passes`, or `by_its_cause` (what the tool
that failed said: a service that did not answer is tried for six hours, a refused permission is not).
**the place**: what becomes of the job's place in the lane. **goes on by**: what makes the job go on.

| code | what happened | acts first | may be tried | the place | goes on by |
|---|---|---|---|---|---|
| `not-checked` | the card reached its job without the check made at the door | `factory` | `nothing` | `ended` | `by_itself` |
| `not-ready` | the check at the start found that the card cannot start | `person` | `nothing` | `ended` | `refine` |
| `waits-for-a-card` | the card waits for a card not delivered yet | `factory` | `nothing` | `ended` | `by_itself` |
| `waits-undecided` | nobody could decide what the card waits for | `tech_lead` | `nothing` | `ended` | `by_itself` |
| `asked-first` | a question was asked before the work starts | `person` | `nothing` | `ended` | `answer` |
| `not-sized` | the card could not be sized as it is written | `person` | `nothing` | `ended` | `refine` |
| `split-failed` | the card is too large, and splitting it by itself failed | `tech_lead` | `nothing` | `ended` | `refine` |
| `required-gate-missing` | the project runs no validation of a kind the floor requires | `operators` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `profile-unread` | the profile the manifest names does not resolve | `operators` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `profile-gate-missing` | the project's profile asks for a gate that nothing defines | `operators` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `prompt-budget-unread` | the deployment's prompt budget is not a number | `operators` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `open-change-unread` | the forge did not say whether the card has an open pull request | `operators` | `by_its_cause` | `kept_until_somebody_is_asked` | `resume` |
| `not-a-spec` | the card does not read as something that can be built | `person` | `nothing` | `ended` | `refine` |
| `branch-held` | the card's branch is checked out in another working tree | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `box-host-silent` | the host that starts the box did not answer in time | `operators` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `workspace-unprepared` | the project's setup commands failed | `operators` | `by_its_cause` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `delivery-undecided` | what the card delivers could not be decided: the product's context repository could not be read | `operators` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `workspace-unread` | git could not be asked about the workspace | `operators` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `planner-broke-the-workspace` | the workspace could not be read after the planner's pass | `operators` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `planner-wrote` | the planner wrote to the workspace it may only read | `operators` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `planner-over-time` | the planner was ended at its time limit | `operators` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `planner-gave-no-option` | the planner was blocked and proposed no way on | `person` | `nothing` | `ended` | `refine` |
| `too-large` | the card is more than one change | `person` | `nothing` | `ended` | `refine` |
| `decision-needed` | the work needs a decision, and the options are given | `person` | `nothing` | `given_up` | `answer` |
| `usage-limit` | the model's usage limit was reached | `factory` | `until_it_passes` | `kept` | `by_itself` |
| `limit-outlasted` | the usage limit did not clear while it was waited for | `operators` | `nothing` | `given_up` | `resume` |
| `agent-refused` | the model's service refused the factory's credential | `operators` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `agent-stopped` | the agent stopped before it finished | `tech_lead` | `by_its_cause` | `kept_until_somebody_is_asked` | `resume` |
| `agent-still-running` | a pass returned, and what it had started could not be ended | `operators` | `nothing` | `given_up` | `mend_then_resume` |
| `effort-spent` | the card used all the turns it may | `tech_lead` | `nothing` | `given_up` | `mend_then_resume` |
| `cost-ceiling` | the card reached the most it may cost | `tech_lead` | `nothing` | `given_up` | `mend_then_resume` |
| `nothing-changed` | the run changed nothing, and gave no reason | `person` | `nothing` | `ended` | `refine` |
| `material-missing` | the builder said what the card does not give it | `person` | `nothing` | `ended` | `refine` |
| `product-documents-unread` | the run was not lent the product's documents, so nobody can tell whether the card lacks anything | `operators` | `once` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `scope-too-wide` | the change is wider than the project lets one card be | `person` | `nothing` | `ended` | `refine` |
| `gates-red` | the project's gates are red after the repairs | `tech_lead` | `once_from_the_work` | `kept_until_somebody_is_asked` | `resume` |
| `gate-did-not-run` | a gate's command is missing where the gates run | `operators` | `by_its_cause` | `kept_until_somebody_is_asked` | `mend_then_resume` |
| `gate-out-of-time` | a gate reached its time without saying what it found, and a repair did not change that | `tech_lead` | `nothing` | `given_up` | `mend_then_resume` |
| `secret-on-the-forge` | a secret is in commits the forge already has | `operators` | `nothing` | `given_up` | `mend_then_resume` |
| `secret-in-the-commits` | a secret is in the commits, so they were not pushed | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `pass-broke-a-gate` | a pass that mended one thing turned a gate red | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `needs-a-workflow-change` | the card needs a pipeline file changed, which the factory may not push | `operators` | `nothing` | `given_up` | `mend_then_resume` |
| `review-unfinished` | the independent review judged nothing | `tech_lead` | `by_its_cause` | `kept_until_somebody_is_asked` | `resume` |
| `area-unknown` | nobody wrote what the code the change touches does | `person` | `once` | `kept_until_somebody_is_asked` | `answer` |
| `documents-not-carried` | the documents the card delivers are too many, too large or no prose | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `document-not-written` | a card that delivers a document wrote none | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `document-out-of-place` | a document was written where the product keeps none | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `documents-unproven` | nothing found that the documents meet every criterion | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `documents-unfiled` | the context repository did not take the documents | `operators` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `branch-moved` | the branch on the forge has commits this run did not start from | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `merge-set-by-somebody` | somebody set the pull request to merge by itself, so nothing is pushed to it | `person` | `once` | `kept_until_somebody_is_asked` | `the_pull_request` |
| `push-held-back` | nobody could tell that a push would not be merged unread | `tech_lead` | `by_its_cause` | `kept_until_somebody_is_asked` | `resume` |
| `rebase-failed` | the branch could not be brought onto its base | `tech_lead` | `by_its_cause` | `kept_until_somebody_is_asked` | `resume` |
| `conflict` | the change and its base changed the same lines | `tech_lead` | `once_from_the_work` | `kept_until_somebody_is_asked` | `the_pull_request` |
| `conflict-while-it-waited` | the base moved onto the lines of a pull request that waits | `tech_lead` | `by_its_cause` | `kept_until_somebody_is_asked` | `the_pull_request` |
| `red-on-the-new-base` | the gates turned red once the base came in | `tech_lead` | `once_from_the_work` | `kept_until_somebody_is_asked` | `resume` |
| `merge-refused` | the forge refused the merge | `tech_lead` | `by_its_cause` | `kept_until_somebody_is_asked` | `the_pull_request` |
| `checks-unread` | the pull request's checks could not be read | `operators` | `by_its_cause` | `kept_until_somebody_is_asked` | `resume` |
| `checks-red` | the pull request's checks are red after the repairs | `tech_lead` | `once_from_the_work` | `kept_until_somebody_is_asked` | `resume` |
| `check-no-pass-settles` | a check blocks the merge and no change to this code settles it | `person` | `nothing` | `given_up` | `the_pull_request` |
| `no-log-to-act-on` | a repair was asked for and no failing log was found | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `resume` |
| `no-comment-to-act-on` | a correction was asked for and no open comment was found | `person` | `once` | `kept_until_somebody_is_asked` | `the_pull_request` |
| `suppression-added` | a repair silenced a check instead of mending it | `tech_lead` | `once_from_the_work` | `kept_until_somebody_is_asked` | `the_pull_request` |
| `checks-weakened` | a repair loosened what checks the change | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `the_pull_request` |
| `correction-red` | the correction somebody asked for fails the gates | `tech_lead` | `once` | `kept_until_somebody_is_asked` | `the_pull_request` |
| `merge-held-by-a-check` | a check that only a person settles holds the merge, and it is asked | `person` | `nothing` | `given_up` | `answer` |
| `behind-its-base` | the base moves faster than the pull request lands | `tech_lead` | `nothing` | `given_up` | `answer` |
| `forge-will-not-merge` | the forge says the pull request cannot merge as it stands | `tech_lead` | `nothing` | `given_up` | `answer` |
| `not-merged-in-time` | nobody merged the pull request in its time | `person` | `nothing` | `given_up` | `the_pull_request` |
| `job-failed` | the job's own code raised, every retry spent | `tech_lead` | `by_its_cause` | `kept_until_somebody_is_asked` | `resume` |
| `box-failed` | the box raised before the job could end | `tech_lead` | `by_its_cause` | `kept_until_somebody_is_asked` | `resume` |
| `worker-lost` | the worker running the job went away twice in a row | `operators` | `nothing` | `given_up` | `mend_then_resume` |
| `pass-over-time` | the agent's pass was ended at its time limit | `tech_lead` | `nothing` | `given_up` | `resume` |
| `merge-unanswered` | the job's time ended while its pull request waited | `person` | `nothing` | `ended` | `the_pull_request` |
| `no-place-in-time` | the job's time ended while it waited for a place | `person` | `nothing` | `ended` | `queue_again` |
| `closed-outside` | somebody closed the pull request without merging it | `person` | `nothing` | `ended` | `queue_again` |
| `set-aside` | somebody set the card aside | `person` | `nothing` | `ended` | `queue_again` |
| `end-to-end-not-started` | the end-to-end run could not be started | `operators` | `by_its_cause` | `kept_until_somebody_is_asked` | `resume` |
| `end-to-end-unread` | the end-to-end run could not be read | `operators` | `by_its_cause` | `kept_until_somebody_is_asked` | `resume` |
| `end-to-end-late` | the end-to-end run did not end while it was watched | `tech_lead` | `wait_and_again` | `kept_until_somebody_is_asked` | `resume` |
| `end-to-end-red` | the end-to-end run is red | `tech_lead` | `once_from_the_work` | `kept_until_somebody_is_asked` | `resume` |
| `stage-unverified` | a stage did not verify after its deploy | `tech_lead` | `nothing` | `ended` | `queue_again` |
| `release-needs-approval` | the release waits to be approved | `person` | `nothing` | `given_up` | `approve` |
| `release-unanswered` | nobody approved the release in its time | `person` | `nothing` | `ended` | `approve` |
| `release-taken-back` | production did not verify, and the release was rolled back | `operators` | `nothing` | `ended` | `queue_again` |
