"""Run with the repository's historical runner from 3fa4c123^:tools/mutate.py."""

TEST = ("tests/test_a_heading_at_another_level_is_named_by_the_refusal.py"
        "::test_a_jira_heading_without_usable_attributes_keeps_its_text_and_the_next_section")
MUTATIONS = [
    (
        "A malformed heading aborts the Jira card read before the next section",
        "beeverforge/adapters/tracker/jira.py",
        'level = attrs.get("level") if isinstance(attrs, dict) else None',
        'level = (attrs or {}).get("level")',
    ),
]
