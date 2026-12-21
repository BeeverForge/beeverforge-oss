"""#525, proven by breaking it: a read-only pass that writes a git hook or the repository's git
configuration is held.

The guard is `tests/test_a_read_only_pass_that_writes_in_the_git_directory_is_held.py`; the rest of
the mark is held by `788_a_kimi_planner_that_writes_holds_the_job.py`.
"""

TEST = "tests/test_a_read_only_pass_that_writes_in_the_git_directory_is_held.py"

PASS = "beeverforge/orchestrator/read_only_pass.py"
WORKTREE = "beeverforge/adapters/sandbox/worktree.py"


def _t(name: str) -> str:
    return f"{TEST}::{name}"


A_HOOK = _t("test_a_planner_that_writes_a_hook_holds_the_job_naming_it[worktree]")
CHANGED = _t("test_a_planner_that_changes_a_hook_setup_left_holds_the_job[{}]")
BOTH = _t("test_a_hook_is_seen_in_both_places_git_could_run_one_from")
A_KEY = _t("test_a_planner_that_sets_a_local_key_holds_the_job[worktree-{}]")
WHERE = _t("test_the_configuration_is_read_wherever_git_reads_it[{}]")
ENDINGS = _t("test_a_repository_that_refuses_line_ending_changes_can_still_be_read")
ANOTHER = _t("test_another_jobs_start_changes_nothing_the_mark_reads")

_HOOKS = "    for a, b in ((before.own_hooks, after.own_hooks), (before.hooks, after.hooks)):\n"

MUTATIONS = [
    ("a changed hook is not said", PASS, _HOOKS, "    for a, b in ():\n", A_HOOK),
    ("the repository's own hooks directory is not read when another one is named", PASS,
     _HOOKS, "    for a, b in ((before.hooks, after.hooks),):\n", BOTH),
    ("the hooks directory `core.hooksPath` names is not read", PASS,
     _HOOKS, "    for a, b in ((before.own_hooks, after.own_hooks),):\n", BOTH),
    ("a hook that becomes executable is not a change", PASS,
     "-c core.fileMode=true add", "add", CHANGED.format("its-mode")),
    ("a hook whose name the person's git ignores is not read", PASS,
     "add -Af .); }", "add -A .); }", CHANGED.format("its-text")),
    ("a changed configuration is not said", PASS,
     "    if before.config != after.config:\n", "    if False:\n",
     A_KEY.format("core.hooksPath")),
    ("only `core.hooksPath` is read, not every local key", PASS,
     "git config -z --local --includes --show-origin --list;",
     "git config --local core.hooksPath;", A_KEY.format("alias.st")),
    ("an included file is not read", PASS,
     "--local --includes --show-origin", "--local --no-includes --show-origin",
     WHERE.format("an-included-file")),
    ("the worktree's own configuration is not read", PASS,
     """[ ! -f "$c" ] || '""", """true || '""", WHERE.format("the-worktrees-own")),
    ("a repository that refuses line-ending changes cannot be read for its hooks", PASS,
     "-c core.autocrlf=false -c", "-c", ENDINGS),
    ("a job's start writes its upstream where another job's pass is watched", WORKTREE,
     '"add", "--no-track", "-b"', '"add", "-b"', ANOTHER),
]
