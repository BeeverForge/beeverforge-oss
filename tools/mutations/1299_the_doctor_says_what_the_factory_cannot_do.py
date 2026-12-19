"""#1299, second part, proven by breaking it: the doctor says what a project's forge cannot do."""

TEST = "tests/test_the_doctor_says_what_the_factory_cannot_do_on_this_forge.py"

DOCTOR = "beeverforge/doctor.py"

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
]
