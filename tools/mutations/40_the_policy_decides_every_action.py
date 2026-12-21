"""#40 — the policy decides every action, no row checks may_act, every transport is held to it."""

TEST = "tests/test_the_policy_decides_every_action.py"
POLICY = "beeverforge/policy/vocabulary.py"
PERFORM = "beeverforge/actions/__init__.py"
CATALOG = "beeverforge/actions/catalog.py"
APP = "beeverforge/api/app.py"
CLI = "beeverforge/cli.py"
AUTHZ = "beeverforge/policy/authz.py"

MUTATIONS = [
    ("the policy scope is named factory again", POLICY, 'FLOOR = "floor"', 'FLOOR = "factory"',
     TEST + "::test_the_only_area_names_are_floor_and_product"),
    ("perform stops asking the policy", PERFORM,
     "        decision = authz.may(subject, action=found, project=project_grants, "
     "env=os.environ)\n",
     "        decision = authz.Decision(True, '')\n",
     TEST + "::test_perform_asks_the_policy_for_every_catalogued_action"),
    ("perform stops refusing", PERFORM,
     "        if not decision.allowed and not _old_way_approval(found, by, params):\n",
     "        if False and not decision.allowed and not _old_way_approval(found, by, params):\n",
     TEST + "::test_every_transport_that_builds_an_actor_is_held_to_the_policy"),
    ("the old approver login and password no longer reach their row",
     PERFORM, "        if not decision.allowed and not _old_way_approval(found, by, params):\n",
     "        if not decision.allowed:\n",
     TEST + "::test_an_old_way_approval_reaches_the_row_when_the_credential_holds_admin_not_"
     "approver"),
    ("a new place builds an actor outside the enumerated transports", "beeverforge/doctor.py",
     "from __future__ import annotations\n",
     "from __future__ import annotations\n\n\ndef _unlisted_actor():\n"
     "    from beeverforge.actions.base import Actor\n    return Actor(id=\"x\")\n",
     TEST + "::test_every_place_that_builds_an_actor_is_enumerated_and_carries_its_roles_or_"
     "subject"),
    ("a cli credential is granted every role without carrying one", AUTHZ,
     "    roles: set[str] = set(getattr(subject, \"roles\", ()) or ())\n",
     "    roles: set[str] = set(getattr(subject, \"roles\", ()) or ())\n"
     "    if str(getattr(subject, \"via\", \"\")) == \"cli\":\n        roles.update(ROLES)\n",
     "tests/test_the_readiness_check_runs_the_restore.py::"
     "test_the_restore_is_the_shell_s_alone"),
    ("the kernel reads its environment again", AUTHZ,
     "    source = env if env is not None else {}\n",
     "    import os as _os\n    source = _os.environ\n",
     "tests/test_kernel_names_no_vendor.py::test_the_kernel_reads_no_environment"),
    ("a catalogue row checks may_act again", CATALOG, "NOT_MOVED: tuple[str, ...] = ()",
     "def _rechecked_by_the_row():\n    return may_act()\n\n\nNOT_MOVED: tuple[str, ...] = ()",
     TEST + "::test_no_catalogue_row_checks_may_act_or_imports_the_policy"),
    ("the panel sets admin=True for every admitted caller", APP,
     "    admin = any(authz.satisfies(role, ADMIN) for role in roles)",
     "    admin = True",
     "tests/test_a_shared_credential_is_who_it_is.py::"
     "test_a_shared_credential_acts_with_its_own_scope_whether_or_not_it_sends_a_label"),
    ("the CLI actor stops arriving as break-glass", CLI,
     '    return act_layer.Actor(id=who, display=who, via="cli", admin=True,\n'
     '                           roles=frozenset(ROLES))\n',
     '    return act_layer.Actor(id=who, display=who, via="panel", admin=False,\n'
     '                           roles=frozenset())\n',
     TEST + "::test_the_cli_is_the_break_glass_path_that_outranks_every_gate"),
]
