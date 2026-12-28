"""Run with the repository's tools/mutate.py from 3fa4c123^."""

TEST = "tests/test_a_malformed_jira_node_does_not_hide_the_card.py"
SOURCE = "beeverforge/adapters/tracker/jira.py"
MUTATIONS = [
    ("Iterate scalar list and code content", SOURCE,
     "return content if isinstance(content, list) else []", "return content or []"),
    ("Look up a non-string inline type", SOURCE,
     "isinstance(kind, str) and kind in _ATTR_INLINE", "kind in _ATTR_INLINE"),
    ("Drop valid children of unknown inline nodes", SOURCE,
     'return inline(node.get("content") or [])',
     'return "" if not isinstance(kind, str) else inline(node.get("content") or [])'),
]
