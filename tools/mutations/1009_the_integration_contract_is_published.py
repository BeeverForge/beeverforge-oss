"""#1009, proven by breaking it: the integration contract each release publishes.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/1009_the_integration_contract_is_published.py
"""

TEST = "tests/test_the_integration_contract_is_published.py"

CONTRACT = "beeverforge/api/contract.py"
ASSEMBLY = "scripts/collect-release-assets.sh"
WORKFLOW = ".github/workflows/release.yml"
NIGHT = "scripts/nightly_release.py"
NIGHT_TEST = "tests/test_main_is_released_every_night.py"
OWN_TEST = "tests/test_the_release_s_own_pull_requests_are_checked_by_their_contents.py"
ADDRESSING = "beeverforge/product/addressing.py"
DELIVERY = "beeverforge/observability/delivery.py"
ENVIRON = "beeverforge/environ.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # ── every entry of the part's scope is in the generated file ─────────────────────────────────
    ("an action is left out of the contract", CONTRACT,
     '    for name, spec in sorted(actions.CATALOG.items()):\n        listed[name] = {',
     '    for name, spec in sorted(actions.CATALOG.items()):\n        continue\n'
     '        listed[name] = {'),
    ("an action's required and optional parameters are dropped", CONTRACT,
     '            "required": list(spec.required),\n'
     '            "optional": list(spec.optional),',
     '            "required": [],\n'
     '            "optional": [],'),
    ("an action's refusal reasons are dropped", CONTRACT,
     '            "refusals": list(actions.reasons(name)),',
     '            "refusals": [],'),
    ("a parameter added to an action in the catalogue is not named by the committed file",
     CATALOG,
     '            name="resume",\n'
     '            summary="tell a parked job to carry on — optionally picking one of the options it "\n'
     '                    "offered",\n'
     '            run=_resume,\n'
     '            refuses=(NOT_FOUND, CONFLICT, UNAVAILABLE, FAILED),\n'
     '            required=("project", "issue"),',
     '            name="resume",\n'
     '            summary="tell a parked job to carry on — optionally picking one of the options it "\n'
     '                    "offered",\n'
     '            run=_resume,\n'
     '            refuses=(NOT_FOUND, CONFLICT, UNAVAILABLE, FAILED),\n'
     '            required=("project", "issue", "planted"),'),
    ("the GET API paths are left out", CONTRACT,
     '    return sorted(path for path, ops in document()["paths"].items() if "get" in ops)',
     '    return []'),
    ("a published read model is left out of the registry", CONTRACT,
     '    ("beeverforge.observability.board_publication", "MODEL"),\n', ""),
    ("a published read model added to the code without the contract is not caught", DELIVERY,
     "", 'MODEL = "planted"\n'),
    ("the actions route serves parameters the contract does not have", "beeverforge/api/app.py",
     '        {"name": s.name, "summary": s.summary, "required": list(s.required),\n'
     '         "optional": list(s.optional), "needs_admin": s.needs_admin,',
     '        {"name": s.name, "summary": s.summary, "required": list(s.required),\n'
     '         "optional": [], "needs_admin": s.needs_admin,'),
    ("the credential names are left out", CONTRACT,
     '    credentials = sorted(name for name in read if environ.holds_a_credential(name))',
     "    credentials = []"),
    ("a credential name added to the code without the file is not caught", ENVIRON,
     "", '_PLANTED = os.environ.get("PLANTED_CREDENTIAL_TOKEN")\n'),
    ("the environment names are left out", CONTRACT,
     '    environment = sorted(name for name in read if not environ.holds_a_credential(name))',
     "    environment = []"),
    ("an addressing rule is left out", CONTRACT,
     '        "rules": {reason: addressing.RULE_MEANS[reason] for reason in addressing.REASONS},',
     '        "rules": {},'),
    ("an addressing rule added without its meaning is not caught", ADDRESSING,
     "REASONS = (DIRECT, ASKED, MENTION, REPLY)",
     'REASONS = (DIRECT, ASKED, MENTION, REPLY, "planted")'),

    # ── the check refuses a drift, and says how to write the file again ─────────────────────────
    ("the check passes a file whose action parameter changed", CONTRACT,
     "        if committed != expected:", "        if False:"),
    ("the check's refusal does not name the command that writes it again", CONTRACT,
     '            print(f"{target} is not what the code generates. Write it again with:\\n\\n"\n'
     '                  f"    {COMMAND}\\n", file=sys.stderr)',
     '            print(f"{target} differs.\\n", file=sys.stderr)'),

    # ── the tool answers what a release has ─────────────────────────────────────────────────────
    ("the tool answers yes for a parameter the action does not take", CONTRACT,
     "    if param not in (*required, *optional):", "    if False:"),

    # ── the release attaches it and checks it before publishing ────────────────────────────────
    ("the release assembly does not attach the contract", ASSEMBLY,
     'cp docs/reference/integration-contract.json "$dist/"\n', ""),
    ("the release workflow never runs the contract check", WORKFLOW,
     "        run: python -m beeverforge.api.contract --check",
     "        run: python -m beeverforge.api.contract"),

    # ── the version pull request regenerates it, and its own review reads that ──────────────────
    ("the version pull request does not regenerate the integration contract", NIGHT,
     '    run([sys.executable, "-m", "beeverforge.api.openapi"])\n'
     '    run([sys.executable, "-m", "beeverforge.api.contract"])\n',
     '    run([sys.executable, "-m", "beeverforge.api.openapi"])\n', NIGHT_TEST),
    ("the version pull request does not stage the integration contract", NIGHT,
     '    paths = [str(PYPROJECT), str(PACKAGE), str(OPENAPI), str(CONTRACT)]\n',
     '    paths = [str(PYPROJECT), str(PACKAGE), str(OPENAPI)]\n', NIGHT_TEST),
    ("the release's own check refuses the integration contract the version pull request writes",
     NIGHT,
     '    writes = [PYPROJECT, PACKAGE, OPENAPI, CONTRACT, *([CHANGELOG] if final else [])]\n',
     '    writes = [PYPROJECT, PACKAGE, OPENAPI, *([CHANGELOG] if final else [])]\n', OWN_TEST),
    ("the release's own check passes an integration contract changed beyond its release", NIGHT,
     '        elif after != {**before, "release": version}:\n',
     '        elif False:\n', OWN_TEST),

    # ── the whole-tree guards account for the contract command ──────────────────────────────────
    ("the environment guard loses the contract tool's row, so its entry reads as unaccounted",
     "tests/test_an_openfactory_environment_is_read_under_its_new_names.py",
     '    "api/contract.py": "writes the integration contract from a checkout",\n',
     "", "tests/test_an_openfactory_environment_is_read_under_its_new_names.py"),
    ("the log guard loses the contract tool's rows, so its writes read as past the log",
     "tests/test_the_logs_can_be_json_lines_that_say_the_project.py",
     '    "beeverforge/api/contract.py": {\n'
     '        "main": "`python -m beeverforge.api.contract`, which writes or checks the integration "\n'
     '                "contract from a checkout",\n'
     '        "_answer": "`--has-action`, answered to a terminal by the same command"},\n',
     "", "tests/test_the_logs_can_be_json_lines_that_say_the_project.py"),
]
