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

    ("a heading of any level opens a section, so a child opens its parent's", PARSE,
     "        if line.startswith(\"## \"):\n            if heading is not None:\n"
     "                out.append((heading, _normalise(heading), \"\\n\".join(buf).strip()))\n"
     "            heading, buf = line[3:].strip(), []\n",
     "        if re.match(r\"#+ \", line):\n            if heading is not None:\n"
     "                out.append((heading, _normalise(heading), \"\\n\".join(buf).strip()))\n"
     "            heading, buf = line.lstrip(\"#\").strip(), []\n",
     f"{TEST}::test_level_2_still_passes_and_is_the_only_level_that_opens_a_section"),

    ("the line to write is the English name, not the author's own words", MACHINE,
     "Make it `## {misplaced.lstrip('#').strip()}` \"\n", "Make it `## Acceptance criteria` \"\n",
     f"{TEST}::test_github_says_the_same_and_keeps_the_authors_words"),

    ("a card with no heading is told its headings are at another level", MACHINE,
     "opens a section.\" if skipped else \"\")\n", "opens a section.\" if True else \"\")\n",
     f"{TEST}::test_a_card_with_no_heading_names_none"),

    ("a fence under a bullet is not seen, because it is indented", PARSE,
     "_FENCE = re.compile(r\"\\s*(", "_FENCE = re.compile(r\"(", f"{FENCE}[indented]"),

    ("marks with no space after them read as a heading", PARSE,
     "(?:#|#{3,6})[ \\t]+\\S", "(?:#|#{3,6})[ \\t]*\\S", f"{FENCE}[not-another-level]"),
]
