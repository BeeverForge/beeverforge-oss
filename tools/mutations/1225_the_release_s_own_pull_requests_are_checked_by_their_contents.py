"""The release's own pull requests are checked by their contents, not by the model (#1225),
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1225_the_release_s_own_pull_requests_are_checked_by_their_contents.py

The nights of 2026-12-13 and 2026-12-15 stopped on the model's review of a pull request the
release had written itself. The claims:

  1. the review's job checks one of the release's own pull requests with the script, from this
     workflow's commit, and the model's steps do not run for it; its verdict is the job's;
  2. one of the release's own is the release App's bot, from a `version/<version>` branch of
     this repository, into the default branch, still at the head the review was started for,
     and that head is one GitHub says the App pushed (the security review of a946e14: `own`
     holds the shape of the notes, not their words); a record that cannot be read leaves the
     pull request to the model;
  3. it holds what the release writes, read from its merge base: the version lines as `declare`
     writes them, `info.version`, one new section of notes carrying each fragment it removes,
     those fragments removed; nothing more, whatever `.gitmodules` says, and nothing less;
  4. its title says a final version or the development version, its branch is that version's,
     and git is asked nothing about a base or a head that is not a commit id.
"""

TEST = "tests/test_the_release_s_own_pull_requests_are_checked_by_their_contents.py"
WORKFLOW_TEST = "tests/test_the_opus_review_runs_on_every_pull_request.py"
REVIEW = ".github/workflows/opus-semantic-review.yml"
SCRIPT = "scripts/nightly_release.py"

MUTATIONS = [
    # 1. the job
    ("#1225'S DEFECT: the model reviews the release's own pull request", REVIEW,
     "      - name: Review with Opus\n"
     "        if: steps.need.outputs.needed == 'true' && steps.own.outputs.own != 'true'\n",
     "      - name: Review with Opus\n        if: steps.need.outputs.needed == 'true'\n",
     WORKFLOW_TEST),
    ("the job's verdict is the model's alone", REVIEW,
     "      verdict: ${{ steps.own.outputs.verdict || steps.opus.outputs.verdict }}\n",
     "      verdict: ${{ steps.opus.outputs.verdict }}\n", WORKFLOW_TEST),
    ("the script's checkout leaves its credential behind", REVIEW,
     "          sparse-checkout-cone-mode: false\n          persist-credentials: false\n",
     "          sparse-checkout-cone-mode: false\n", WORKFLOW_TEST),
    # 2. which pull request is one of the release's own
    ("any author's pull request is one of the release's own", REVIEW,
     '              .user.login == $app and .user.type == "Bot" and .base.ref == $main\n',
     '              .user.type == "Bot" and .base.ref == $main\n', WORKFLOW_TEST),
    ("a person can be the release's bot", REVIEW,
     '              .user.login == $app and .user.type == "Bot" and .base.ref == $main\n',
     '              .user.login == $app and .base.ref == $main\n', WORKFLOW_TEST),
    ("a pull request into a release branch is one of the release's own", REVIEW,
     '              .user.login == $app and .user.type == "Bot" and .base.ref == $main\n',
     '              .user.login == $app and .user.type == "Bot"\n', WORKFLOW_TEST),
    ("a fork's pull request is one of the release's own", REVIEW,
     '              and .head.repo.full_name == $repo and (.head.ref | test("^version/[0-9A-Za-z.-]+$"))\'',
     '              and (.head.ref | test("^version/[0-9A-Za-z.-]+$"))\'', WORKFLOW_TEST),
    ("any branch of the App's is one of the release's own", REVIEW,
     '              and .head.repo.full_name == $repo and (.head.ref | test("^version/[0-9A-Za-z.-]+$"))\'',
     '              and .head.repo.full_name == $repo\'', WORKFLOW_TEST),
    ("a version branch may be named anything after `version/`", REVIEW,
     'test("^version/[0-9A-Za-z.-]+$")', 'test("^version/")', WORKFLOW_TEST),
    ("#1225'S SECURITY REVIEW: a head anybody pushed is checked without the model", REVIEW,
     "              .[0] | .after == $head and .actor.login == $app and .actor.type == \"Bot\"'",
     "              .[0] | .after == $head and .actor.type == \"Bot\"'", WORKFLOW_TEST),
    ("a person named as the bot pushed it", REVIEW,
     "              .[0] | .after == $head and .actor.login == $app and .actor.type == \"Bot\"'",
     "              .[0] | .after == $head and .actor.login == $app'", WORKFLOW_TEST),
    ("the App's push of another head counts", REVIEW,
     "              .[0] | .after == $head and .actor.login == $app and .actor.type == \"Bot\"'",
     "              .[0] | .actor.login == $app and .actor.type == \"Bot\"'", WORKFLOW_TEST),
    ("a record that cannot be read stops the review", REVIEW,
     '          if ! gh api "repos/$GITHUB_REPOSITORY/activity?ref=refs/heads/$branch&per_page=1" \\\n'
     '              > "$RUNNER_TEMP/pushed.json" 2> "$RUNNER_TEMP/pushed.err"; then\n',
     '          gh api "repos/$GITHUB_REPOSITORY/activity?ref=refs/heads/$branch&per_page=1" \\\n'
     '              > "$RUNNER_TEMP/pushed.json" 2> "$RUNNER_TEMP/pushed.err"\n          if false; then\n',
     WORKFLOW_TEST),
    ("a head the pull request has left is checked", REVIEW,
     '          if [[ "$(jq -r .head.sha "$RUNNER_TEMP/own.json")" != "$HEAD_SHA" ]]; then\n'
     '            echo "The PR changed while the review was starting."\n'
     '            exit 1\n'
     '          fi\n',
     "", WORKFLOW_TEST),
    # 3. what it holds
    ("a file the release does not write passes", SCRIPT,
     '        if path in writes and did == "M":\n',
     '        if path in writes or did == "M":\n'),
    ("a fragment added passes", SCRIPT,
     '        if final and did == "D" and path.parent == FRAGMENTS '
     'and _FRAGMENT.match(path.name):\n',
     '        if final and path.parent == FRAGMENTS and _FRAGMENT.match(path.name):\n'),
    ("a file the release writes may be left as it was", SCRIPT,
     "    for path in writes:\n        if path.as_posix() not in changed:\n",
     "    for path in writes:\n        if False:\n"),
    ("a version file may change more than its version line", SCRIPT,
     '                if changed.get(path.as_posix()) == "M" and \\\n',
     '                if False and \\\n'),
    ("the API's description may change more than its version", SCRIPT,
     '        elif after != {**before, "info": {**before["info"], "version": version}}:\n',
     '        elif after["info"]["version"] != version:\n'),
    ("an older section of the notes may change", SCRIPT,
     "        if len(after) <= len(intro) + len(older) or not after.startswith(intro) \\\n"
     "                or not after.endswith(older):\n",
     "        if len(after) <= len(intro) + len(older) or not after.startswith(intro):\n"),
    ("the new section may be headed by any version", SCRIPT,
     r'                    rf"## {re.escape(version)} \(\d{{4}}-\d{{2}}-\d{{2}}\)\n", section):',
     r'                    rf"## \S+ \(\d{{4}}-\d{{2}}-\d{{2}}\)\n", section):'),
    ("a fragment the notes leave out passes", SCRIPT,
     '                if f"({reference})" not in section:\n',
     '                if False:\n'),
    ("it is read from the base's tip, not the merge base", SCRIPT,
     '    start = run([*git, "merge-base", base, head]).strip()\n',
     '    start = base\n'),
    ("the pull request's `.gitmodules` hides a submodule", SCRIPT,
     '    listed = run([*git, "diff", "--name-status", "--no-renames", "--ignore-submodules=none", '
     '"-z",\n',
     '    listed = run([*git, "diff", "--name-status", "--no-renames", "-z",\n'),
    # 4. its title, its branch, its commits
    ("a candidate's title is one of the release's own", SCRIPT,
     '_DEVELOPMENT = re.compile(r"^\\d+\\.\\d+\\.\\d+\\.dev0$")\n',
     '_DEVELOPMENT = re.compile(r"^\\d+\\.\\d+\\.\\d+\\S*$")\n'),
    ("any branch is the version's", SCRIPT,
     '    if branch != f"version/{version}":\n', '    if False:\n'),
    ("git is asked about a name or an option", SCRIPT,
     "    if not _COMMIT.match(base) or not _COMMIT.match(head):\n", "    if False:\n"),
]
