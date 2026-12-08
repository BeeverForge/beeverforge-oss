"""`box prove` names a provider switch this machine sets and the box withholds (#472), proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/472_the_proof_names_a_provider_switch_the_box_withholds.py

The worktree box hands the harness a provider switch only when the project's `box.env` names it,
and `box prove` reads its route from this machine's environment. On a box that runs no image the
`harness auth` station passed a route whose switch the box withheld, with the sentence written for
a token variable ("this box needs none … if one IS set the harness uses it"). The claims, each a
row:

  1. a switch the route requires and the box does not hold is named, with `box.env`;
  2. as an advisory finding, so another project's switch does not refuse this project's pickup;
  3. only on a box that runs no image: an isolating box still fails for it;
  4. only for a provider switch: a missing token variable is still proven on the login;
  5. only when the switch is absent: one that reaches the box is a complete route;
  6. a harness that cannot sign in is told of the switch before the login;
  7. the test reads the real worktree box: with the scrub's own change cut, the box hands the
     switch over and the proof has nothing to name.
"""

TEST = "tests/test_the_proof_names_a_provider_switch_the_box_withholds.py"

PROVE = "beeverforge/box_prove.py"
WORKTREE = "beeverforge/adapters/sandbox/worktree.py"

MUTATIONS = [
    # 1. named
    ("THE DEFECT: a withheld switch is passed with the login sentence", PROVE,
     "                else _withheld_not_in(route, present, worker))\n",
     "                else [])\n"),
    # 1b. a variable set on the worker and not in the box (#885)
    ("a provider variable set on the worker and withheld by the box is not named", PROVE,
     "    names += [n for n in withheld\n",
     "    names += [n for n in ()\n"),
    # 1c. the box is asked about it (#885)
    ("the box is not asked about the variables only the worker sets", PROVE,
     "    present = p.env_in_box(_route_names(route) + _withheld_set_on(worker, route))\n",
     "    present = p.env_in_box(_route_names(route))\n"),
    # 1d. one that reaches the box is not named (#885)
    ("a worker variable that reaches the box is called withheld", PROVE,
     "              if (worker.get(n) or \"\").strip() and n not in held]\n",
     "              if (worker.get(n) or \"\").strip()]\n"),
    # 2. advisory, not a failure
    ("another project's switch refuses this project's pickup", PROVE,
     'f"machine, or with a token variable that reaches it",\n            advisory=True))\n',
     'f"machine, or with a token variable that reaches it",\n            advisory=False))\n'),
    # 3. only where the box runs no image
    ("an isolating box is given the advisory in place of its failure", PROVE,
     "    withheld = ([] if p.honours_image or present is None\n",
     "    withheld = ([] if present is None\n"),
    # 4. only a provider switch
    ("a missing token variable is read as a withheld switch", PROVE,
     "    names = [name for group in wanted for name in group if name in withheld]\n",
     "    names = [name for group in wanted for name in group]\n"),
    # 5. only when it is absent
    ("a switch that reaches the box is called withheld", PROVE,
     "    wanted = [group for group in route.requires if not held.intersection(group)]\n",
     "    wanted = list(route.requires)\n"),
    # 6. the station that fails names it
    ("a harness that cannot sign in is sent to the login alone", PROVE,
     "            if withheld:\n",
     "            if False:\n"),
    # 7. the real box
    ("the box hands over a switch the project does not name", WORKTREE,
     " + _AGENT_CRED_VARS + _PROVIDER_SWITCH_VARS\n",
     " + _AGENT_CRED_VARS\n"),
]
