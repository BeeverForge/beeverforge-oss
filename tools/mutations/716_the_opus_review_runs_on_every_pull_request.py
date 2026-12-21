"""The Opus review workflow reviews every pull request, trusts whoever can write, and lets only a
pass through (#716, #719), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/716_the_opus_review_runs_on_every_pull_request.py

`opus/semantic-review` is a required status and no person's approval is, so this workflow is the
merge gate. The claims, each a group of rows:

  1. every pull request is reviewed, into any branch, and what is not reviewed is named;
  2. one review per pull request, and a replaced one publishes nothing;
  3. scope is set by whoever can write to the repository, and by the factory's own issue;
  4. only a pass is green, and what is published is the head that was reviewed, as Markdown;
  5. no pull request is left without a status, and filling a gap is bounded;
  6. a pull request into another branch than the default one is reviewed against the issues its
     body names with a closing keyword, and only those (#773);
  7. the diff is made in the review's own checkout, from the pull request's base commit, whatever
     its size and whatever bytes it holds; nothing is executed to make it and nothing the pull
     request wrote decides what it shows; a pull request that moved meanwhile is not reviewed,
     and a base that cannot be compared is said (#882). The diff that holds a terminal escape
     sequence has no row of its own: the refusal was `gh pr diff`'s, so the only way back to it
     is the first row.
"""

TEST = "tests/test_the_opus_review_runs_on_every_pull_request.py"
REVIEW = ".github/workflows/opus-semantic-review.yml"
CI = ".github/workflows/ci.yml"

#: The command that makes the diff, whole: the list of files (#891) repeats some of its flags,
#: so a flag they share names two places.
DIFF = ('          if ! git -C source --attr-source="$empty_tree" diff --no-ext-diff --no-textconv '
        '--no-color \\\n'
        '              --ignore-submodules=none --no-renames "$base_sha...$HEAD_SHA" > context/pr.diff')
#: What reads the two listings side by side.
AWK = ("            | awk -F '\\t' '{ printf \"%s\\t%s\\t%s\\n\", $1, ($3 == \"-\" ? \"binary\" : "
       "\"+\" $3 \" -\" $4), $2 }'")
#: The command that lists the files, whole.
LISTING = ('            if ! git -C source --attr-source="$empty_tree" diff --ignore-submodules=none '
           '\\\n                --no-renames "--$listing" "$base_sha...$HEAD_SHA" \\\n')

MUTATIONS = [
    # 1. every pull request, and the ones that are not reviewed
    ("#716'S DEFECT: the review no longer starts from ci", REVIEW,
     "  workflow_run:\n    workflows: [ci]\n    types: [requested, completed]\n", ""),
    ("ci runs only on pull requests into main", CI,
     "  pull_request:\n", "  pull_request:\n    branches: [main]\n"),
    # RETIRED 2026-12-20: "a ci re-run is reviewed again". The review follows the END of ci, so a
    # re-run that turns it green is a review (#1423); 1423_… holds the rows of that claim.
    ("the ci run of a push to main is reviewed", REVIEW,
     "        github.event.workflow_run.event == 'pull_request' &&\n", ""),
    ("a fork reaches the job that holds the credential", REVIEW,
     '            elif .head.repo.full_name != $repo then '
     '"#\\(.number) comes from another repository"\n',
     ""),
    ("a draft is reviewed", REVIEW,
     '            elif .draft then "#\\(.number) is a draft"\n', ""),
    ("a head the pull request has left is reviewed", REVIEW,
     '            elif $sha != "" and .head.sha != $sha then '
     '"#\\(.number) has moved past \\($sha[0:12])"\n',
     ""),
    ("a refusal asked by a person ends green", REVIEW,
     '              echo "::error::Not reviewed: $1"\n              exit 1\n',
     '              echo "::error::Not reviewed: $1"\n              exit 0\n'),
    ("anything typed is sent to the API as a number", REVIEW,
     '[[ "$pr" =~ ^[1-9][0-9]*$ ]] || skip', '[[ -n "$pr" ]] || skip'),
    ("the second pull request of one head gets no review", REVIEW,
     '              if gh workflow run opus-semantic-review.yml --repo "$GITHUB_REPOSITORY" '
     '\\\n                  -f pr="$other" -f started_by_workflow=true; then\n',
     "              if true; then\n"),
    ("a run started for another pull request is refused in red, as if somebody had asked", REVIEW,
     '-f pr="$other" -f started_by_workflow=true; then', '-f pr="$other"; then'),
    ("the other pull request of a head skips its review once the commit has a status", REVIEW,
     '-f pr="$other" -f started_by_workflow=true; then',
     '-f pr="$other" -f only_if_missing=true; then'),
    ("a draft with the same head is started, to be refused in red", REVIEW,
     '            done <<< "$reviewed"\n', '            done <<< "$heads"\n'),
    ("a start that fails for another stops this one's review", REVIEW,
     "              else\n                echo \"::warning::#$other has the same head",
     "              else\n                exit 1; echo \"::warning::#$other has the same head"),

    # 2. one review per pull request
    ("the review is keyed by something other than the number", REVIEW,
     "      group: opus-semantic-review-pr-${{ needs.target.outputs.pr }}\n",
     "      group: opus-semantic-review-${{ github.run_id }}\n"),
    ("the next review cancels the one running, whichever head is newer", REVIEW,
     "      cancel-in-progress: false\n", "      cancel-in-progress: true\n"),
    ("a model call that hangs is stopped by the job's limit and nothing is said", REVIEW,
     "        timeout-minutes: 15\n", ""),
    ("a replaced review publishes `Review unavailable`", REVIEW,
     " && needs.review.result != 'cancelled' && needs.review.outputs.needed",
     " && needs.review.outputs.needed"),
    ("the job that resolves the number can start no run", REVIEW,
     "      actions: write\n      contents: read\n", "      contents: read\n"),

    # 3. whose words are the scope
    ("#719'S DEFECT: the issue's author is judged by author_association", REVIEW,
     '                if (.user.type == "User" and (.user.login | IN($trusted[])))\n',
     '                if (.author_association | IN("OWNER", "MEMBER", "COLLABORATOR"))\n'),
    ("read access sets scope", REVIEW,
     'if [[ "$permission" == admin || "$permission" == write ]]; then',
     'if [[ "$permission" == admin || "$permission" == write || "$permission" == read ]]; then'),
    ("everybody's comments are scope", REVIEW,
     '[.[] | select(.user.type == "User" and (.user.login | IN($trusted[]))) | {body}]',
     "[.[] | {body}]"),
    ("a user named like the factory is the factory", REVIEW,
     '                  or (.user.type == "Bot" and .user.login == $factory) then\n',
     "                  or (.user.login == $factory) then\n"),
    ("a cached no is asked again", REVIEW,
     ".writes | select(. != null) | tostring'", ".writes // empty'"),
    ("a question that failed is a quiet no", REVIEW,
     '                echo "::warning::Could not ask whether $login can write',
     '                : "::warning::Could not ask whether $login can write'),
    ("a list of issues that cannot be read is no issue", REVIEW,
     """closing="$(jq -c '.closingIssuesReferences[]' context/pr.json)\"""",
     """closing="$(jq -c '.closingIssuesReferences[]' context/pr.json || true)\""""),

    # 4. what is published
    ("an inconclusive review is green: code with no issue merges", REVIEW,
     '          if [[ "$REVIEW_RESULT:$VERDICT" == "success:pass" ]]; then\n',
     '          if [[ "$REVIEW_RESULT" == success && "$VERDICT" != changes_requested ]]; then\n'),
    ("a review of an older head is published on the pull request", REVIEW,
     '            echo "A newer commit is available."\n            exit 1\n',
     '            echo "A newer commit is available."\n'),
    ("the model's Markdown is indented into a code block", REVIEW,
     'gsub("[\\u0000-\\u0008\\u000b-\\u001f]"; "")',
     'gsub("[\\u0000-\\u0008\\u000b-\\u001f]"; "") | split("\\n") | map("    " + .) | join("\\n")'),

    # 5. no pull request is left without a status
    ("the last job starts nothing for a head with no status", REVIEW,
     '          gh workflow run opus-semantic-review.yml --repo "$GITHUB_REPOSITORY" \\\n'
     '            -f pr="$PR_NUMBER" -f only_if_missing=true',
     '          : gh workflow run opus-semantic-review.yml --repo "$GITHUB_REPOSITORY" \\\n'
     '            -f pr="$PR_NUMBER" -f only_if_missing=true'),
    ("any status at all counts as the review's", REVIEW,
     """            | jq -r '[.[] | select(.context == "opus/semantic-review")][0]"""
     """.state // "none"')\"""",
     """            | jq -r '[.[]][0].state // "none"')\""""),
    ("a gap is chased for ever", REVIEW,
     "(( ATTEMPT >= 5 ))", "(( ATTEMPT >= 500 ))"),
    ("the review job is renamed, and the last job no longer finds it", REVIEW,
     "  review:\n    needs: target\n", "  review:\n    name: Opus review\n    needs: target\n"),
    ("a review cancelled after it started is read as replaced, and nobody answers", REVIEW,
     "            if (( ran == 0 )); then\n", "            if (( ran >= 0 )); then\n"),
    ("an event's run reviews a head that already has its review", REVIEW,
     "ONLY_IF_MISSING: ${{ github.event_name != 'workflow_dispatch' || inputs.only_if_missing }}",
     "ONLY_IF_MISSING: ${{ inputs.only_if_missing || false }}"),
    ("a review replaced while it waited starts a run that replaces the one waiting", REVIEW,
     '          if [[ "$REVIEW_RESULT" == cancelled ]]; then\n',
     '          if [[ "$REVIEW_RESULT" == never ]]; then\n'),
    ("a closed pull request is chased", REVIEW,
     """              .state == "open" and (.draft | not) and .head.repo.full_name == $repo' \\
              "$RUNNER_TEMP/now.json\"""",
     """              true' \\
              "$RUNNER_TEMP/now.json\""""),
    ("the last job is skipped when the review was cancelled", REVIEW,
     "    if: ${{ always() && needs.target.outputs.eligible == 'true' }}\n",
     "    if: ${{ needs.target.outputs.eligible == 'true' }}\n"),
    ("a run started to fill a gap reviews a head that already has its review", REVIEW,
     "            elif [[ \"$BY_CI\" != true ]] && (( statuses > 0 )); then\n              needed=false\n",
     "            elif [[ \"$BY_CI\" != true ]] && (( statuses > 0 )); then\n              needed=true\n"),
    ("a run started to fill a gap reviews a head the pull request has left", REVIEW,
     '            if [[ "$current" != "$HEAD_SHA" ]]; then\n              needed=false\n',
     '            if [[ "$current" != "$HEAD_SHA" ]]; then\n              needed=true\n'),
    ("a review that was not needed publishes `Review unavailable`", REVIEW,
     " && needs.review.outputs.needed != 'false' }}", " }}"),
    ("a refusal in a run the workflow started is an error, as if somebody had asked", REVIEW,
     "github.event_name == 'workflow_dispatch' && !inputs.only_if_missing && ",
     "github.event_name == 'workflow_dispatch' && "),
    ("a refusal in the run started for another pull request is an error", REVIEW,
     " && !inputs.started_by_workflow }}", " }}"),

    # 6. a backport names its issues itself
    ("#773'S DEFECT: a backport's body is not read, so it has no scope", REVIEW,
     '          if [[ "$base" != "$DEFAULT_BRANCH" ]]; then\n', "          if false; then\n"),
    ("the body is read into the default branch too, over GitHub's own list", REVIEW,
     '          if [[ "$base" != "$DEFAULT_BRANCH" ]]; then\n', "          if true; then\n"),
    ("a base that cannot be read is taken for the default branch's", REVIEW,
     '          if [[ -z "$base" || -z "$DEFAULT_BRANCH" ]]; then\n', "          if false; then\n"),
    ("a base that cannot be read is taken for a release branch, with no word", REVIEW,
     '            echo "::error::The review cannot tell whether',
     '            : "::error::The review cannot tell whether'),
    ("the step is not told the default branch", REVIEW,
     "          DEFAULT_BRANCH: ${{ github.event.repository.default_branch }}\n"
     "        run: |\n          mkdir context\n",
     "        run: |\n          mkdir context\n"),
    ("the pull request's base is not asked for", REVIEW,
     "closingIssuesReferences,baseRefName,baseRefOid > context/pr.json",
     "closingIssuesReferences,baseRefOid > context/pr.json"),
    ("a keyword in a code span names an issue", REVIEW,
     '              | gsub("`[^`\\n]*`"; " ")\n', ""),
    ("a keyword in a fenced block names an issue", REVIEW,
     '              | gsub("```[\\\\s\\\\S]*?```|~~~[\\\\s\\\\S]*?~~~"; " ")\n'
     '              | gsub("(```|~~~)[\\\\s\\\\S]*\\\\z"; " ")\n', ""),
    ("a keyword in a block nobody closed names an issue", REVIEW,
     '              | gsub("(```|~~~)[\\\\s\\\\S]*\\\\z"; " ")\n', ""),
    ("a fenced block hides every keyword after it", REVIEW,
     '              | gsub("```[\\\\s\\\\S]*?```|~~~[\\\\s\\\\S]*?~~~"; " ")\n', ""),
    ("a keyword inside another word names an issue", REVIEW,
     '[match("(?:^|[^\\\\w-])(?:close', '[match("(?:close'),
    ("a keyword after a hyphen names an issue", REVIEW,
     '[match("(?:^|[^\\\\w-])(?:close', '[match("(?:^|[^\\\\w])(?:close'),
    ("one of GitHub's keywords is not read", REVIEW,
     "|resolve[sd]?)", "|resolves?)"),
    ("a keyword with a colon is not read", REVIEW,
     "(?:[ \\\\t]*:)?[ \\\\t]+(?:#|", "[ \\\\t]+(?:#|"),
    ("a keyword names the number on the next line", REVIEW,
     "(?:[ \\\\t]*:)?[ \\\\t]+(?:#|", "(?:[ \\\\t]*:)?\\\\s+(?:#|"),
    ("the start of a longer word is read as a number", REVIEW,
     "(?<number>[1-9][0-9]{0,8})(?!\\\\w)", "(?<number>[1-9][0-9]{0,8})"),
    ("another repository's issue is scope", REVIEW,
     "                 | select(.repo == null or (.repo | ascii_downcase) == "
     "($repo | ascii_downcase))\n", ""),
    ("this repository's address in another case names nothing", REVIEW,
     "(.repo | ascii_downcase) == ($repo | ascii_downcase)", ".repo == $repo"),
    ("a body names any number of issues", REVIEW,
     "            if (( count > 10 )); then\n", "            if (( count > 1000 )); then\n"),
    ("the issues left out of a long list are dropped in silence", REVIEW,
     '              echo "::warning::#$PR_NUMBER names $count issues',
     '              : "::warning::#$PR_NUMBER names $count issues'),
    ("an issue linked and named is read twice", REVIEW,
     "              | unique_by(.number)[]')\"\n", "              | .[]')\"\n"),
    ("a pull request named with a keyword is its own scope", REVIEW,
     """              if jq -e 'has("pull_request")' "$RUNNER_TEMP/issue.json" """
     "> /dev/null; then\n",
     "              if false; then\n"),
    ("an issue that cannot be read stops the review without saying which", REVIEW,
     '                echo "::error::#$number, an issue of #$PR_NUMBER, could not be read',
     '                : "::error::#$number, an issue of #$PR_NUMBER, could not be read'),

    # 7. the diff is made here
    ("#882'S DEFECT: the diff is asked of GitHub, which refuses 301 files and an escape sequence",
     REVIEW,
     '          if ! git -C source --attr-source="$empty_tree" diff --no-ext-diff --no-textconv '
     '--no-color \\\n              --ignore-submodules=none --no-renames "$base_sha...$HEAD_SHA" '
     '> context/pr.diff 2> "$RUNNER_TEMP/diff.err"; then\n',
     '          if ! gh pr diff "$PR_NUMBER" --repo "$GITHUB_REPOSITORY" --color never '
     '> context/pr.diff 2> "$RUNNER_TEMP/diff.err"; then\n'),
    ("the checkout holds one commit, and no merge base", REVIEW,
     "          fetch-depth: 0\n", ""),
    ("the checkout leaves its credential in the tree's configuration", REVIEW,
     "          fetch-depth: 0\n          persist-credentials: false\n",
     "          fetch-depth: 0\n          persist-credentials: true\n"),
    ("the job that holds the Claude credential, and now every branch, can write to the repository",
     REVIEW, "      contents: read\n      issues: read\n",
     "      contents: write\n      issues: read\n"),
    ("what the base gained since is read as the pull request's", REVIEW,
     DIFF, DIFF.replace('"$base_sha...$HEAD_SHA"', '"$base_sha..$HEAD_SHA"')),
    ("the base commit is not asked for", REVIEW,
     "closingIssuesReferences,baseRefName,baseRefOid > context/pr.json",
     "closingIssuesReferences,baseRefName > context/pr.json"),
    ("a base that moved while the diff was collected is not noticed", REVIEW,
     "'.head.sha == $head and .base.sha == $base'", "'.head.sha == $head'"),
    ("a head that moved while the diff was collected is not noticed", REVIEW,
     "'.head.sha == $head and .base.sha == $base'", "'.base.sha == $base'"),
    ("a pull request that moved meanwhile is reviewed all the same", REVIEW,
     '            echo "The PR changed while the diff was being fetched."\n            exit 1\n',
     '            echo "The PR changed while the diff was being fetched."\n'),
    ("a branch, a ref or an option of git's is taken for the base commit", REVIEW,
     'if [[ ! "$base_sha" =~ ^[0-9a-f]{40}$ ]]; then', 'if [[ -z "$base_sha" ]]; then'),
    ("a base that is no commit id ends the step with no word", REVIEW,
     '            echo "::error::GitHub named no base commit',
     '            : "::error::GitHub named no base commit'),
    ("a base that is no commit id is compared all the same", REVIEW,
     'the workflow no longer reads the base commit."\n            exit 1\n',
     'the workflow no longer reads the base commit."\n'),
    ("git's refusal ends the step on git's own line, with no commit and nothing to do", REVIEW,
     '            echo "::error::The review could not compare',
     '            : "::error::The review could not compare'),
    ("a diff git could not make is reviewed all the same", REVIEW,
     'otherwise run the review again (gh workflow run opus-semantic-review.yml '
     '-f pr=$PR_NUMBER)."\n            exit 1\n',
     'otherwise run the review again (gh workflow run opus-semantic-review.yml '
     '-f pr=$PR_NUMBER)."\n'),
    ("the pull request's own .gitattributes hides its diff", REVIEW,
     DIFF, DIFF.replace('--attr-source="$empty_tree" ', "")),
    ("the pull request's own .gitmodules hides a submodule it moved or added", REVIEW,
     DIFF, DIFF.replace("--ignore-submodules=none ", "")),
    ("an external diff program runs", REVIEW, DIFF, DIFF.replace("--no-ext-diff ", "")),
    ("a textconv filter runs", REVIEW, DIFF, DIFF.replace("--no-textconv ", "")),
    ("the checkout's colours are written into the diff", REVIEW, DIFF,
     DIFF.replace("--no-color ", "")),

    # ── 8. a large pull request: every file named, and the cut said (#891) ──────────────────────
    ("THE DEFECT of #891: no file is named before the diff", REVIEW,
     AWK + " > context/pr-files.txt\n", AWK + " > /dev/null\n"),
    ("the list reads the base's gains as the pull request's", REVIEW,
     LISTING, LISTING.replace('"$base_sha...$HEAD_SHA"', '"$base_sha..$HEAD_SHA"')),
    ("the pull request's own .gitattributes hides its lines from the list", REVIEW,
     LISTING, LISTING.replace('--attr-source="$empty_tree" ', "")),
    ("the list lets the pull request's .gitmodules hide a submodule", REVIEW,
     LISTING, LISTING.replace("--ignore-submodules=none ", "")),
    ("the list reads a rename as one row, and its two listings fall apart", REVIEW,
     LISTING, LISTING.replace("--no-renames ", "")),
    ("the diff reads a rename as one file, and its count is not the list's", REVIEW,
     DIFF, DIFF.replace("--no-renames ", "")),
    ("a binary file is listed with counts it does not have", REVIEW,
     '($3 == "-" ? "binary" : "+" $3 " -" $4)', '"+" $3 " -" $4'),
    ("the list is cut like any other context file", REVIEW,
     "                cat \"$file\"\n                continue\n",
     "                head -c 16000 \"$file\"\n                continue\n"),
    ("the list comes after the diff", REVIEW,
     "context/pr-files.txt context/commits.txt context/checks.json context/pr.diff",
     "context/pr.diff context/pr-files.txt context/commits.txt context/checks.json"),
    ("a version pull request's diff is cut again", REVIEW,
     "                limit=150000\n", "                limit=80000\n"),
    ("a cut diff does not say how many of its files it shows", REVIEW,
     "printf '\\n[Diff truncated: %s of its %s files are shown, in full or in part. "
     "context/pr-files.txt names every file.]\\n' \"$shown\" \"$total\"",
     "printf '\\n[Context truncated]\\n'"),
    ("a cut diff counts the files of the whole diff as shown", REVIEW,
     "shown=\"$(head -c \"$limit\" \"$file\" | grep -c '^diff --git ' || true)\"",
     "shown=\"$(grep -c '^diff --git ' \"$file\" || true)\""),
    ("the review is not told what the list is for", REVIEW,
     "          context/pr-files.txt names every file the pull request changes, even when the\n",
     "          The diff may be truncated, even when the\n"),
]
