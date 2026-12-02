"""Cut each check that a Jira inline node with no text node keeps its content, one by one (#97)."""

TEST = "tests/test_a_jira_inline_node_without_a_text_node_keeps_its_content.py"

_JIRA = "beeverforge/adapters/tracker/jira.py"

MUTATIONS = [
    ("a mention reads as nothing", _JIRA,
     '_ATTR_INLINE = {"mention": ("text",), ',
     '_ATTR_INLINE = {"mention": (), '),
    ("an inline card reads as nothing", _JIRA,
     '"inlineCard": ("url",)', '"inlineCard": ()'),
    ("an emoji does not fall back to its short name", _JIRA,
     '"emoji": ("text", "shortName")', '"emoji": ("text",)'),
    ("a date reads as nothing", _JIRA,
     '"date": ("timestamp",)', '"date": ()'),
    ("a date is read in local time, not UTC", _JIRA,
     'int(value) / 1000, UTC)', 'int(value) / 1000)'),
    ("a status reads as nothing", _JIRA,
     '"status": ("text",)}', '"status": ()}'),
    ("an item that renders empty is drawn as a bare `-`", _JIRA,
     'if line.strip() == "":', 'if False:'),
    ("a date that cannot be read raises", _JIRA,
     "except (ValueError, OverflowError, OSError):", "except KeyError:"),
    ("an attr that is not a string is read", _JIRA,
     "if not isinstance(value, str) or value == \"\":", "if value is None:"),
]
