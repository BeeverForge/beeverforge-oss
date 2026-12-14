"""Every event a workflow here triggers on is one GitHub runs here, and a merge reaches the
hotfix by its push to `main` (#1207), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1207_every_workflow_event_runs_here.py

GitHub blocks `pull_request_target` in a public repository without an Actions event policy, and
every run it blocks ends in `startup_failure`: from #982 on, no merge into `main` started the
hotfix its label asked for. The claims, each broken:

  the guard     no workflow names the blocked trigger, whichever form `on:` takes
  the merge     the run a merge makes is a push to `main`, in a group of its own per commit, and
                its pull request is the one merged into `main` whose merge made the pushed commit;
                a push no merge made, or a read that cannot be made, starts nothing silently
  the night     the night's count leaves a merge's push run out
  the review    `ci` runs when a draft is made ready, so the review follows it

`879_main_is_released_every_night.py` and `906_a_night_github_drops_a_run_of_is_released_all_the_same.py`
re-pin the rows this change moved.
"""

TEST = "tests/test_main_is_released_every_night.py"
GUARD = "tests/test_every_workflow_event_runs_here.py"
OPUS_TEST = "tests/test_the_opus_review_runs_on_every_pull_request.py"
SCRIPT = "scripts/nightly_release.py"
WORKFLOW = ".github/workflows/nightly-release.yml"
OPUS = ".github/workflows/opus-semantic-review.yml"
CI = ".github/workflows/ci.yml"

MUTATIONS = [
    # ── the guard ───────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: a merge's run is a `pull_request_target` run, which GitHub blocks", WORKFLOW,
     "  push:\n    branches: [main]\n\n",
     "  pull_request_target:\n    types: [closed]\n    branches: [main]\n\n", GUARD),

    ("the review listens for a draft made ready by the blocked trigger again", OPUS,
     "  workflow_run:\n    workflows: [ci]\n",
     "  pull_request_target:\n    types: [ready_for_review]\n  workflow_run:\n    workflows: [ci]\n",
     GUARD),

    ("the guard reads no `on:` written as a list", GUARD,
     "    if isinstance(on, list):\n        return {str(one) for one in on}\n",
     "    if isinstance(on, list):\n        return set()\n", GUARD),

    ("the guard reads no `on:` written as one name", GUARD,
     "    if isinstance(on, str):\n        return {on}\n",
     "    if isinstance(on, str):\n        return set()\n", GUARD),

    ("the guard knows no blocked event", GUARD,
     'BLOCKED_IN_A_PUBLIC_REPOSITORY = frozenset({"pull_request_target"})',
     "BLOCKED_IN_A_PUBLIC_REPOSITORY = frozenset()", GUARD),

    # ── the merge ───────────────────────────────────────────────────────────────────────────
    ("a tag or another branch's push is a merge's run", WORKFLOW,
     "  push:\n    branches: [main]\n\n",
     "  push:\n\n"),

    ("the run a merge makes is in one group for every commit, and a merge cancels a merge", WORKFLOW,
     "format('nightly-release-merge-{0}', github.sha)",
     "format('nightly-release-merge-{0}', 'all')"),

    ("the merge job asks about another commit than the pushed one", WORKFLOW,
     "      COMMIT: ${{ github.sha }}\n",
     "      COMMIT: ${{ github.event.before }}\n"),

    ("any pull request the commit belongs to is the merge's", SCRIPT,
     '                and one.get("merge_commit_sha") == sha]\n',
     "                ]\n"),

    ("a pull request merged into a release branch is the merge into `main`", SCRIPT,
     'if one.get("merged_at") and (one.get("base") or {}).get("ref") == "main"\n',
     'if one.get("merged_at")\n'),

    ("a pull request read that failed is no merge, and the run ends green", SCRIPT,
     "    except (Stop, ValueError, TypeError, KeyError, AttributeError) as error:\n"
     "        raise Stop(f\"the pull request whose merge made commit",
     "    except (Stop, ValueError, TypeError, KeyError, AttributeError) as error:\n"
     "        return None\n        raise Stop(f\"the pull request whose merge made commit"),

    ("what is not a commit is asked about", SCRIPT,
     '    if not _COMMIT.fullmatch(sha or ""):\n',
     "    if False:\n"),

    ("with no label set a push still asks the API", SCRIPT,
     "    run = run or _command\n    if not label.strip():\n        return \"\", None, None\n",
     "    run = run or _command\n    if False:\n        return \"\", None, None\n"),

    ("a push no merge made asks about a pull request anyway", SCRIPT,
     "    if pull is None:\n        return \"\", None, None\n",
     "    if pull is None:\n        pull = 7\n"),

    ("the command does not say which pull request started the hotfix", SCRIPT,
     "\\nissue={issue or ''}\\npull={pull}\" if why",
     "\\nissue={issue or ''}\" if why"),

    # ── the night ───────────────────────────────────────────────────────────────────────────
    ("the night's count reads the jobs of a merge's push run", SCRIPT,
     'MERGE_EVENTS = ("push", "pull_request_target")',
     'MERGE_EVENTS = ("pull_request_target",)'),

    # ── the review ──────────────────────────────────────────────────────────────────────────
    ("`ci` does not run when a draft is made ready, so the review never does", CI,
     "    types: [opened, synchronize, reopened, ready_for_review]\n",
     "    types: [opened, synchronize, reopened]\n", OPUS_TEST),
]
