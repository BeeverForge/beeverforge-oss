"""Cut each place the sizer's size bucket and range of turns is defined, parsed and recorded (#509).

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/509_the_sizer_states_a_size_and_a_range_of_turns.py
"""

TEST = "tests/test_the_sizer_states_a_size_and_a_range_of_turns.py"

_ACTS = "beeverforge/runtime/temporal/activities.py"
_BASE = "beeverforge/adapters/agent/base.py"
_TECHLEAD = "beeverforge/adapters/agent/techlead.py"
_REHEARSAL = "beeverforge/runtime/rehearsal.py"
_SIZER = "beeverforge/org_defaults/roles/sizer.md"

MUTATIONS = [
    ("the xs boundary is no longer a share of the budget",
     _SIZER,
     "- `xs` — under 10% of the budget.",
     "- `xs` — the smallest change."),
    ("the xs bucket loses its worked example",
     _SIZER,
     "Example: with a budget of 400 turns, a one-line fix",
     "With a budget of 400 turns, a one-line fix"),
    ("the verdict schema asks for no size",
     _SIZER,
     '  "size": "xs" | "s" | "m" | "l",\n',
     '  "size": "small",\n'),
    ("the effort budget is not put in the sizer's context",
     _REHEARSAL,
     '    ctx.effort_budget_turns = getattr(manifest, "effort_budget_turns", None)\n',
     "    ctx.effort_budget_turns = None\n"),
    ("the claude sizer's brief omits the effort budget",
     _BASE,
     "    parts += effort_budget_section(context)\n",
     "    pass\n"),
    ("a harness without a sizer of its own omits the effort budget",
     _TECHLEAD,
     "    parts += effort_budget_section(context)\n",
     "    pass\n"),
    ("an absent size is defaulted to m",
     _ACTS,
     "    if raw is None:\n        return None\n"
     '    code = raw.strip().lower() if isinstance(raw, str) else ""\n',
     "    if raw is None:\n        return \"m\"\n"
     '    code = raw.strip().lower() if isinstance(raw, str) else ""\n'),
    ("an unknown size bucket is accepted",
     _ACTS,
     "    if code in _SIZE_BUCKETS:\n        return code\n",
     "    if code:\n        return code\n"),
    ("a range whose low is above its high is accepted",
     _ACTS,
     "        elif low > high:\n"
     '            reason = f"low {low} is above high {high}"\n',
     '        elif False:\n            reason = ""\n'),
    ("a range whose numbers are not whole ints is accepted",
     _ACTS,
     "        if type(low) is not int or type(high) is not int:\n"
     '            reason = "low and high must be whole numbers of turns"\n',
     '        if False:\n            reason = "low and high must be whole numbers of turns"\n'),
    ("a range above the maximum high is accepted",
     _ACTS,
     "        elif high > _MAX_EXPECTED_TURNS:\n"
     '            reason = f"high is above {_MAX_EXPECTED_TURNS} turns"\n',
     '        elif False:\n            reason = ""\n'),
    ("the refused size is not logged",
     _ACTS,
     '    activity.logger.warning("BEEVERFORGE_SIZER_SIZE_REFUSED %r is not one of xs, s, m, '
     'l — "\n'
     '                            "recorded as absent", str(raw)[:40])\n',
     "    pass\n"),
    ("the refused range is not logged",
     _ACTS,
     '        activity.logger.warning("BEEVERFORGE_SIZER_TURNS_REFUSED expected_turns %s — '
     'recorded as "\n'
     '                                "absent", reason)\n',
     "        pass\n"),
    ("a valid size is not recorded",
     _ACTS,
     '    if verdict.size:\n        facts["size"] = verdict.size\n',
     '    if False:\n        facts["size"] = verdict.size\n'),
    ("a valid range is not recorded",
     _ACTS,
     '    if verdict.expected_turns:\n'
     '        facts["expected_turns"] = dict(verdict.expected_turns)\n',
     '    if False:\n        facts["expected_turns"] = dict(verdict.expected_turns)\n'),
]
