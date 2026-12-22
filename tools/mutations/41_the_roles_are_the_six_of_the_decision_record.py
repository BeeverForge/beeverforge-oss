"""#41 — the six roles of the record are declared on every row and mapped by every provider."""

TEST = "tests/test_the_roles_are_the_six_of_the_decision_record.py"
VOCAB = "beeverforge/actions/base.py"
CATALOG = "beeverforge/actions/catalog.py"
LOCAL = "beeverforge/identity/local.py"
OIDC = "beeverforge/identity/oidc.py"
AUTHZ = "beeverforge/policy/authz.py"
PERFORM = "beeverforge/actions/__init__.py"
APP = "beeverforge/api/app.py"
CLI = "beeverforge/cli.py"
REGISTRY = "beeverforge/registry.py"

MUTATIONS = [
    ("a catalogue row declares no role", CATALOG,
     '    if spec.installation:\n        return "admin"\n',
     '    if spec.name == "resume":\n        return ""\n'
     '    if spec.installation:\n        return "admin"\n',
     TEST + "::test_every_row_declares_a_role_and_every_installation_row_needs_admin"),
    ("an installation row asks for an operator instead of an admin", CATALOG,
     '    if spec.installation:\n        return "admin"\n',
     '    if spec.name == "people_invite":\n        return "operator"\n'
     '    if spec.installation:\n        return "admin"\n',
     TEST + "::test_every_row_declares_a_role_and_every_installation_row_needs_admin"),
    ("a local product row loses its requester role", LOCAL,
     'via="local", groups=(PRODUCT_GROUP,), roles=(REQUESTER,))',
     'via="local", groups=(PRODUCT_GROUP,))',
     TEST + "::test_each_identity_provider_maps_its_groups_onto_the_roles"),
    ("the OIDC provider stops mapping its groups onto roles", OIDC,
     "        for group in groups:\n            roles += roles_from_group(group)\n",
     "        for group in groups:\n            roles += ()\n",
     TEST + "::test_each_identity_provider_maps_its_groups_onto_the_roles"),
    ("a project's admins stop granting the operator role", AUTHZ,
     "    if any(str(a) in names for a in (getattr(project, \"admins\", None) or ())):\n"
     "        roles.add(OPERATOR)\n",
     "    if False:\n        roles.add(OPERATOR)\n",
     TEST + "::test_per_project_lists_keep_working_as_lists_of_role_holders"),
    ("a role refusal no longer names the role", PERFORM,
     "            return refused(DENIED, decision.why, reason=NOT_ROLE, role=found.role)",
     "            return refused(DENIED, \"not allowed\", reason=NOT_ROLE, role=found.role)",
     TEST + "::test_a_credential_without_the_role_is_refused_naming_the_role"),
    ("the API catalogue lists no role", APP,
     '"optional": list(s.optional), "needs_admin": s.needs_admin, "role": s.role,',
     '"optional": list(s.optional), "needs_admin": s.needs_admin, "role": "",',
     TEST + "::test_the_catalogue_and_the_command_line_list_each_rows_role"),
    ("the command line prints no role", CLI,
     '        typer.echo(f"{entry.name:<30}{entry.role:<14}{takes:<44}{entry.summary}{mark}")',
     '        typer.echo(f"{entry.name:<30}{entry.role[:0]:<14}{takes:<44}{entry.summary}{mark}")',
     TEST + "::test_the_catalogue_and_the_command_line_list_each_rows_role"),
    ("whoami lists no roles", APP,
     '            "roles": sorted(authz.roles_of(subject, env=os.environ)),',
     '            "roles": [],',
     TEST + "::test_whoami_lists_the_roles_of_the_credential_asking"),
    ("an anonymous credential matches a grant by group name", AUTHZ,
     '    if not getattr(subject, "known", bool(getattr(subject, "id", ""))):\n'
     "        return set()\n",
     "",
     TEST + "::test_an_anonymous_credential_cannot_match_a_group_named_grant"),
    ("a project's roles map grants nothing", AUTHZ,
     "    if isinstance(by_role, dict):\n",
     "    if False and isinstance(by_role, dict):\n",
     TEST + "::test_a_projects_roles_map_grants_the_roles_it_names"),
    ("a project with no roles writes an empty roles key", REGISTRY,
     "    if not dumped.get(\"roles\"):\n        dumped.pop(\"roles\", None)\n",
     "",
     TEST + "::test_a_projects_registry_entry_writes_roles_only_when_it_grants_some"),
    ("a role does not belong to its row's scope", CATALOG,
     '    if spec.name in _APPROVER_ROWS:\n        return "approver"\n',
     '    if spec.name in _APPROVER_ROWS or spec.name == "product_say":\n'
     '        return "approver"\n',
     TEST + "::test_every_rows_role_belongs_to_its_scope"),
    ("a board token logs no deprecation line", LOCAL,
     "    def _board_token_deprecated(self) -> None:\n",
     "    def _board_token_deprecated(self) -> None:\n        return\n",
     TEST + "::test_a_board_token_says_it_is_deprecated"),
    ("people invite deprecates the product option too", CLI,
     "    if board:\n"
     '        typer.echo("people invite: --board is deprecated for one release.", err=True)\n',
     "    if product or board:\n"
     '        typer.echo("people invite: --board is deprecated for one release.", err=True)\n',
     TEST + "::test_people_invite_deprecates_only_the_board_option"),
    ("the front end contract still names not_admin", "docs/reference/the-front-end-api.md",
     "`not_role`", "`not_admin`",
     TEST.replace("test_the_roles_are_the_six_of_the_decision_record.py",
                  "test_the_policy_decides_every_action.py") + "::test_the_front_end_contract_"
     "names_the_role_refusal_and_the_role_fields"),
]
