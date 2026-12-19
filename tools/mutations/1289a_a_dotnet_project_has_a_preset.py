"""#1289 — a .NET project has a preset, and onboarding aims it at the solution it found.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1289a_a_dotnet_project_has_a_preset.py

Rows 1-6 are what the preset hands the SDK. Rows 7-11 are the proposal: the solution named in the
gates, only when it is not at the root, never over the command the team runs, and the same on the
page and in the fields.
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
     "            if sighting.stack == \"dotnet\" and \"/\" in dotnet_target:\n",
     "            if False:\n", AIMED),
    ("a solution at the root is named too", INFER,
     " and \"/\" in dotnet_target:\n", " and dotnet_target:\n",
     TEST + "::test_a_solution_at_the_root_needs_no_gate_of_its_own"),
    ("the preset's gate replaces the team's", INFER,
     "[\"validate\"].items() if role not in declared}\n", "[\"validate\"].items()}\n",
     TEST + "::test_the_command_the_team_runs_is_not_replaced_by_the_preset_s"),
    ("the page shows a mapping's repr", INFER,
     "            if isinstance(value[name][key], dict):\n", "            if False:\n", SHOWN),
    ("the fields leave the gates out", INFER,
     "                    emit(f\"components.{name}.validate.{role}\", components, command)\n",
     "                    pass\n", SHOWN),
]
