"""#1289 — a .NET project has a preset, and onboarding aims it at the solution it found.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1289a_a_dotnet_project_has_a_preset.py

Rows 1-6 are what the preset hands the SDK. Rows 7-19 are the proposal: the solution named in the
gates, each area's own, only when it is not at the root, never over the `dotnet` command the team
runs for that area (nor over a bare one whose pipeline step ran in a subdirectory) and always over
another stack's. Rows 20-21 are the page and the fields.
"""

TEST = "tests/test_a_dotnet_project_has_a_preset.py"

PRESET = "beeverforge/presets/dotnet.yaml"
INFER = "beeverforge/onboarding/infer.py"

FOUR = TEST + "::test_a_component_on_the_stack_restores_builds_tests_and_checks_the_format"
TESTS = TEST + ("::test_the_tests_run_without_what_needs_the_outside_world"
                "_and_on_the_runtime_there_is")
AIMED = TEST + ("::test_a_dotnet_area_is_declared"
                "_and_its_gates_name_the_solution_that_is_not_at_the_root")
SHOWN = TEST + "::test_the_proposal_shown_is_the_proposal_made"
OTHERS = TEST + "::test_another_stack_s_command_is_not_the_dotnet_area_s"
EACH = TEST + "::test_each_dotnet_area_names_its_own_solution_or_project"
NO_AREA = TEST + "::test_a_command_on_a_solution_in_no_area_is_not_every_area_s"
WORKDIR = TEST + "::test_a_team_command_run_in_one_area_does_not_take_another_area_s_test"
HOLDS = TEST + "::test_an_area_is_checked_by_the_solution_that_holds_its_projects"
ELSEWHERE = TEST + "::test_an_area_whose_tests_are_elsewhere_is_asked_about_and_not_guessed"

MUTATIONS = [
    ("nothing restores on its own", PRESET, "  restore: \"dotnet restore\"\n", "", FOUR),
    ("the format gate rewrites the code", PRESET, " --verify-no-changes\"", "\"", FOUR),
    ("an older target needs its own runtime", PRESET, "    DOTNET_ROLL_FORWARD=Major dotnet test",
     "    dotnet test", TESTS),
    ("the shell reads the filter", PRESET,
     "    \"Category!=Integration&", "    Category!=Integration&", TESTS),
    ("MSTest's integration tests run", PRESET, "&TestCategory!=Integration&", "&", TESTS),
    ("xUnit's external tests run", PRESET, "&Category!=External&", "&", TESTS),

    ("the gates look for the solution at the root", INFER,
     "            if sighting.stack == \"dotnet\" and \"/\" in (dotnet_targets or {})",
     "            if False and \"/\" in (dotnet_targets or {})", AIMED),
    ("a solution at the root is named too", INFER,
     " and \"/\" in (dotnet_targets or {}).get(directory, \"\"):\n",
     " and (dotnet_targets or {}).get(directory, \"\"):\n",
     TEST + "::test_a_solution_at_the_root_needs_no_gate_of_its_own"),
    ("the preset's gate replaces the team's", INFER,
     "            if not _runs_for(team.get(role, \"\"), area, targets)}\n", "            }\n",
     TEST + "::test_the_command_the_team_runs_is_not_replaced_by_the_preset_s"),
    ("another stack's command takes the role", INFER,
     "    if not _DOTNET_VERB.search(command):\n        return False\n",
     "    if not command:\n        return False\n", OTHERS),
    ("the command this module guessed stands for the team's", INFER,
     " and field.known and field.value not in guessed})\n", " and field.known})\n",
     TEST + "::test_a_command_onboarding_guessed_does_not_stand_for_the_preset_s"),
    ("the team's command for one area is every area's", INFER,
     "    return named\n", "    return True\n", EACH),
    ("a solution in no area is every area's", INFER,
     "    named = names(targets[area]) or names(area)\n",
     "    named = names(targets[area]) or names(area) or not any("
     "names(other) for other in targets)\n", NO_AREA),
    ("a command that names nothing is every area's", INFER,
     "    return named\n",
     "    return named or not any(names(other) for other in targets)\n", WORKDIR),
    ("every area names the repository's first solution", INFER,
     "    found: dict[str, str] = {}\n    for area in areas:\n        inside = f\"{area}/\"\n",
     "    if solutions:\n        return dict.fromkeys(areas, solutions[0])\n"
     "    found: dict[str, str] = {}\n    for area in areas:\n        inside = f\"{area}/\"\n",
     EACH),
    ("the solution that holds an area's projects is not looked for", INFER,
     "if any(p.startswith(inside) for p in holds[s])), alone))\n", "if False), alone))\n", HOLDS),
    ("a Windows separator is part of the name", INFER,
     "named.replace(\"\\\\\", \"/\")", "named", HOLDS),
    ("a project another area tests is named as its own gate", INFER,
     "if len(own) == 1 and own[0] not in referenced else", "if len(own) == 1 else", ELSEWHERE),
    ("an area with no target is not asked about", INFER,
     "    if components_proposal.value and unsaid and not dotnet_note:\n", "    if False:\n",
     ELSEWHERE),
    ("the page shows a mapping's repr", INFER,
     "            if isinstance(value[name][key], dict):\n", "            if False:\n", SHOWN),
    ("the fields leave the gates out", INFER,
     "                    emit(f\"components.{name}.validate.{role}\", components, command)\n",
     "                    pass\n", SHOWN),
]
