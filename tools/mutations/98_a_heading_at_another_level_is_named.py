"""#98, proven by breaking it — a heading at another level is named, not called absent.

Only `## ` opens a section. The refusal said "no sections at all" over a card whose author had
written `### Acceptance criteria`. It now names the heading, and the line to write instead.
"""

TEST = "tests/test_a_heading_at_another_level_is_named_by_the_refusal.py"

MACHINE = "beeverforge/orchestrator/machine.py"
PARSE = "beeverforge/adapters/tracker/parse.py"

JIRA = (f"{TEST}::test_a_jira_author_who_picked_another_heading_level_is_told_which_heading_was_"
        "skipped")
FENCE = f"{TEST}::test_a_comment_in_a_code_block_is_not_a_heading"

MUTATIONS = [
    ("the skipped criteria heading is not named", MACHINE,
     "    if misplaced:\n", "    if False:\n", JIRA),

    ("it is named only when the card has no section", MACHINE,
     "    if misplaced:\n", "    if misplaced and not found:\n",
     f"{TEST}::test_it_is_named_when_the_card_has_other_sections_too"),

    ("the other headings of a card with no section are not named", MACHINE,
     "            + (\" The headings I found are at another level (\"\n",
     "            + (\"\" if True else \" The headings I found are at another level (\"\n",
     f"{TEST}::test_a_card_whose_headings_are_all_at_another_level_is_told_so"),

    ("a criteria section with nothing readable is told about another heading", MACHINE,
     "    if heading is not None:\n", "    if heading is not None and not misplaced:\n",
     f"{TEST}::test_a_criteria_section_with_nothing_readable_keeps_its_own_sentence"),

    ("Heading 1 is not seen", PARSE,
     '_OTHER_LEVEL = re.compile(r"(?:#|#{3,6})[ \\t]+\\S")',
     '_OTHER_LEVEL = re.compile(r"(?:#{3,6})[ \\t]+\\S")', JIRA),

    ("a comment in a code block reads as a heading", PARSE,
     "            if not code and _OTHER_LEVEL.match(line)]\n",
     "            if _OTHER_LEVEL.match(line)]\n", f"{FENCE}[fence]"),

    ("a fence closes on the other marker", PARSE,
     "            elif marker[0] == opener[0] and len(marker)", "            elif len(marker)",
     f"{FENCE}[tildes]"),

    ("a fence closes on a shorter one", PARSE,
     " and len(marker) >= len(opener) and not rest.strip():", " and not rest.strip():",
     f"{FENCE}[four-backticks]"),

    ("a code span opens a fence, and hides the headings after it", PARSE,
     "                if marker[0] == \"~\" or \"`\" not in rest:\n",
     "                if True:\n", f"{FENCE}[code-span]"),

    ("a comment in the front matter reads as a heading", PARSE,
     "    lines = _split_front_matter(body or \"\")[1].splitlines()\n    return [line.strip()",
     "    lines = (body or \"\").splitlines()\n    return [line.strip()",
     f"{TEST}::test_a_comment_in_the_front_matter_is_not_a_heading"),
]
