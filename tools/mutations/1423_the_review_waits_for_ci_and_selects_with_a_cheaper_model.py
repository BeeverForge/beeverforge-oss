"""The Opus review starts when `ci` has ended, and chooses its files with a cheaper model (#1423),
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1423_the_review_waits_for_ci_and_selects_with_a_cheaper_model.py

On 2026-12-19 one 5-hour window of the review's usage limit allowed about 45 runs, and pull requests
waited hours. The review started with `ci`, so a commit whose tests were red was reviewed all the
same and again after its fix, and Opus named the paths to read before it read them. The claims:

  1. the review follows the END of `ci`, at any attempt, and nothing else starts it;
  2. a `ci` that did not pass starts no review, for any pull request of the head, and leaves the
     required status `pending`, saying it waits, without taking back a verdict;
  3. a `ci` that has not ended is left alone, and a run `ensure` started asks how it ended;
  4. a commit that has its verdict, for this pull request, is not reviewed again; `Review
     unavailable` and `pending` are no verdict;
  5. the last job counts a waiting head as answered only while `ci` has not passed;
  6. the selection runs on the cheaper model and the review on Opus, each answer is refused unless
     the model that was asked gave it, and no protection of the call is loosened.
"""

TEST = "tests/test_the_opus_review_runs_on_every_pull_request.py"
REVIEW = ".github/workflows/opus-semantic-review.yml"

MUTATIONS = [
    # 1. when the review starts
    ("the review starts with ci again, and a failed ci is reviewed as well", REVIEW,
     "    workflows: [ci]\n    types: [requested, completed]\n",
     "    workflows: [ci]\n    types: [requested]\n"),
    ("a commit whose ci is running has no status that says it waits", REVIEW,
     "    workflows: [ci]\n    types: [requested, completed]\n",
     "    workflows: [ci]\n    types: [completed]\n"),
    ("a ci re-run is told from a first attempt again", REVIEW,
     "        github.event.workflow_run.event == 'pull_request' &&\n",
     "        github.event.workflow_run.event == 'pull_request' &&\n"
     "        github.event.workflow_run.run_attempt == 1 &&\n"),
    # 2. a ci that did not pass
    ("A COMMIT WHOSE CI FAILED IS REVIEWED", REVIEW,
     '            if [[ "$ci" != success ]]; then\n              # WHAT THE REQUIRED',
     "            if false; then\n              # WHAT THE REQUIRED"),
    ("a ci that failed starts the review of the other pull request of its head", REVIEW,
     '                [[ "$ci" == success ]] || continue\n', ""),
    ("the status that says it waits is green", REVIEW,
     "-f state=pending -f context=", "-f state=success -f context="),
    ("the status that says it waits names no check", REVIEW,
     '-f description="Waiting for ci to pass on ${head:0:12}"', '-f description="Pending"'),
    ("A COMMIT THAT PASSED THE REVIEW MERGES ON A RED CI", REVIEW,
     "              if ! gh api --method POST",
     '              if [[ "$(latest_status "$head")" != pending* ]]; then :; elif ! gh api --method POST'),
    ("a late start of ci takes back the verdict its end was given", REVIEW,
     '            if [[ -z "$ci" ]]; then\n', '            if [[ -z "$RUN_HEAD_SHA" ]]; then\n'),
    ("a verdict that cannot be given back is lost in silence", REVIEW,
     '                    echo "::error::The verdict of ${head:0:12} could not be given back, '
     'and it waits. Review it by hand: gh workflow run opus-semantic-review.yml -f pr=$pr"\n'
     "                    exit 1\n", "                    break\n"),
    ("the verdict does not come back when ci is green again", REVIEW,
     '              if [[ "$held" == "pending "* && ', '              if [[ "$held" == "none "* && '),
    ("ANY VERDICT COMES BACK AS A PASS", REVIEW,
     '-f state="${was%% *}" -f context=', '-f state=success -f context='),
    ("the job that posts the waiting status may not write one", REVIEW,
     "      # to say that a commit waits for `ci` (`pending`), and to give its verdict back after it\n"
     "      statuses: write\n", ""),
    # 3. a ci that has not ended
    ("a run filled in while ci has not ended says nothing", REVIEW,
     '            if [[ "$ci" != success ]]; then\n              # WHAT THE REQUIRED',
     '            [[ -n "$ci" ]] || skip "ci has not ended"\n'
     '            if [[ "$ci" != success ]]; then\n              # WHAT THE REQUIRED'),
    ("a run filled in for a gap does not ask how ci ended", REVIEW,
     "          WAITS_FOR_CI: ${{ github.event_name == 'workflow_run' || "
     "(github.event_name == 'workflow_dispatch' && inputs.only_if_missing) }}\n",
     "          WAITS_FOR_CI: ${{ github.event_name == 'workflow_run' }}\n"),
    # 4. a verdict
    ("the same head is reviewed again whatever the pull request already has", REVIEW,
     '            verdict_status "$2" || return 1\n', '            return 1\n'),
    ("a verdict given to another commit is a verdict for this one", REVIEW,
     'contains("## Opus semantic review — \\($verdict)\\n\\nCommit: `\\($sha)`"))\''
     ' > /dev/null\n          }\n',
     'contains("## Opus semantic review — \\($verdict)"))\' > /dev/null\n          }\n'),
    ("Review unavailable is a verdict", REVIEW,
     'VERDICTS: "Passed|Changes requested|Inconclusive"',
     'VERDICTS: "Passed|Changes requested|Inconclusive|Review unavailable"'),
    ("a review that waited in the group does not look again for the verdict", REVIEW,
     "              verdict=1\n", "              verdict=0\n"),
    ("a waiting status is the review of a run filled in for a gap", REVIEW,
     '                | if . == "pending" then 0 else 1 end\')"',
     "                | 1\')\""),
    # 5. the last job
    ("a head that waits is answered for, whatever ci says", REVIEW,
     '          if [[ "$latest" != none && "$latest" != pending ]]; then\n',
     '          if [[ "$latest" != none ]]; then\n'),
    ("a head whose ci failed is given a review by the last job", REVIEW,
     '            if [[ "$ci" != success ]]; then\n              echo "${head:0:12} waits for ci',
     '            if false; then\n              echo "${head:0:12} waits for ci'),
    # 6. the models
    ("THE SELECTION RUNS ON OPUS AGAIN", REVIEW,
     '  SELECTION_MODEL: "sonnet"\n', '  SELECTION_MODEL: "opus"\n'),
    ("the review runs on the model that selects", REVIEW,
     'run_model opus "$schema"', 'run_model "$SELECTION_MODEL" "$schema"'),
    ("the selection is not asked of the model it names", REVIEW,
     '--restricted --model "$model" --tools ""', '--restricted --model opus --tools ""'),
    ("an answer is accepted from any model of the family Opus is in", REVIEW,
     '--arg family "^claude-$model-"', '--arg family "^claude-"'),
    ("an answer by a model that was not asked is accepted", REVIEW,
     '''.is_error == false and (.modelUsage | keys | length > 0)
                and (.modelUsage | keys | all(test($family)))\'''',
     '.is_error == false'),
    ("the selection may read files by itself", REVIEW,
     '--restricted --model "$model" --tools "" ', '--restricted --model "$model" --tools "Read" '),
    ("the selection runs unrestricted", REVIEW,
     '-p --restricted --model "$model"', '-p --model "$model"'),
]
