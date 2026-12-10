"""A provider switch reaches a judging role only when its project's `box.env` names it (#472),
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/472_a_provider_switch_reaches_a_judging_role_only_when_its_project_names_it.py

`_scrubbed_env` removed the AWS credentials of a project that does not name them, and left
`CLAUDE_CODE_USE_BEDROCK` / `CLAUDE_CODE_USE_VERTEX`, so a deployment-wide switch sent another
project's judging roles to a provider they had no credentials for. The claims, each a row:

  1. the worktree withholds a switch the project does not name;
  2. it keeps one the project names;
  3. the list is every switch the routes read: Bedrock, Vertex and Foundry (#245), and nothing the
     routes do not read. The rest of a provider's variables are withheld through
     `_PROVIDER_ROUTE_VARS` (#885), which
     `tests/test_a_providers_other_variables_reach_a_worktree_box_only_when_named.py` holds.
"""

TEST = "tests/test_a_provider_switch_reaches_a_judging_role_only_when_its_project_names_it.py"

WORKTREE = "beeverforge/adapters/sandbox/worktree.py"

MUTATIONS = [
    # 1. withheld
    ("TODAY'S DEFECT: the switches are not withheld", WORKTREE,
     " + _AGENT_CRED_VARS + _PROVIDER_SWITCH_VARS\n",
     " + _AGENT_CRED_VARS\n"),
    # 2. kept when named
    # ONE CUT ABOVE THE TWO LINES THAT KEEP A NAMED VARIABLE (2026-12-02). The loop skips it
    # (`if var not in kept:`) and the re-read through the credential store below puts it back
    # (`elif var in kept and found.value:`, where `lookup` falls back to the process variable), so
    # a cut of either line alone stays green (5 passed each, measured 2026-11-08): the other still
    # keeps the switch. Both read `kept`, so the row empties it.
    ("a switch the project names is withheld too", WORKTREE,
     "    kept = {v for v in keep if v}\n",
     "    kept = set()\n"),
    # 3. the list
    ("Foundry's switch is not on the list", WORKTREE,
     '_PROVIDER_SWITCH_VARS = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",\n'
     '                         "CLAUDE_CODE_USE_FOUNDRY")\n',
     '_PROVIDER_SWITCH_VARS = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")\n'),
    ("Vertex's switch is not on the list", WORKTREE,
     '_PROVIDER_SWITCH_VARS = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",\n',
     '_PROVIDER_SWITCH_VARS = ("CLAUDE_CODE_USE_BEDROCK",\n'),
    ("Bedrock's switch is not on the list", WORKTREE,
     '_PROVIDER_SWITCH_VARS = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",\n',
     '_PROVIDER_SWITCH_VARS = ("CLAUDE_CODE_USE_VERTEX",\n'),
    ("a switch the routes do not read is withheld", WORKTREE,
     '                         "CLAUDE_CODE_USE_FOUNDRY")\n',
     '                         "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_BASE_URL")\n'),
]
