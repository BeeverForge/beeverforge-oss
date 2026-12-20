"""#1299, second part, proven by breaking it: the doctor says what a project's forge cannot do."""

TEST = "tests/test_the_doctor_says_what_the_factory_cannot_do_on_this_forge.py"

DOCTOR = "beeverforge/doctor.py"
CONTRACT = "tests/test_every_forge_capability_is_held_by_a_contract_test.py"

MUTATIONS = [
    ("the doctor prints no list", DOCTOR,
     '+ "; ".join(CAPABILITIES[name].what for name in missing)\n', '+ ""\n'),
    ("a manifest that asks for what is missing gets no note", DOCTOR,
     "    asked_for = [CAPABILITIES[name] for name in missing if wanted.get(name)]\n",
     "    asked_for = []\n"),
    ("the note is given for what the forge offers", DOCTOR,
     "    asked_for = [CAPABILITIES[name] for name in missing if wanted.get(name)]\n",
     "    asked_for = [CAPABILITIES[name] for name, on in wanted.items() if on]\n"),
    ("an adapter with no declaration is not told apart", DOCTOR,
     "    if not declared:\n        said += ", "    if False:\n        said += "),
    ("a forge that cannot be built is a second failure", DOCTOR,
     '        return Finding("forge_limits", True,\n                       f"not read: ',
     '        return Finding("forge_limits", False,\n                       f"not read: '),
    ("the doctor never asks", DOCTOR, "        forge_limits=_forge_limits_probe,\n", ""),
    ("the table in the document is out of date", "docs/operations.md",
     "| run a failed build again | yes | yes |", "| run a failed build again | yes | no |"),
    ("a named contract test is emptied while the map still names it",
     "tests/test_the_doctor_names_the_gates_only_a_person_settles.py",
     '    assert merge_gates_of(f, "main") == []\n', "    pass\n",
     CONTRACT),
    ("a named contract test is rewritten to assert a constant",
     "tests/test_the_doctor_names_the_gates_only_a_person_settles.py",
     '    assert merge_gates_of(f, "main") == []\n', "    assert True\n",
     CONTRACT),
    ("a named contract test drives only a double instead of the real adapter",
     "tests/test_a_hold_at_the_merge_names_its_pull_request.py",
     '    assert GitHubForge("acme/app", token="t").pr_ended_by(pr=PR) == who\n',
     '    assert SimpleNamespace(pr_ended_by=lambda pr: who).pr_ended_by(pr=PR) == who\n',
     CONTRACT),
    ("the closing verdict does not repeat the note", "beeverforge/cli.py",
     '                typer.echo(f"  · {line[\'note\']}")\n', "                pass\n"),
    ("a forge row builds another adapter while the map names the old class",
     "beeverforge/adapters/forge/registry.py",
     '    "github": _github,\n', '    "github": _local,\n', CONTRACT),
]
