# The fixed bounds: what is cut, what stops, and who is told

BeeverForge holds numbers that cut a text, shorten a list, refuse what is too long, or end a wait or
a retry. Each was chosen while the code around it was written. This page lists them, so that "why
did it stop there?" and "where did the rest go?" have an answer, and so that the ones that still cut
in silence can be found and mended one by one.

**This page claims no measurement.** It says what each bound is, not that its value is right. Where
a replay or a run chose a value, the comment beside the constant says so. The ones that most need
one are listed under [Defaults that still need a measurement](#defaults-that-still-need-a-measurement).

## How to read it

Each row is a constant of the package: `file::NAME`, under `beeverforge/`. The comment beside the
constant says more than the row does. **Value** is written as the code writes it.

**Told** says who learns that the bound was reached:

| word | meaning |
|---|---|
| `said` | whoever reads the result is told: a mark where the text was cut, a count, a sentence |
| `refused` | nothing is cut: the act is refused in words, with the bound or the reason |
| `logged` | only the process's log says it |
| `silent` | nothing says it |
| `harmless` | nothing says it, and nothing is taken for whole that is not: a label, a key, or a whole one click away. The row says which |

**Set by** names the setting, when there is one. A bound with none is changed only in the code.

## What is not here

- **How often, and for how long something is reused**: the pace of a poll, the life of a cache, a
  heartbeat. They delay work; they do not cut it.
- **The time limit of one command**, written where the command is run (`timeout=60`). Reaching one
  raises an error that names the command and the limit.
- **Short cuts of a line**: an error or a title cut to 300 characters or fewer where a sentence
  quotes it. There are about 1,380, 61% of them in log lines.
- The constants under [Named cuts that are not bounds of content](#named-cuts-that-are-not-bounds-of-content).

## How the page stays true

By whoever changes a bound: a change of a default is a change of this page too, with the reason or
the measurement beside the constant. A bound added since may not have its row yet: the constants are
the truth. How long a gate, the setup or the test listing may take is a setting of the project
(`timeouts:` in `.beeverforge/project.yaml`), so it has no row.

## What a builder, a reviewer and the sizer read

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `orchestrator/context.py::DEFAULT_PROMPT_BUDGET` | `160000` | a pass's whole prompt, in bytes | documents are left out, each named in the prompt | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `orchestrator/context.py::_MAX_DOC_CHARS` | `8000` | one declared document in a prompt | its end is cut; the builder's brief names the cut, and a review's copy ends in a mark that does | `said` | — |
| `orchestrator/size_rule.py::_MAX_RULE_CHARS` | `20000` | the project's size rule in a prompt | its end is cut, with a mark that says how much was left out | `said` | — |
| `adapters/agent/base.py::SAID_SINCE_MAX_CHARS` | `8000` | instructions people left on the card since the last run, each counted at no more than `SAID_ONE_MAX_CHARS` | the oldest are left out, counted | `said` | — |
| `adapters/agent/base.py::SAID_CONTEXT_MAX_CHARS` | `4000` | remarks on the card that instruct nobody, each counted at no more than `SAID_ONE_MAX_CHARS` | the oldest are left out, counted | `said` | — |
| `adapters/agent/base.py::SAID_ONE_MAX_CHARS` | within the prompt's budget (never less than `3000`, which is also the bound where no budget bounds the pass, or it could not be measured: logged `BEEVERFORGE_ROOM_UNREAD`) | one comment among those | handed whole while the brief stays within the prompt budget, an instruction before the documents that can be left out and a remark after them; at the budget its end is cut, with a mark | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `runtime/temporal/activities.py::SAID_ENV_MAX_CHARS` | `32000` | the same comments on their way to a remote box | remarks go first, then the oldest instructions; the box is told how many comments were left out. Which ones travel is decided with each at 8,000 characters at most; what that leaves of the bound goes to the longer ones, the newest instruction first. One that is cut carries the brief's own mark (`[… cut: kept N of M characters]`); the box's brief then cuts it only at the prompt budget, and its mark still counts the characters the person wrote | `said` | — |
| `runtime/temporal/activities.py::DECIDED_ENV_MAX` | `32000` | what the first decision read, on its way to a remote box | nothing is handed and the box decides again | `logged` | — |
| `adapters/agent/base.py::MAX_ARG_STRLEN` | `32 * 4096` | one argument of a Linux command line | the prompt travels another way; where it cannot, the comments on the card are cut to fit, none below the ceiling it has in any case (`SAID_ONE_MAX_CHARS`, `QUOTED`, `_COMMENT_BODY_CHARS`), and a prompt still too large is refused | `refused` | — |
| `adapters/agent/claude_code.py::REHEARSAL_MAX_TURNS` | `40` | the turns of a pre-flight pass | the pass ends | `said` | — |
| `adapters/agent/claude_code.py::_TOKEN_LAPS` | `3` | passes resumed on a fresh token | the pass ends as the token's expiry left it | `said` | — |
| `adapters/agent/claude_code.py::_START_TIMEOUT` | `25.0` | the wait for the CLI's first line | the probe ends with what it saw | `said` | — |
| `adapters/agent/claude_code.py::_MAX_SNAPSHOT_BYTES` | `256 * 1024 * 1024` | a kept session on disk | the session is not kept; the resumed run starts cold | `logged` | — |
| `adapters/reviewer/claude_code.py::_TIMEOUT` | `1200` | one review pass | the pass is killed and says it never ran | `said` | — |
| `orchestrator/a_persons_mend.py::NAMED` | `20` | commits a person made on the branch, in the brief | the older are counted | `said` | — |
| `orchestrator/a_persons_mend.py::READ` | `500` | commits read to find them | the count says "+" | `said` | — |
| `review/threads.py::MAX_CHARS` | within the prompt's budget, and one argument of a command line (`ARGV_PROMPT_CEILING`), once the rest of the prompt is counted (`12000` where no budget bounds the pass, or the rest could not be measured: logged `BEEVERFORGE_ROOM_UNREAD`) | review comments one pass carries, and the open review threads beside a log or a person's request | the project's documents give way to them as far as `12000` characters; the rest wait for the next pass, which the text says. Where `12000` is the bound, a request that leaves no room even to say so goes without the threads and the log says it (`BEEVERFORGE_REVIEW_THREADS_NOT_HANDED`) | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `review/threads.py::MAX_COMMENTS` | within the prompt's budget (`30` where no budget bounds the pass, or the rest could not be measured) | the same, as a count | as above | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `review/threads.py::MAX_ONE` | within the prompt's budget, shared by the comments (never less than `3000`, which is also the bound where no budget bounds the pass, or the rest could not be measured) | one review comment | its end is cut, with a mark | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `runtime/product_material.py::REQUIREMENT_INLINE_MAX` | within the prompt's budget (`12000` characters where no budget bounds the pass, or it could not be read: logged `BEEVERFORGE_ROOM_UNREAD`) | the requirement inside the brief | quoted whole while the brief, with the documents nothing may leave out, and what the run is asked on the card, whole, stays within the budget; the other documents give way to it. Above the budget, and where the prompt must travel as one argument of a command line that does not carry it, the brief names the file instead of quoting it | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `runtime/product_material.py::REVIEW_DOCUMENT_MAX` | `40000` | one cited document in a review (#1270) | its end is cut, and the prompt and the hold say so | `said` | `BEEVERFORGE_REVIEW_DOCUMENT_MAX` |
| `runtime/product_material.py::REVIEW_DOCUMENTS_MAX` | `240000` | all cited documents in a review (#1270) | the rest are named as not shown | `said` | `BEEVERFORGE_REVIEW_DOCUMENTS_MAX` |
| `runtime/product_material.py::FILE_MAX_BYTES` | `16 * 1024 * 1024` | one file of the context repository lent to a box | the file is not lent, and is named | `said` | — |
| `runtime/product_material.py::TOTAL_MAX_BYTES` | `256 * 1024 * 1024` | all the files lent | the rest are not lent; the first are named | `said` | — |
| `runtime/product_material.py::FILES_MAX` | `20000` | files listed in the context repository | a name with no path is not looked for | `logged` | — |
| `knowledge/render.py::_MAX_CHARS` | `8000` | the knowledge map in a prompt | modules are omitted, counted | `said` | — |
| `knowledge/render.py::_MAX_UNREAD_SUFFIXES` | `8` | kinds of unread file the map names | the rest are counted | `said` | — |
| `knowledge/render.py::_MAX_UNREADABLE_PATHS` | `5` | unreadable folders the map names | the rest are counted | `said` | — |
| `review/plan.py::_KEY` | `120` | a criterion's text when a check gives no number | a beginning two criteria share places neither by it: a check is then placed by its number or whole text, else the criterion is not judged | `said` | — |
| `review/verdict.py::_UNKNOWN_WHY` | `300` | why a criterion could not be judged, on the gate | its end is cut, with a mark | `said` | — |
| `review/verdict.py::_CRITERIA_SHOWN` | `2` | unmet criteria a gate names | the rest are counted | `said` | — |

## What a build's end and its repair read

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `adapters/agent/base.py::FAILURES_MAX_CHARS` | `12000` | what a repair pass must fix, on codex, kimi and opencode; not the review comments and threads the prompt's budget bounded already (`review/threads.py`) | a log is cut around its `##[error]` lines, anything else in its middle, with a mark | `said` | — |
| `contracts/project.py::ADJUST_PASSES` | `2` | passes a change may be sent back for at the merge gate | the gate offers no other pass until a product admin grants one (`product_grant_pass`), and says so | `said` | `adjust_passes` of the project |
| `contracts/project.py::ADJUST_PASSES_CEILING` | `10` | the most that setting may ask for, and the most passes a card may have with its grants | a larger number is lowered to it; a grant past it is refused, with both numbers | `said` | — |
| `runtime/temporal/workflow.py::_CI_REPAIR_MAX` | `2` | repair passes on a red build | the job stops for a person, with the count | `said` | — |
| `runtime/temporal/workflow.py::_REBASE_MAX` | `6` | updates of a branch that fell behind | the job stops for a person | `said` | — |
| `runtime/temporal/workflow.py::_MAX_PAUSE_RESUMES` | `48` | resumes after a usage limit | the job is put on hold | `said` | — |
| `runtime/temporal/workflow.py::_MAX_SPLIT_RATE_WAITS` | `3` | waits for the forge's rate limit in a split | the split parks | `said` | — |
| `runtime/temporal/workflow.py::_FINDINGS_WAIT` | `timedelta(minutes=45)` | the wait for a declared review to speak of a head | a person is asked | `said` | — |
| `contracts/project.py::ADJUST_INSTRUCTION_CHARS` | `12000` | the words given to a card's next run, the person's own or the product role's for them (one more pass, a stopped card, a card not started); what is handed to the Tech Lead (a person's words, what the product role found, with a hand-over or a proposal); the reason of a corrected wait | every door (the conversation, the panel, the API, the command line) refuses a longer one, with both sizes; the workflow cuts at the same number | `refused` | — |
| `ops/modes.py::WHY_CHARS` | `300` | the reason of a grant of one more pass, and why a mode is changed | a longer one is refused | `refused` | — |
| `runtime/temporal/workflow.py::_FACTORY_PASS_CHARS` | `2000` | what the factory itself writes for a pass | its end is cut | `silent` | — |
| `runtime/temporal/workflow.py::_STOPPED_ON_CHARS` | `2000` | why a job stopped, as its next job is told | its end is cut | `silent` | — |
| `runtime/temporal/workflow.py::_TURNS_SAID` | `40` | times a job tells that its forge stopped answering | only the ending is told to the wait; the log goes on saying each look | `logged` | — |
| `runtime/temporal/job_life.py::JOB_EXECUTION_CEILING_DAYS` | `21` | the life of one job | the engine ends the workflow | `said` | — |
| `runtime/temporal/activities.py::_DESCRIPTION_DIFF_CHARS` | `600000` | the diff read to say what a change loosens | the diff says it was cut | `said` | — |
| `runtime/temporal/activities.py::_FORGE_ANSWERS_WITHIN` | `45.0` | one look at a pull request's state | the look ends as "did not answer" | `said` | — |
| `adapters/forge/github.py::_RUNS_READ` | `2` | failing runs a CI repair reads a log from | the rest are named, not read | `said` | — |
| `adapters/forge/azure_devops.py::_BUILD_LOGS_READ` | `2` | the same on Azure DevOps | the rest are named, not read | `said` | — |
| `adapters/forge/base.py::LOG_LINES_READ` | `600` | the last lines of a failed run's log | earlier lines are not looked at; a deploy's excerpt says how many of the lines read it shows | `said` | — |
| `adapters/forge/base.py::RAW_LOG_CHARS` | `60000` | the same log in characters | its start is dropped; the excerpt says it is a choice from the lines read | `said` | — |
| `adapters/forge/base.py::EXCERPT_CHARS` | `1500` | a failed run's log on the card | only its telling lines are kept, and a last line says how many of how many | `said` | — |
| `adapters/forge/base.py::CONTEXT_BEFORE` | `40` | lines kept before each error | the excerpt says how it was cut | `said` | — |
| `adapters/forge/github.py::ARTEFACT_BYTES` | `20 * 1024 * 1024` | an artefact opened to list its names | it is named as not read | `said` | — |
| `adapters/forge/azure_devops.py::_FILES_READ` | `2000` | files of a commit's diff | which files changed is not said | `logged` | — |
| `runtime/failure_evidence.py::MOST_LINES` | `12` | the telling lines of a log | middle errors go, the first and last stay; a deploy's excerpt says how many lines it shows, and a park note is a choice under the check's link | `said` | — |
| `runtime/failure_evidence.py::MOST_CHARS` | `1500` | the same in characters | the last lines go; said as above | `said` | — |
| `runtime/failure_evidence.py::LINE_CHARS` | `240` | one such line | its middle is replaced by `[...]`: both ends stay, where a cause is named | `said` | — |
| `runtime/ci_park.py::MOST_CHECKS` | `3` | failing checks a park note shows | the rest are counted | `said` | — |
| `runtime/ci_park.py::ERROR_LINES` | `12` | error lines of one check in it | as `telling_lines` cuts; the note's lines are a choice from the log, under the check's name and link | `harmless` | — |
| `runtime/ci_park.py::EXCERPT_LINES` | `4` | last lines shown when none is an error | earlier ones go; the note's lines are a choice from the log, under the check's name and link | `harmless` | — |
| `runtime/ci_park.py::_LOG_CHARS` | `6000` | the log those lines are chosen from | cut around its errors; the note's lines are a choice from the log, under the check's name and link | `harmless` | — |
| `runtime/ci_park.py::FINDINGS_LINES` | `6` | first lines of a review's findings in the note | the rest are counted in a last line | `said` | — |
| `runtime/ci_park.py::_FINDINGS_LINE_CHARS` | `200` | one such line | its end is cut, with a mark | `said` | — |
| `contracts/checks.py::MOST_KEPT` | `6` | failing checks a decision carries | the rest are not kept; the park note names and counts them | `said` | — |
| `contracts/checks.py::MOST_EVIDENCE_CHARS` | `4096` | one check's evidence in the history | its telling lines stay, with the size left out | `said` | — |
| `contracts/checks.py::REASONS_SAID` | `3` | different reasons one sentence quotes for its failed checks | every check is still named; the panel's read has the reason of each | `harmless` | — |
| `contracts/checks.py::MOST_FINDINGS_CHARS` | `16000` | a declared review's findings in a repair | the same cut | `said` | — |
| `contracts/run.py::FAILURE_MAX` | `6000` | a failure's whole text in a result | its start is dropped, and the text begins with `…`; the job's detail says it as `failure_cut` | `said` | — |
| `adapters/sandbox/container.py::SAID_MAX` | `4000` | docker's or git's own words in the error of a box | their start is dropped, and what is left begins with `…[its start was dropped]`; the job's detail says it as `failure_cut` | `said` | — |
| `adapters/sandbox/container.py::REMOVE_PROGRESS_LIMIT` | `600.0` | the wait for a box the daemon answers is "already in progress" of being removed | the wait ends with `DaemonTimedOut`, naming the box and `docker rm -f`: a job that finds the box as it starts is refused, with no `docker run`; a job that removes its own box at its end keeps its result and says that the box is still on the host | `refused` | — |
| `contracts/handover.py::NAMES_PER_CRITERION` | `3` | tests the builder names per criterion | the fourth and later are dropped; three tests are proof enough, and the change holds the others | `harmless` | — |
| `contracts/handover.py::NAME_MAX` | `4096` | one test's name | the name is cut; no path a repository is checked out with is this long | `harmless` | — |
| `contracts/run.py::CRITERIA_KEPT` | `200` | criteria whose proof a result keeps | the rest are one more criterion nobody proved, for a person | `said` | — |
| `contracts/run.py::CRITERION_KEPT` | `300` | one criterion's text in a result | its end is cut; it is kept to match the review's check, and the card holds the whole | `harmless` | — |
| `contracts/run.py::CHANGED_PATHS_MAX` | `300` | changed paths a result carries | the rest are dropped; the true count is beside them | `said` | — |
| `contracts/run.py::CHANGED_PATH_MAX` | `300` | one changed path | the path is dropped, not cut; the change's true count travels beside the list | `said` | — |
| `contracts/run.py::SETUP_REPAIR_FILES` | `20` | files a setup repair's record names | the rest are counted | `said` | — |
| `contracts/run.py::AGENT_ACCOUNT_MAX` | `2000` | the builder's words in the pull request | cut, with both sizes | `said` | — |
| `contracts/run.py::AGENT_PASS_WORDS_MAX` | `200` | one later pass's words there | cut, with a mark | `said` | — |
| `contracts/run.py::AGENT_PASSES_SHOWN` | `10` | later passes listed there | the older are counted | `said` | — |
| `contracts/run.py::PR_NOTES_MAX` | `4000` | the notes' block there | cut, with a mark | `said` | — |
| `contracts/refinement.py::NEEDED_MAX` | `600` | what a builder says it needs | cut, with a mark | `said` | — |
| `contracts/refinement.py::UNBLOCKS_MAX` | `600` | what would unblock it | cut, with a mark | `said` | — |
| `contracts/refinement.py::LOOKED_MAX` | `8` | places it says it looked | the rest are dropped; they only support what is asked for, which is kept | `harmless` | — |
| `contracts/refinement.py::LOOKED_ITEM_MAX` | `200` | one such place | cut, with a mark | `said` | — |
| `orchestrator/machine.py::_GATES_NAMED` | `3` | failing gates a park note shows | the rest are counted | `said` | — |
| `orchestrator/machine.py::_GATE_TAIL_LINES` | `5` | lines of one gate in the note | earlier ones stay in the journal | `said` | — |
| `orchestrator/machine.py::_GATE_TAIL_CHARS` | `400` | the same in characters | as above | `said` | — |
| `orchestrator/machine.py::_GATE_LINE_CHARS` | `160` | one such line | its end is cut and it ends in `…` | `said` | — |
| `orchestrator/machine.py::OBJECTIVE_KEPT` | `400` | the objective in a pull request's description, on a forge that limits one | what is over gives way first, with a line saying that the card has all of it | `said` | — |
| `orchestrator/gate_evidence.py::COMMAND_SHOWN` | `160` | a check's command on its line of the pull request | its end is cut and it ends in `…` | `said` | — |
| `orchestrator/machine.py::FINDING_LIMIT` | `600` | the builder's last words when it gave no reason | cut, with a mark | `said` | — |
| `orchestrator/machine.py::_MAX_PATCHED_WORKFLOWS` | `50` | workflow files whose dropped diff is kept | later files are named without their diff | `said` | — |
| `orchestrator/machine.py::_MAX_PATCH_CHARS` | `30000` | that diff on the pull request | it is not quoted whole, and says so | `said` | — |
| `orchestrator/machine.py::_E2E_MAX_ERRORS` | `5` | failed reads of that run | the wait ends and says so | `said` | — |
| `orchestrator/base_red.py::RERUN_TIMEOUT` | `600` | a rerun of red tests on the base | the comparison is not made | `logged` | — |
| `orchestrator/base_red.py::_MAX_ABSENT` | `20` | tests the base may lack | the comparison is not made | `logged` | — |
| `orchestrator/base_red_hold.py::_MAX_TESTS` | `200` | red base tests a hold lists | the rest are dropped, and the hold's text says there may be more | `said` | — |
| `orchestrator/base_red_hold.py::_MAX_EARLIER` | `20` | cards parked before it | the rest are not listed, and the hold's text says so | `said` | — |
| `orchestrator/read_only_pass.py::SHOWN` | `20` | paths a read-only pass wrote | the rest are counted | `said` | — |
| `orchestrator/read_only_pass.py::_CARRIED` | `2000` | git's answer when the workspace is unreadable | its start is dropped | `logged` | — |
| `orchestrator/read_only_pass.py::TIMEOUT_S` | `300` | that question to the box | the answer is "unreadable" | `said` | — |
| `orchestrator/promotion.py::REACH_WINDOW_SECONDS` | `20 * 60` | the wait for a pending deploy | the stage counts as not reached | `said` | — |
| `orchestrator/risk.py::MAX_UNDECLARED_SHOWN` | `12` | undeclared paths on an assessment | the rest are counted | `said` | — |
| `orchestrator/dropped_reads.py::_DEPTH` | `8` | definitions followed to a value | the value is unknown, and nothing is claimed about it | `harmless` | — |
| `policy/census.py::MAX_SHOWN` | `12` | vanished tests named | the rest are counted | `said` | — |
| `policy/loosened.py::MAX_SAID` | `12` | loosened rules named | the rest are counted | `said` | — |
| `policy/protected.py::MAX_SHOWN` | `12` | protected paths named | the rest are counted | `said` | — |
| `runtime/later_deploy.py::RUNS_READ` | `20` | pipeline runs looked at for a merge | an older run that delivered it is not seen; the reason says how many were looked at | `said` | — |
| `runtime/later_deploy.py::RUNS_OPENED` | `5` | green runs opened for an artefact | the card stays undelivered, with what the newest lacks, which is the run that counts | `harmless` | — |
| `runtime/run_contents.py::ARTEFACTS_OPENED` | `20` | artefacts opened in a run | the rest are named as not looked in | `said` | — |
| `runtime/run_contents.py::WITHIN` | `60.0` | the same, in seconds | as above | `said` | — |
| `runtime/run_contents.py::NAMED_AT_MOST` | `8` | artefacts a sentence names | it ends in an ellipsis | `said` | — |
| `runtime/test_evidence.py::RUNS_OPENED` | `3` | runs opened for a card's test evidence | older runs are not opened, and the evidence counts them | `said` | — |
| `runtime/test_evidence.py::WITHIN` | `30.0` | one read of a run's results | the results are said as unread | `said` | — |
| `runtime/test_evidence.py::NAMED_AT_MOST` | `15` | tests one answer names | the rest are counted | `said` | — |

## Whether a card starts, waits or is split

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `runtime/rehearsal.py::STEPS_MAX` | `200` | steps read from a rehearsal's plan | a card with more criteria keeps one step for each; the steps left out are counted to the builder | `said` | — |
| `runtime/rehearsal.py::ITEMS_MAX` | `30` | files one step names | the rest are counted in a note of the plan | `said` | — |
| `runtime/rehearsal.py::MISSING_MAX` | `60` | things a rehearsal says are missing | the rest are counted in a note of the plan | `said` | — |
| `runtime/rehearsal.py::TEXT_MAX` | `600` | one text of a plan | cut, with a mark | `said` | — |
| `runtime/ready.py::TRIES` | `3` | doors that find the rehearsal unable to run | the operators are told | `said` | — |
| `runtime/ready.py::PROOFS_MAX` | `40` | proofs a comparison keeps | the rest are dropped; the counts are whole | `said` | — |
| `runtime/ready.py::PLANS_SHOWN` | `50` | comparisons a reader is shown | the newest are shown; the counters beside them count all | `harmless` | — |
| `runtime/ready.py::SPLIT_REFUSAL_MAX_CHARS` | `900` | a split's refusal sentence kept from the exception | its end is cut, with a mark | `said` | — |
| `runtime/ready.py::SPLIT_REFUSAL_SAID_MAX_CHARS` | `1200` | the same, as the door says it | its end is cut, with a mark | `said` | — |
| `runtime/endings.py::REASON_LIMIT` | `400` | why a card ended, on its record | its end is cut, with a mark within the bound | `said` | — |
| `runtime/endings.py::SAID_LIMIT` | `1200` | the same, as a person reads it | its end is cut, with a mark | `said` | — |
| `runtime/circles.py::FOLLOWED` | `60` | cards followed to find a circle of waits | the start is refused as unknown | `said` | — |
| `runtime/predecessors.py::SPLIT_DEPTH` | `4` | splits followed under a card waited for | the card's own state decides | `logged` | — |
| `runtime/temporal/activities.py::_SPLIT_WAIT_DEPTH` | `4` | the same, in the scan | the card's own state decides | `logged` | — |
| `runtime/temporal/activities.py::_REFS_LOOKED_UP` | `8` | cards a card's text names, looked up | the rest are named to the sizer as not looked up, and one the card needs first is decided as a wait, which holds it in either door mode | `said` | — |
| `runtime/temporal/activities.py::_WORDS_READ` | `30` | waits said in words, judged at once | the rest are not judged: they stay as words, which hold the card and are said on it | `said` | — |
| `runtime/temporal/activities.py::JUDGE_TRIES` | `3` | tries to decide what a card waits for | a person is asked | `said` | — |
| `runtime/temporal/activities.py::_MAX_RESIZE_CHILDREN` | `3` | cards a second split may make | the card is held for a person | `said` | — |
| `runtime/temporal/activities.py::UNREAD_LOOKS_SAID` | `4` | scans a predecessor may be unreadable | the waiting card is told | `said` | — |
| `runtime/waits.py::CARDS_SHOWN` | `40` | cards a judge is shown | the rest are counted | `said` | — |
| `runtime/waits.py::SENTENCE_LIMIT` | `300` | the sentence a wait was decided on | its end is cut, with a mark | `said` | — |
| `runtime/escapes.py::ROWS_SHOWN` | `20` | escapes the floor shows | the count is whole | `said` | — |
| `techlead/watch.py::HELD_NAMED` | `10` | held cards a finding names | the rest are counted | `said` | — |

## What the Tech Lead reads and answers

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `techlead/comments.py::QUOTED` | within the prompt's budget (never less than `1500`, which is also the bound for a comment begun before this rule, where no budget bounds the pass, or it could not be measured: logged `BEEVERFORGE_ROOM_UNREAD`) | a person's comment as the Tech Lead reads it | handed whole while the prompt stays within its budget; at the budget its end is cut, with a mark, and the reply is asked to say so | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `techlead/comments.py::MAX_ATTEMPTS` | `4` | tries of one comment | it is given up, on the card and to the operators | `said` | — |
| `techlead/comments.py::LOOKBACK` | `timedelta(days=3)` | how old a comment may be | an older one is not answered; the operators are told, with its card | `said` | — |
| `techlead/conversation.py::_TICKET_READ_CAP` | `30` | cards one answer reads | the rest render as unreadable | `said` | — |
| `techlead/conversation.py::_COMMENT_READ_CAP` | `8` | parked cards whose comments it reads | the rest render as unreadable | `said` | — |
| `techlead/conversation.py::_COMMENTS_PER_TICKET` | `3` | comments of each | the prompt says how many | `said` | — |
| `techlead/conversation.py::_COMMENT_BODY_CHARS` | within the prompt's budget, shared by the comments shown (never less than `400`, which is also the bound for a question begun before this rule, where no budget bounds the pass, or it could not be measured: logged `BEEVERFORGE_ROOM_UNREAD`) | one comment there | handed whole while the prompt stays within its budget; at the budget its end is cut, with a mark | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `techlead/conversation.py::_VERDICT_READ_CAP` | `8` | jobs asked what their review found | the rest are not asked | `logged` | — |
| `techlead/conversation.py::_DIFF_CHARS` | `60000` | a change's diff in an answer | the diff says it was cut | `said` | — |
| `techlead/diagnosis.py::_COMMENTS_READ` | `4` | comments a diagnosis reads | the prompt says how many | `said` | — |
| `techlead/sight.py::QUEUE_CAP` | `40` | queued cards read one by one | the rest are read as the board last held them: every card is still read | `harmless` | — |
| `techlead/sight.py::CHECKED_FROM_THE_TRACKER` | `40` | backlog cards read one by one | as above | `harmless` | — |
| `techlead/memory.py::REMEMBER_LAST` | `200` | past episodes a remedy is judged by | older ones are not read: a remedy is judged by its recent record, by design | `harmless` | — |
| `techlead/memory.py::_SIGNATURE_CHARS` | `120` | the text that tells two failures apart | two that begin alike are one; it is a key, and the failure's own text is kept whole elsewhere | `harmless` | — |
| `techlead/memory.py::GIVE_UP_AFTER` | `2` | failures of one remedy | it is offered no more, and the escalation says how often it failed | `said` | — |
| `techlead/classify.py::TRY_FOR_SECONDS` | `6 * 3600` | how long something passing is retried | the operators are told | `said` | — |
| `runtime/temporal/card_comments.py::ANSWER_LIMIT` | `timedelta(minutes=10)` | one answer to a comment | the try fails and is made again | `said` | — |
| `runtime/temporal/card_comments.py::ROOM_TRIES` | `120` | waits for room on a busy worker | the comment is given up, and says so | `said` | — |
| `runtime/temporal/card_comments.py::ROOM_LIMIT` | `timedelta(hours=6)` | the same, in hours | as above | `said` | — |
| `runtime/temporal/card_comments.py::LOOKED_FOR` | `timedelta(hours=48)` | how long a pass a person authorised is watched | the last look says so on the card | `said` | — |
| `runtime/temporal/card_tests.py::WATCHED` | `timedelta(minutes=90)` | how long a card's test run is watched | the card is told what was seen by then | `said` | — |
| `lifecycle/story.py::TOLD_AT_MOST` | `400` | cards whose story the role reads | the older are counted | `said` | — |
| `memory/store.py::READ_LAST` | `500` | ledger rows a question is answered from | older rows are not read | `logged` | — |
| `memory/messages.py::READ_LAST` | `500` | panel messages read | older ones are not shown | `logged` | — |
| `ops/notice.py::PER_DAY` | `20` | notices of one project in a day | the rest are in the log alone | `logged` | — |
| `ops/notice.py::SEEN_CHARS` | `1200` | what the role saw, in a notice | its end is cut, with a mark (the Tech Lead's own words are handed whole) | `said` | — |
| `ops/notice.py::WORDS_CHARS` | `1200` | the person's words in it | its end is cut, with a mark | `said` | — |

## Knowledge, onboarding and reading a repository

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `knowledge/gather.py::MAX_FILES_PER_TOUCH` | `200` | files a declared folder expands to | the rest are not judged | `logged` | — |
| `knowledge/gate.py::MAX_NAMED` | `6` | paths a question names | the rest are counted | `said` | — |
| `knowledge/gate.py::MAX_LINES` | `24` | file lines in a pull request's body | the rest are counted | `said` | — |
| `knowledge/judged.py::NAMED` | `5` | files a sentence names | the rest are counted | `said` | — |
| `knowledge/generator.py::_PURPOSE_MAX` | `200` | a module's purpose on the map | its end is cut: a label on the map, and the module's own file holds the whole | `harmless` | — |
| `knowledge/generator.py::_MAX_KEY_FILES` | `40` | a module's files on the map | the rest are dropped: a pointer to where to look, and the folder holds them all | `harmless` | — |
| `knowledge/inventory.py::READ_CEILING` | `1000000` | one file read to be classified | it is classified by its name, and not searched for secrets | `logged` | — |
| `knowledge/ask.py::MAX_DOCUMENTS` | `200` | documents read for a passage | the rest are not read | `logged` | — |
| `knowledge/ask.py::MAX_DOCUMENT_BYTES` | `200000` | one such document | the rest is not read | `logged` | — |
| `knowledge/ask.py::QUESTIONS_PER_REQUIREMENT` | `2` | rounds with the product role per question | a person is asked | `said` | — |
| `knowledge/requests.py::KEEP` | `2048` | requests the inbox keeps | the oldest go: how many old entries a store keeps | `harmless` | — |
| `knowledge/rounds.py::ROUND_CEILING` | `timedelta(minutes=35)` | one refresh | it ends, and the next continues | `said` | — |
| `knowledge/rounds.py::PASS_SECONDS` | `10 * 60` | one authoring pass in it | the pass is killed and its module waits | `said` | — |
| `knowledge/system/deployments.py::MAX_TF_BLOCKS` | `5000` | blocks of one Terraform file | the map says the rest were not read | `said` | — |
| `knowledge/system/interfaces.py::MAX_OPERATIONS` | `2000` | operations of one description | the rest are counted | `said` | — |
| `knowledge/system/interfaces.py::MAX_SERVICES` | `500` | services of one `.proto` file | the rest are not listed | `logged` | — |
| `knowledge/system/interfaces.py::MAX_REF_HOPS` | `3` | `$ref` hops followed | the map says it was not followed | `said` | — |
| `knowledge/system/tree.py::READ_CEILING` | `1000000` | one file the system layer reads | the map says it is too large | `said` | — |
| `knowledge/system/tree.py::MAX_FILES` | `100000` | files one walk lists | the map says the walk stopped | `said` | — |
| `onboarding/concepts.py::MAX_CONCEPT_BUDGET` | `50` | modules a pass writes a concept for | a larger number is lowered to it | `logged` | — |
| `onboarding/context.py::_MAX_MODULES` | `200` | modules of a survey | the survey says it is cut | `said` | — |
| `onboarding/context.py::_MAX_TERMS` | `60` | terms of a survey | the rarest fall off: a list of the commonest words, by design | `harmless` | — |
| `onboarding/context.py::_MAX_ENTRY_POINTS` | `60` | entry points of a survey | the survey says it is cut | `said` | — |
| `onboarding/context.py::_MAX_DOCS` | `200` | documents of a survey | the survey says it is cut | `said` | — |
| `onboarding/history.py::MAX_COMMITS` | `20000` | commits read | the history says it is cut | `said` | — |
| `onboarding/history.py::MAX_AUTHORS_PER_FILE` | `8` | authors kept per file | the true count is beside them | `said` | — |
| `onboarding/history.py::TIMEOUT_SECONDS` | `180` | the `git log` | the history is unavailable, and says why | `said` | — |
| `onboarding/firstrun.py::DEFAULT_TURN_CAP` | `25` | the turns of a first run | the pass ends | `said` | `--turn-cap` |
| `onboarding/firstrun.py::CAUSE_LIMIT` | `300` | an error's text on a stage | its middle is cut, with a mark | `said` | — |
| `onboarding/move_records.py::SCAN_FILES_MAX` | `5000` | files searched for citations of a moved record | a citation in a later file is not found; the plan says how many files were not searched | `said` | — |
| `onboarding/move_records.py::SCAN_FILE_MAX_BYTES` | `512000` | one such file | a citation past it is not found; the plan names the file | `said` | — |
| `onboarding/move_records.py::CITED_BY_NAMED` | `10` | citing files a line names | the rest are counted | `said` | — |
| `onboarding/records_card.py::NAMED_MAX` | `300` | files of one group on the card | the rest are counted | `said` | — |
| `onboarding/records_card.py::OPENS_NAMED` | `5` | files one test's line names | the rest are counted | `said` | — |
| `onboarding/starter.py::_MAX_FILES` | `200` | test files read to propose a test command | later files are not looked at: the command is a proposal, to be read and proven | `harmless` | — |
| `onboarding/starter.py::_MAX_BYTES` | `64 * 1024` | one such file | the rest is not read: as above | `harmless` | — |
| `onboarding/onboard.py::ONBOARD_CEILING` | `timedelta(hours=6)` | one onboarding | it ends, and says so | `said` | — |
| `box_prove.py::ONE_WORD_SECONDS` | `120` | the one question a box proof asks | the proof fails and says so | `said` | — |
| `box_prove.py::PROOF_CEILING` | `timedelta(hours=2)` | one box proof | it ends, and says so | `said` | — |
| `box_prove.py::_OWN_LINES` | `6` | the harness's own lines in a failed answer | earlier ones are counted | `said` | — |
| `agent_answer.py::SMOKE_SECONDS` | `120` | one question to a harness | the check fails and says so | `said` | — |
| `util/causes.py::_MAX_DEPTH` | `12` | causes followed under an error | deeper ones are not looked at; the first that says something is the one shown | `harmless` | — |
| `util/yaml_io.py::MAX_BYTES` | `1000000` | one YAML document | it is refused, with the bound | `refused` | — |
| `util/yaml_io.py::MAX_DEPTH` | `100` | its nesting | it is refused, with the bound | `refused` | — |
| `util/yaml_io.py::MAX_NODES` | `200000` | its values | it is refused, with the bound | `refused` | — |
| `util/yaml_io.py::MENDABLE_BYTES` | `8 * MAX_BYTES` | the knowledge manifest (`okf.yaml`) and its shards, when the writer itself reads them back to mend them | it is refused, with the bound, and the refresh renews no description and tells the operators once. The 1,000,000-byte line above does not hold for this one read | `said` | — |
| `knowledge/okf.py::MANIFEST_BUDGET` | `MAX_BYTES * 9 // 10` | one file of the knowledge manifest, as written | the gaps that do not fit go to `okf.gaps-<n>.yaml` beside it, none dropped; what else the manifest holds cannot be split, and a warning says so | `logged` | — |

## Boards, forges, documents and searches behind a port

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `adapters/azure_devops.py::SCOPE_CEILING` | `1500` | work items under one scoped epic | the read is refused | `refused` | — |
| `adapters/azure_devops.py::_READ_TRIES` | `4` | tries of a read | the read fails | `said` | — |
| `adapters/board/azure_devops.py::_MAX_ITEMS` | `19999` | cards of one column read | the column, and the board, are answered in part | `said` | — |
| `adapters/tracker/azure_devops.py::_BATCH_LIMIT` | `200` | work items sharing a title that are checked | only the newest are checked | `logged` | — |
| `adapters/tracker/azure_devops.py::_COMMENT_PAGES` | `25` | pages of one thread | the read stops | `logged` | — |
| `adapters/environment/azure_pipelines.py::BUILD_WINDOW` | `200` | builds scanned for a commit | the answer is "unknown" | `logged` | — |
| `adapters/environment/azure_pipelines.py::RECORD_WINDOW` | `100` | deployments scanned | the answer is "unknown" | `said` | — |
| `adapters/github_cli.py::BODY_LIMIT` | `65536` | a body GitHub accepts | the write is refused, never cut | `refused` | — |
| `adapters/github_cli.py::TITLE_LIMIT` | `256` | a title GitHub accepts | the write is refused, never cut | `refused` | — |
| `adapters/github_spend.py::MAX_KINDS` | `32` | kinds of `gh` call one tally names, for the fast-fall warning | the rest are counted as `other` | `said` | — |
| `adapters/github_spend.py::MAX_CREDENTIALS` | `32` | credentials whose budget reads and calls are remembered | the least recently used is forgotten, and no fall of it is judged until it is read twice again | `silent` | — |
| `adapters/credential_store/file.py::MAX_BYTES` | `64 * 1024` | a credential's file | it is refused, with the bound | `refused` | — |
| `adapters/embed/local.py::MAX_CHARS` | `4000` | one text given to the embedding model | it is found by its opening only | `logged` | — |
| `adapters/extract/markup.py::MAX_DEPTH` | `256` | a document's nesting | it is refused, with the bound | `refused` | — |
| `adapters/extract/markup.py::MAX_ELEMENTS` | `200000` | its elements | it is refused, with the bound | `refused` | — |
| `adapters/extract/markup.py::MAX_INFLATED` | `16 * 1024 * 1024` | a compressed drawing | it is refused, with the bound | `refused` | — |
| `adapters/extract/office.py::MEMBERS` | `5000` | the parts of an office file | it is refused, with the bound | `refused` | — |
| `adapters/extract/office.py::MEMBER_BYTES` | `64 * 1024 * 1024` | one part | it is refused | `refused` | — |
| `adapters/extract/office.py::TOTAL_BYTES` | `256 * 1024 * 1024` | all its parts | it is refused | `refused` | — |
| `adapters/extract/office.py::SHEET_ROWS` | `5000` | rows read of a sheet | the notes say how many were read | `said` | — |
| `adapters/extract/office.py::SHEET_COLUMNS` | `60` | columns read of a row | the rest are left out, and the notes say how many there are | `said` | — |
| `adapters/extract/office.py::SHEETS` | `50` | sheets read | the notes say how many were read | `said` | — |
| `adapters/extract/text.py::TITLE_CHARS` | `160` | a document's title | its end is cut: a label, and the document holds the whole | `harmless` | — |
| `adapters/extract/pdf.py::PDF_SECONDS` | `120` | the reading of one PDF | the document is unreadable, and says so | `said` | — |
| `adapters/extract/pdf.py::MAX_PAGES` | `2000` | pages of one PDF | the rest are named in the notes | `said` | — |
| `adapters/extract/pdf.py::MAX_CHILD_TEXT` | `4000000` | the text of one PDF | the notes say after which page it was cut | `said` | — |
| `adapters/extract/pdf.py::MAX_OCR_PAGES` | `50` | pages read by OCR | the notes say how many were read | `said` | — |
| `adapters/extract/pdf.py::OCR_SECONDS` | `90` | OCR of one page | the page is skipped, and the notes name it | `said` | — |
| `adapters/knowledge_source/registry.py::DEFAULT_BOUND_SECONDS` | `8.0` | one search of a connected source | the source is said as not answering | `said` | `BEEVERFORGE_KNOWLEDGE_TIMEOUT_SECONDS` |
| `adapters/knowledge_source/service.py::MAX_QUERY_CHARS` | `4000` | the question sent to that source | its end is cut | `logged` | — |
| `adapters/knowledge_source/service.py::MAX_HITS` | `64` | hits read from its answer | the lowest ranked are dropped: a search's first answers, by design | `harmless` | — |
| `adapters/knowledge_source/service.py::MAX_PENDING` | `8` | languages it still searches | the rest are dropped: names of languages, shown to say the search goes on | `harmless` | — |
| `adapters/knowledge_source/service.py::MAX_STREAM_BYTES` | `4000000` | its whole answer | the search fails, with the bound | `said` | — |
| `adapters/knowledge_source/service.py::MAX_PERSON_CHARS` | `256` | the person named to it | the search names nobody | `logged` | — |
| `runtime/temporal/view.py::_TURNS_SECONDS` | `20.0` | the read of which turns are running | the answer is "cannot say" | `said` | — |

## The panel, people and the engine

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `preview/demand.py::DEFAULT_MAX` | `4` | previews running at once | the next is refused, with the cap | `refused` | `BEEVERFORGE_PREVIEW_MAX` |
| `actions/catalog.py::_THREAD_BUDGET` | `2400` | the conversation beside a Tech Lead question | older turns are left out, counted in the prompt | `said` | — |
| `actions/catalog.py::SESSION_SCAN` | `5000` | rows read to list a person's conversations | older conversations are not listed | `logged` | — |
| `actions/catalog.py::_ASK_COPY_LIMIT` | `256 * 1024 * 1024` | the copy made for a question to a context | it is refused | `refused` | — |
| `actions/catalog.py::_REFUSAL_WHY_CHARS` | `400` | the reason an image was refused, quoted in the refusal sentence | its end is cut, with a mark | `said` | — |
| `actions/floor_intents.py::_DOUBT_CHARS` | `220` | a message read as an order without a model | nothing is cut: a longer message goes to the model, which reads it whole | `harmless` | — |
| `api/app.py::_LABEL_MAX` | `80` | an actor's label in the audit line | its end is cut: a label | `harmless` | — |
| `api/app.py::_RUNNING_PAGE` | `200` | running jobs one read holds | the answer says it is not complete | `said` | — |
| `api/app.py::_PREVIEW_BODY_CAP` | `50 * 1024 * 1024` | one answer of a preview | the page says it is too large | `refused` | — |
| `api/app.py::_PREVIEW_UPSTREAM_TIMEOUT_S` | `180.0` | the wait for a preview | the page says it did not answer | `said` | — |
| `api/attention.py::TRACKER_TIMEOUT_S` | `8.0` | one project's tracker read | the project is said as unread | `said` | — |
| `api/attention.py::PR_STATUS_TIMEOUT_S` | `5.0` | one pull request's state | it is unknown | `said` | — |
| `product/project_guidelines.py::DOC_CHARS` | `64_000` | one guideline the API answers | it is named with its size, without its text | `said` | — |
| `product/project_guidelines.py::ANSWER_BYTES` | `800_000` | that whole answer | the texts that no longer fit are named with their size; more names than fit are refused | `said` | — |
| `floor/delivered.py::DELIVERED_SHOWN_AT_MOST` | `30` | delivered cards shown | the read says there are more | `said` | — |
| `floor/delivered.py::CLOSED_READ_AT_MOST` | `2000` | closed cards read to find them | older delivered cards are not reachable | `logged` | — |
| `floor/ladder.py::ALSO_CAP` | `3` | causes shown under a headline | the rest are not shown: the headline is what to act on, and the next shows once it clears | `harmless` | — |
| `floor/reading.py::_PROJECTS_DEADLINE_S` | `20.0` | the wait for the boxes | projects are said as unread | `said` | — |
| `identity/people.py::READ_LAST` | `5000` | account events one read folds | a window with no account is an error, not "nobody" | `said` | — |
| `memory/people.py::TEXT_CHARS` | `300` | one entry | a longer edit is refused | `refused` | — |
| `runtime/temporal/activities.py::_REPOINT_MEMORY_LIMIT` | `500` | repaired cards one memory row remembers | the rest are never told, which the log says | `logged` | — |
| `runtime/temporal/asks.py::UNCOUNTED_ROWS` | `200` | questions kept while the ledger is down | the oldest go | `logged` | — |

## The product role: its conversation

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `memory/thread.py::THRESHOLD` | `24000` | characters of a conversation read word for word | older turns are folded into a summary | `said` | — |
| `memory/thread.py::KEEP_RECENT` | `12000` | the newest turns that stay word for word | the rest are folded | `said` | — |
| `memory/thread.py::FOLD_TURN_MAX` | `6000` | one turn as the summariser reads it | the rest is counted | `said` | — |
| `memory/thread.py::SUMMARY_MAX` | `3000` | the summary | cut at a line | `logged` | — |
| `memory/thread.py::NOTES_MAX` | `2000` | its notes | cut at a line | `logged` | — |
| `memory/recall.py::DEFAULT_BUDGET` | `2400` | what is recalled from other conversations | the rest are left out | `silent` | — |
| `memory/transcript.py::DEFAULT_BUDGET` | `6000` | earlier turns in a prompt | older turns are counted | `said` | — |
| `memory/transcript.py::TEXT_CEILING` | `64000` | one turn as stored | its end is cut, with a mark on the row | `said` | — |
| `memory/transcript.py::SCAN_ROWS` | `300` | rows read to rebuild a thread | older rows are not read | `silent` | — |
| `memory/transcript.py::WHOLE_CEILING` | `5000` | turns of one whole conversation | the read stops | `logged` | — |
| `memory/transcript.py::FILED_MAX` | `20` | cards a row says were filed | the rest are dropped | `silent` | — |
| `memory/transcript.py::PERFORMED_MAX` | `40` | cards a row says a yes performed | the rest are dropped | `silent` | — |
| `memory/transcript.py::PERFORMED_SAID` | `400` | what was said of each | its end is cut | `silent` | — |
| `product/door.py::DEFAULT_BOUND_SECONDS` | `90.0` | how long a person waits for a turn | the answer comes later, and the person is told | `said` | `BEEVERFORGE_PRODUCT_TURN_BOUND_SECONDS` |
| `product/door.py::DEFAULT_DEBOUNCE_SECONDS` | `3.0` | messages joined into one turn | the turn starts | `silent` | `BEEVERFORGE_PRODUCT_DEBOUNCE_SECONDS` |
| `product/door.py::MAX_TEXT` | `32000` | one message | it is refused, with the bound | `refused` | — |
| `product/cap.py::DEFAULT_PER_PRODUCT` | `2` | turns of one product at once | the next waits | `said` | `BEEVERFORGE_PRODUCT_TURNS_PER_PRODUCT` |
| `product/cap.py::DEFAULT_PER_DEPLOYMENT` | `4` | turns of the deployment at once | the next waits | `said` | `BEEVERFORGE_PRODUCT_TURNS_PER_DEPLOYMENT` |
| `runtime/temporal/conversation.py::FAST_CEILING` | `timedelta(minutes=5)` | one read-only answer | it ends | `said` | — |
| `runtime/temporal/conversation.py::BURST_CEILING` | `4` | how long typing holds a turn | the turn starts with what was said | `silent` | — |
| `runtime/temporal/conversation.py::HEARD_CHARS` | `4000` | one message shown to a room's other members | its end is cut, and a mark says where the whole is read | `said` | — |
| `runtime/temporal/conversation.py::HEARD` | `32` | messages kept for them | the oldest go | `silent` | — |
| `runtime/temporal/conversation.py::OUTBOX` | `64` | published entries kept for a transport | the oldest go; the transcript holds them | `silent` | — |
| `product/staging.py::PROPOSAL_TTL_SECONDS` | `2 * 60 * 60` | how long a proposal may be confirmed | a later yes confirms nothing, and is told | `said` | — |
| `product/staging.py::_MAX_PENDING` | `200` | proposals kept | the oldest goes | `silent` | — |
| `product/cards.py::QUESTION_TTL_SECONDS` | `2 * 60 * 60` | how long a held question waits | the answer finds no question | `silent` | — |
| `product/case.py::CASE_TTL_SECONDS` | `24 * 60 * 60` | an intake with no word | it is closed | `silent` | — |
| `product/case.py::_FACT_MAX` | `400` | one fact of an intake | its end is cut | `silent` | — |
| `product/case.py::_ASKED_MAX` | `200` | one question of an intake | its end is cut | `silent` | — |
| `product/case.py::_MAX_CASES` | `500` | intakes of one project | the oldest goes | `silent` | — |
| `product/role.py::BATCH_LIMIT` | `20` | decisions one proposal carries | the rest are named and come next | `said` | — |
| `product/role.py::TESTS_PER_REPLY` | `3` | cards a reply gives test evidence of | the rest are not read | `silent` | — |
| `product/role.py::NOTICES_PER_REPLY` | `2` | notices one reply carries | the rest are left to the log | `logged` | — |
| `product/from_chat.py::INGEST_SECONDS` | `90` | the reading of a file just filed | it is read by a later pass | `said` | — |
| `product/page.py::COMMENTS` | `4` | comments of a card the role is handed | a line says how many older ones were left out and where to read them | `said` | — |
| `product/page.py::COMMENT_CHARS` | within the prompt's budget, shared by the comments shown (never less than `3000`, which is also the bound where no budget bounds the pass, or it could not be measured: logged `BEEVERFORGE_ROOM_UNREAD`) | one such comment | handed whole while the prompt stays within its budget; at the budget its end is cut, with a mark that says how many characters and where to read it whole | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `product/board.py::PEOPLE_SAID` | `5` | comments of people on a card's view | older ones are not | `silent` | — |
| `product/attachments.py::MAX_PER_MESSAGE` | `10` | files of one message | it is refused, with the bound | `refused` | — |
| `product/attachments.py::MAX_TEXT` | `400000` | what is read of one file | cut, with a mark | `said` | — |
| `product/attachments.py::DEFAULT_MAX_BYTES` | `20 * 1024 * 1024` | one file | it is refused | `refused` | `BEEVERFORGE_ATTACHMENT_MAX_BYTES` |
| `product/attachments.py::DEFAULT_DRAFT_HOURS` | `24` | a file attached and not sent | it is erased when the next one is attached | `said` | `BEEVERFORGE_ATTACHMENT_DRAFT_HOURS` |
| `product/shared_files.py::MAX_FILES` | `10` | files one act files | the rest are named | `said` | — |
| `product/sent_file_scan.py::DEPTH` | `6` | files nested in a file | it is not read, and says so | `refused` | — |
| `product/sent_file_scan.py::MAX_BYTES` | `512 * 1024 * 1024` | what a file unpacks to | it is not read, and says so | `refused` | — |
| `product/sent_file_scan.py::MAX_MEMBERS` | `10000` | parts of one archive | it is not read, and says so | `refused` | — |
| `product/capabilities.py::PROMPT_LIMIT` | `12` | capabilities a prompt names | the rest are counted | `said` | — |
| `product/known.py::NAMED_OPEN` | `5` | requirements with open questions named | the rest are counted | `said` | — |
| `product/known.py::QUESTION_MAX` | `200` | the first question quoted | its end is cut | `silent` | — |
| `product/sight.py::MAX_LINES` | `14` | blind spots told | the rest are counted | `said` | — |
| `product/sight.py::MAX_CHARS` | `2600` | the same in characters | the rest are counted | `said` | — |
| `product/voice.py::INSTRUCTION_QUOTED` | `120` | an instruction quoted back | cut, with a mark | `said` | — |
| `product/confidence.py::MAX_LINES` | `5` | remembered views in a prompt | the rest are left out | `silent` | — |
| `product/confidence.py::MAX_CHARS` | `1000` | the same in characters | the rest are left out | `silent` | — |
| `product/confidence.py::CARD_CHARS` | `800` | a person's card in a prompt | the rest is left out | `silent` | — |
| `product/confidence.py::PRODUCT_CHARS` | `1500` | the product's entries in a prompt | the rest are left out | `silent` | — |
| `product/distil.py::MAX_CHARS` | `40000` | one span read for the memory | the rest is the next span | `said` | — |
| `product/distil.py::MAX_ITEMS` | `12` | items a section keeps | the rest are dropped | `silent` | — |
| `product/distil.py::ITEM_CHARS` | `400` | one item | its end is cut | `silent` | — |
| `product/remember.py::MAX_ITEMS` | `8` | entries one reading keeps | the rest are dropped | `silent` | — |
| `product/conversation_context.py::MAX_ITEMS` | `100` | requirements and cards a conversation's page shows | the rest are not shown | `silent` | — |
| `product/requirement_view.py::MAX_ITEMS` | `200` | conditions and cards a requirement's page shows | the rest are not shown | `silent` | — |
| `product/shared.py::MAX_ABOUT` | `600` | what a shared conversation is about (the answer and a proposed correction apart) | its end is cut | `silent` | — |
| `product/shared.py::MAX_ANSWER_ABOUT` | `4000` | the answer kept on a Needs Action entry | cut with a mark that says so | `said` | — |
| `product/techlead_asks.py::MAX_TEXT` | `4000` | a question and its answer on the list | cut with a mark that says so | `said` | — |
| `product/techlead_asks.py::MAX_SAID` | `1200` | the Tech Lead's answer, as it is composed | cut with a mark that says so | `said` | — |
| `product/techlead_asks.py::MAX_LISTED` | `30` | requests a list shows | older ones are not listed | `silent` | — |

## The sessions of the product role and the Tech Lead

What a session is handed when it opens or when a message arrives, what its tools take, and how long
a turn of it runs. A session reads the rest with its own tools, unless the row says otherwise.

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `roles/session.py::PAST` | within the prompt's budget, once the role's page, the message and what is told beside it are counted (`24_000` characters where no budget bounds the pass, or it could not be read: logged `BEEVERFORGE_ROOM_UNREAD`; the record of the conversation and the person's other conversations are measured against the page the person writes from at the ceilings they had, so the page keeps the room it had, and they share what it leaves) | what was said in a conversation, handed to a session that opens on it (a person's turn, and a piece of news the factory tells: both read it whole by its key, not through the 300-row window over every conversation) | the newest turns are handed whole and the earlier are left out, with a line that says how many turns and characters; a newest turn that alone does not fit keeps its end | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `roles/session.py::MEANWHILE` | within the prompt's budget, as above (`8_000` characters where no budget bounds the pass, or it could not be read) | what was said there while the session was away (for a person's turn and for a piece of news) | the earlier lines are left out, with a line that says so; a line that alone does not fit keeps its end | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `roles/recollection.py::RECENT` | `5` | the person's other conversations that are named | the rest are not, and the line says its tools reach more | `said` | — |
| `roles/recollection.py::ELSEWHERE` | within the prompt's budget: at most half of what the budget leaves beside the role's page, so the conversation itself keeps the rest, and less, down to `4_000` characters, where the page the person writes from needs the room (`4_000` characters where no budget bounds the pass, or it could not be read) | what the person said in them since | the earlier lines are left out, with a line that says so; a read that fails says the conversations could not be read | `said` | `BEEVERFORGE_PROMPT_BUDGET` |
| `roles/recollection.py::SCAN` | `5000` | rows those conversations are read from | older rows are not read | `silent` | — |
| `roles/said_on_this.py::CHARS` | `2_400` | what people said before that bears on a message | the best are kept, the rest are not handed | `silent` | — |
| `roles/said_on_this.py::_in_front` | `24_000` characters (`session.PAST`), each line counted with 120 for its date and speaker, and never more than a quarter of what the prompt's budget leaves beside the role's page, the message counted first | the newest lines of this conversation a session is taken to have in front of it, which are not handed again | an older line that bears on the message is handed again, unless the record handed with the message holds it whole | `silent` | `BEEVERFORGE_PROMPT_BUDGET` |
| `roles/said_on_this.py::BOUND` | `8.0` | how long a message waits for that, in seconds | it is answered without | `logged` | — |
| `roles/open_questions.py::SHOWN` | `400` | an open question, repeated at each message, and apart from it the wording proposed with it | its end is cut, with a mark; the record holds it whole | `said` | — |
| `roles/desk.py::KEPT_OF_A_READ` | `2000` | what a reading tool answered, in the record of calls | cut, with the whole length | `said` | — |
| `roles/product_tools.py::DELIVERED_SHOWN` | `12` | delivered cards the overview lists | the rest are counted | `said` | — |
| `roles/product_tools.py::HOLDS_SHOWN` | `12` | causes that hold the work, there | the rest are counted | `said` | — |
| `roles/product_memory_tools.py::DELIVERED_COMPARED` | `40` | delivered cards a new wish is compared with | older ones are not compared | `silent` | — |
| `roles/product_memory_tools.py::SAME_WISH_SHOWN` | `4` | matches a new wish is told about | the rest are not named | `silent` | — |
| `roles/running.py::SECONDS` | `13 * 60` | one turn of a conversation's session | it ends, and the person is told | `said` | — |
| `roles/news.py::SECONDS` | `120` | the turn that tells a piece of news | the platform's own sentence is told instead | `logged` | — |
| `roles/news.py::WAIT_S` | `30` | how long that turn waits for a busy session | as above | `logged` | — |
| `roles/asked_by_the_factory.py::SECONDS` | `12 * 60` | one question the factory puts to the product role | the question goes to a person | `said` | — |
| `roles/breakdown.py::SECONDS` | `45 * 60` | one breakdown | it ends; what it wrote stands and what it lacks is told | `said` | — |
| `roles/breakdown.py::PASSAGE_CHARS` | `3500` | the conversation a requirement came from, handed to the breakdown | the earlier part is left out, with a line that says how much and where the whole is read | `said` | — |
| `roles/techlead_orders.py::SECONDS` | `30 * 60` | the cards of one fault | as a breakdown | `said` | — |
| `roles/techlead_session.py::SECONDS` | `40 * 60` | one turn of the Tech Lead's session | it ends; the stop is told again | `logged` | — |
| `roles/techlead_session.py::DEFAULT_AT_ONCE` | `2` | turns of Tech Leads at once, on one deployment | the stop is told at a later look | `logged` | `BEEVERFORGE_TECHLEAD_TURNS` |
| `roles/techlead_session.py::FAILURE_TOLD` | `8000` | what a failing step printed, told with a stop | the lines around its errors and its end are kept, with a mark; a tool reads the whole log | `said` | — |
| `roles/techlead_session.py::NOTES_TOLD` | `8000` | its own notes, handed to the next session | the rest is cut, with a mark | `said` | — |
| `roles/techlead_session.py::SAID_KEPT` | `4000` | its last words on a stop, kept for the person who hears after it | their end is cut | `silent` | — |
| `roles/what_stopped.py::LINES_TOLD` | `2500` | the lines of a failed pipeline, told with a stop | the first ones are left out | `silent` | — |
| `roles/what_stopped.py::RUNS_READ` | `60` | runs of the main line read to find a red one | older runs are not read | `silent` | — |
| `roles/wakes.py::MOST` | `4` | times one stop is told to the session | a person is told | `said` | — |
| `roles/wakes.py::MOST_SLOW` | `2` | the same, for a red deploy or a red main line | a person is told | `said` | — |
| `roles/handed_over.py::ACTS_TOLD` | `8` | what the session did on a stop, told to that person | the earlier acts are not told | `silent` | — |
| `roles/limits.py::SAME_ACT_MOST` | `2` | the same act on the same card in a day | it is refused, with the reason | `refused` | — |
| `roles/limits.py::CARDS_A_DAY` | `5` | cards of its own it writes in a day, on one project | it is refused, with the bound | `refused` | — |
| `roles/techlead_tools.py::BENCH_KEPT_DAYS` | `2` | how long a change it took and never handed in is kept | it is removed; `take` brings the change again | `silent` | — |

## The product role: cards, requirements and breakdowns

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `product/cards.py::TITLE_LIMIT` | `80` | a card's title, at every door that writes a card | the card is refused, never cut, and the answer says the title's length and this limit; the refusal of a role's tool is kept in the audit as `role_tool_refused`. A problem reported with no title of its own takes the start of its text | `refused` | — |
| `product/cards.py::ATTEMPTS` | `2` | drafts of one card | the person is told what is still wrong | `said` | — |
| `product/sizing.py::_COMMAND_CHARS` | `160` | one gate's command, as a card is checked against it | cut, with a mark | `said` | — |
| `runtime/temporal/io.py::BREAKDOWN_ROUNDS` | `2` | rounds of one breakdown | what is still wrong is told | `said` | — |
| `runtime/temporal/io.py::BREAKDOWN_RE_RUNS` | `3` | rounds lost to a worker that went away | the breakdown ends and says so | `said` | — |
| `runtime/temporal/workflow.py::_ROUND_CEILING` | `timedelta(minutes=60)` | one round | it ends and says so | `said` | — |
| `product/queue.py::READ_WHOLE` | `40` | candidates read whole | the next are read by title | `said` | — |
| `product/queue.py::NAMED_CANDIDATES` | `500` | candidates read at all | the prompt gives the whole count | `said` | — |
| `product/queue.py::_OBJECTIVE_CHARS` | `240` | a candidate's objective | cut, with a mark | `said` | — |
| `product/queue.py::_CRITERIA_PER_CARD` | `4` | a candidate's criteria | the rest are counted | `said` | — |
| `product/queue.py::_CRITERION_CHARS` | `160` | one criterion | cut, with a mark | `said` | — |
| `product/board.py::_LIMIT` | `300` | cards of a board read without a window | the rest are missing from the answer | `silent` | — |
| `product/board_view.py::MAX_DONE` | `30` | finished cards shown | the count is whole | `said` | — |
| `product/parked.py::RUNNING_LIMIT` | `200` | running jobs one read lists | the rest are missing from the answer | `logged` | — |
| `product/parked.py::LINE_CHARS` | `300` | a recommendation | its end is cut | `silent` | — |
| `product/outside.py::KEPT` | `600` | one field of a request to an outsider | its end is cut | `silent` | — |
| `product/unfiled.py::FOUND_KEPT` | `600` | what a check found on an unfiled front | its end is cut | `silent` | — |
| `product/unfiled.py::OUTCOME_KEPT` | `300` | a cause kept with an outcome | its end is cut | `silent` | — |
| `product/authoring.py::_SWEEP_DIFF_CHARS` | `400000` | a proposal's diff read by the sweep | it is left for a person, and says why | `said` | — |
| `product/authoring.py::_MERGE_ATTEMPTS` | `6` | looks for a merge to become visible | the merge is said as not seen yet | `said` | — |
| `product/delivery.py::FILES_MAX` | `20` | documents one run delivers | none is taken, and the run says so | `refused` | — |
| `product/delivery.py::FILE_MAX_BYTES` | `256000` | one such document | none is taken, and the run says so | `refused` | — |
| `product/delivery.py::TOTAL_MAX_BYTES` | `512000` | all of them | none is taken, and the run says so | `refused` | — |
| `product/before_code.py::_HOLD_CHARS` | `500` | one language, framework or build value read for a created repository | its end is cut | `silent` | — |
| `product/before_code.py::_HOLD_FILES` | `400` | context documents read for what a created repository is to hold | later documents are not read | `silent` | — |
| `product/before_code.py::_FORGE_REFUSAL_CHARS` | `400` | the forge's refusal quoted when a created repository fails | its end is cut | `silent` | — |

## The product role: documents and search

| bound | value | what it bounds | when it is reached | told | set by |
|---|---|---|---|---|---|
| `product/documents/ingest.py::DEFAULT_MAX_BYTES` | `32 * 1024 * 1024` | one document | it is not read, and is listed so | `said` | `BEEVERFORGE_DOCUMENTS_MAX_BYTES` |
| `product/documents/ingest.py::MAX_TEXT_CHARS` | `2000000` | the text one record keeps | the notes say the rest was cut | `said` | — |
| `product/documents/ingest.py::MODEL_ATTEMPTS` | `3` | tries of a summary | the document has none | `silent` | — |
| `product/documents/ingest.py::TOLD_PER_PASS` | `5` | new documents told to a room | the log holds the rest | `logged` | — |
| `product/documents/ingest.py::MAX_LISTED` | `500` | documents the overview lists | the overview says it is cut | `said` | — |
| `product/documents/reading.py::READ_CHARS` | `60000` | a document as the summariser reads it | the prompt says the rest goes on | `said` | — |
| `product/documents/reading.py::SUMMARY_CHARS` | `1200` | a summary | its end is cut | `silent` | — |
| `product/documents_view.py::MAX_BLOCKS` | `4000` | blocks of a document shown | the rest are not shown | `silent` | — |
| `product/documents_view.py::MAX_PASSAGES` | `5` | passages of a card shown | the rest are not shown | `silent` | — |
| `product/documents_view.py::MAX_USERS` | `100` | cards that use a document | the rest are not shown | `silent` | — |
| `runtime/product_found.py::FILES` | `5` | lent files a search names to a job's pass | the brief says the list may miss files | `said` | — |
| `runtime/product_found.py::EXCERPT_CHARS` | `600` | what is quoted of each | its end is cut | `silent` | — |
| `runtime/product_found.py::QUERY_CHARS` | `4000` | the card's words that are searched for | the rest are not searched for | `silent` | — |
| `runtime/product_found.py::WAIT_SECONDS` | `20.0` | seconds a pass waits for that search | it goes on without it | `logged` | — |
| `product/importing.py::MAX_FILES` | `2000` | files of one import | it is refused, with the bound | `refused` | — |
| `product/importing.py::MAX_TOTAL_BYTES` | `256 * 1024 * 1024` | bytes of one import | it is refused, with the bound | `refused` | — |
| `product/importing.py::MAX_QUESTIONS` | `100` | questions a manifest brings | the rest are dropped | `silent` | — |
| `product/importing.py::MAX_OPEN` | `20` | open items one review carries | the rest are dropped | `silent` | — |
| `product/importing.py::MAX_OPEN_CHARS` | `300` | one such item | cut, with a mark | `said` | — |
| `product/index/items.py::CARD_CHARS` | `100000` | a card's body in the index | words past it are never found | `logged` | — |
| `product/index/items.py::CHUNK_CHARS` | `1200` | one chunk of a document | the text goes on in the next chunk | `said` | — |
| `product/index/search.py::DEFAULT_LIMIT` | `8` | hits of one search | weaker hits are left out | `silent` | — |
| `product/index/search.py::CANDIDATES` | `100` | candidates each stage hands on | weaker ones are left out | `silent` | — |
| `product/index/search.py::HISTORY_PER_HIT` | `4` | replaced items under a hit | the older are left out | `silent` | — |
| `product/index/search.py::MAX_CHAIN` | `20` | replacements followed | the chain is said as broken | `said` | — |
| `product/index/retrieval.py::QUERY_CHARS` | `300` | a search over the API | it is refused, with the bound | `refused` | — |
| `product/index/retrieval.py::KNOWLEDGE_MAX` | `50` | hits a client may ask for | a larger number is lowered to it | `said` | — |
| `product/index/sync.py::EMBED_PER_TURN` | `2000` | items one turn embeds | the rest wait for the scheduled pass | `silent` | — |
| `product/index/sync.py::SYNC_WAIT_SECONDS` | `3.0` | the wait for another sync | the index is read as it stands | `logged` | — |
| `product/knowledge_found.py::HANDED` | `8` | passages a connected source hands the role | weaker ones are left out | `silent` | — |
| `product/knowledge_found.py::EXCERPT_CHARS` | `2000` | one such passage | cut, with the bound | `said` | — |
| `product/knowledge_found.py::PAUSE_SECONDS` | `60.0` | a source that did not answer | it is not asked meanwhile, and the file says so | `said` | — |
| `product/records.py::RECORDS_MAX` | `1000` | design records read | the read says it is bounded | `logged` | — |
| `product/records.py::RECORD_READ_MAX` | `400000` | one record | the rest is not read | `silent` | — |
| `product/records.py::CITING_READ_MAX` | `200000` | a document read for the records it cites | a citation past it is not found | `silent` | — |

## Cuts that have no name yet

Each is a bare number where it is used, so no row above can name it. These are the ones that cut
what an agent or a person acts on:

| file | in the code | what is cut | told |
|---|---|---|---|
| `orchestrator/machine.py` | `out.splitlines()[-40:]` | a failing gate's output, as the repair pass reads it: the last 40 lines, the first of them saying how many earlier ones there were | `said` |
| `techlead/diagnosis.py` | `body[:2000]` | the card a diagnosis reads | `said` |
| `contracts/decision.py` | `[:800]` | the correction and the recommendation of a triage | `said` |
| `contracts/decision.py` | `[:4000]` | the context of a question put to a person | `said` |
| `runtime/temporal/workflow.py` | `[:400]` | why a job stopped, as its record keeps it | `said` |

## Defaults that still need a measurement

No replay of real cards and conversations chose these values. Each decides what a person's words, a
card or a review comes to, so each needs one before its default is changed or defended:

| bound | what a replay would have to show |
|---|---|
| `memory/thread.py::THRESHOLD` | how long a conversation is when a detail said in it is still needed |
| `memory/thread.py::KEEP_RECENT` | how far back the details that matter are |
| `product/cards.py::TITLE_LIMIT` | how long the titles are that a breakdown writes |
| `product/index/items.py::CARD_CHARS` | where in a card the words are that people search for |
| `runtime/product_material.py::REVIEW_DOCUMENT_MAX` | how long the documents are that cards cite |
| `runtime/product_material.py::REVIEW_DOCUMENTS_MAX` | how many of them one card cites |
| `runtime/temporal/workflow.py::_CI_REPAIR_MAX` | how often a third repair of a red build succeeds |
| `orchestrator/context.py::_MAX_DOC_CHARS` | how long the records and guidelines of real projects are |
| `orchestrator/size_rule.py::_MAX_RULE_CHARS` | how long a real size rule is |
| `adapters/embed/local.py::MAX_CHARS` | how much of a long text its opening stands for |

## Named cuts that are not bounds of content

The code cuts or measures with these too. Reaching one shortens a name or a quote, or drops an old
entry of a store: the work does not rest on what is lost.

- **The shape of an id, a key, a name or a label**: `actions/__init__.py::_ISSUE_MAX`,
  `actions/__init__.py::_QUALIFIED_MAX`, `orchestrator/operator_guidelines.py::_SHORT_SHA`,
  `paths.py::_MAX_STEM`, `preview/__init__.py::_SERVICE_MAX`, `product/attachments.py::MAX_NAME`,
  `product/config.py::_MAX_SEGMENTS`, `product/door.py::MAX_ID`,
  `product/door.py::MAX_CONVERSATION`, `product/key.py::_SLUG_READABLE`,
  `product/page.py::MAX_VALUE`, `product/page.py::_REF_MAX`, `product/people.py::BOUND`,
  `product/people.py::ID_BOUND`, `product/sessions.py::MAX_TITLE`,
  `product/documents/provenance.py::MAX_FIELD`, `runtime/temporal/connection.py::_DIGEST_CHARS`,
  `contracts/profile.py::MAX_EXTENDS_DEPTH`, `identity/people.py::PASSWORD_MIN_CHARS`.
- **How much a template takes: more is refused in words**: `product/template.py::MAX_VALUES`,
  `product/template.py::MAX_VALUE`, `product/template.py::MAX_HELP`.
- **What a word, a line or a passage needs before it counts**:
  `certify/redact.py::_SHORTEST_SECRET`, `knowledge/ask.py::MIN_QUOTE`,
  `knowledge/inventory.py::DEAD_CODE_SHARE`, `knowledge/inventory.py::DEAD_CODE_FLOOR`,
  `onboarding/context.py::_TERM_MIN_LEN`, `product/asked.py::MIN_TOKEN`, `product/asked.py::STEM`,
  `product/confidence.py::RUN`, `product/contract.py::PASTED_MIN_CHARS`,
  `product/distil.py::MIN_LINES`, `product/documents/ingest.py::SUMMARY_MIN_CHARS`,
  `product/documents_view.py::MIN_PASSAGE`, `product/index/retrieval.py::MIN_WORDS`,
  `product/knowledge_found.py::NEAR_COPY`, `product/lacking.py::OWN_WORDS`,
  `product/lacking.py::_STEM`, `techlead/pack.py::_MIN_BODY`.
- **How many names a sentence says before it counts the rest, and how much of one it quotes**:
  `product/blockers.py::_NAMED`, `product/blockers.py::SHOWN`,
  `product/confirm.py::REASONS_MAX`, 
  `product/queueing.py::NAMED_MAX`, `product/sight.py::NAMED`, `product/voice.py::APPROVERS_NAMED`,
  `product/action_sessions.py::MAX_LAST`, `product/agenda.py::_WHAT_CHARS`,
  `product/documents_view.py::MAX_TEXT`, `product/importing.py::MAX_PATH_CHARS`,
  `product/loader.py::_KEY_SHOWN`, `product/role.py::_MARKER_LOGGED`,
  `product/techlead_asks.py::MAX_QUESTIONS`, `runtime/product_material.py::LEFT_OUT_NAMED`,
  `runtime/temporal/worker.py::_SENTENCE_CAP`, `runtime/waits.py::QUOTED_NOT_A_CARD`,
  `cli.py::_WIDTH`.
- **A page of a read that goes on, or a batch of a write**: `adapters/embed/local.py::BATCH`,
  `adapters/forge/azure_devops.py::_RESULTS_PAGE`, `memory/people.py::PAGE_ROWS`,
  `product/distil.py::MAX_LINES`, `product/module.py::_PATHS_PER_QUESTION`,
  `techlead/comment_watch.py::FIRST_LOOK`, `product/documents/ingest.py::INDEX_EVERY`.
- **What is looked at to decide what a thing is**: `adapters/extract/text.py::_SNIFF`,
  `adapters/knowledge_source/service.py::REFUSAL_BYTES`,
  `adapters/sandbox/host_push.py::_MOST_ALTERNATES`, `api/product_chat.py::ECHO_TURNS`,
  `product/language.py::_EARLIER`, `product/knowledge_found.py::MAX_DEPTH`,
  `product/knowledge_found.py::MAX_CHAIN`, `product/knowledge_found.py::HISTORY_PER_CARD`,
  `product/module.py::_STREAM_TARGET_CAP`.
- **How many old entries a store keeps, so that it does not grow for ever**:
  `product/case.py::_NOTED_MAX`, `product/documents/provenance.py::MAX_LINES`,
  `product/events.py::_KEEP`, `product/semaphore.py::MAX_ITEMS`,
  `product/unfiled_waits.py::_SAID_KEPT`, `runtime/product_material.py::LENT_KEPT`,
  `runtime/repo_cache.py::_KEEP_DISPLACED`, `runtime/temporal/conversation.py::SEEN`,
  `testing/local_flow.py::_CASCADE_LIMIT`.
