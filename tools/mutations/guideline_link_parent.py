"""Run with tools/mutate.py from 3fa4c123^."""

TEST = ("tests/test_a_projects_own_guidelines_are_read_over_the_api.py"
        "::test_a_parent_step_after_a_directory_link_uses_the_target_directory")
MUTATIONS = [
    ("Collapse a parent step before following the directory link",
     "beeverforge/orchestrator/base_rules.py", "at = (folder / name).resolve()",
     "import posixpath\n        at = (folder / posixpath.normpath(name)).resolve()"),
]
