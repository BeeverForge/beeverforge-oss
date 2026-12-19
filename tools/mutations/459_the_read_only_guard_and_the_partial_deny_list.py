"""The read-only guard and the partial deny list are stated against the pinned CLI (#459).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/459_the_read_only_guard_and_the_partial_deny_list.py
"""

TEST = "tests/test_agent_roles.py"
ROLES = "beeverforge/adapters/agent/roles.py"
CLAUDE = "beeverforge/adapters/agent/claude_code.py"

MUTATIONS = [
    ("the role table hides that --tools is the full guard", ROLES,
     "    claude   `--tools Read,Grep,Glob` is the full guard; `--disallowedTools` is a "
     "partial belt\n",
     "    claude   `--tools Read,Grep,Glob` + an explicit deny of the mutating set\n"),
    ("the deny list claims every pinned tool beyond the granted set", CLAUDE,
     '_MUTATING_TOOLS = ["Edit", "Write", "Bash", "NotebookEdit", "Task"]\n',
     '_MUTATING_TOOLS = ["Edit", "Write", "Bash", "NotebookEdit", "Task", "Workflow",\n'
     '                   "SendMessage", "CronCreate", "Skill", "WebFetch", "WebSearch"]\n'),
]
