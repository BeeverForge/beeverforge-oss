"""#95, proven by breaking it — headings and lists go back to Jira as headings and lists.

`_adf` wrote one paragraph per line, so rewriting a card an editor wrote left literal `## ` and
`- ` text where its headings and bullets were. It is now the inverse of `_text` for both, and any
body still reads back byte-identical.
"""

TEST = "tests/test_a_card_an_editor_wrote_keeps_its_structure_when_rewritten_on_jira.py"

JIRA = "beeverforge/adapters/tracker/jira.py"

ROUND = f"{TEST}::test_read_write_read_gives_the_same_document"
IDENTICAL = f"{TEST}::test_every_body_reads_back_byte_identical"
LITERAL = f"{TEST}::test_code_and_front_matter_are_not_formatting"

MUTATIONS = [
    ("a heading line is sent as a paragraph", JIRA,
     "            heading = None if literal[at] else _HEADING.fullmatch(lines[at])\n",
     "            heading = None\n", ROUND),

    ("every heading is written at level 2", JIRA,
     "\"attrs\": {\"level\": len(heading[1])}", "\"attrs\": {\"level\": 2}",
     f"{TEST}::test_a_heading_line_is_a_heading_of_its_level"),

    ("a list is sent as paragraphs", JIRA,
     "            end = at if literal[at] else _list_end(lines, literal, at)\n",
     "            end = at\n", ROUND),

    ("a wrapped line is cut out of its item", JIRA,
     "or _continues_the_item(lines[end])):\n", "or False):\n",
     f"{TEST}::test_a_wrapped_item_holds_its_tail"),

    ("a list with no blank line after it gains one", JIRA,
     "    return end if end == len(lines) or not lines[end] else at\n",
     "    return end\n", IDENTICAL),

    ("an empty item is drawn, and the read drops it", JIRA,
     "    return line.startswith(\"- \") and bool(line[2:].strip())\n",
     "    return line.startswith(\"- \")\n", IDENTICAL),

    ("a comment in a code block becomes a title", JIRA,
     "    return [True] * top + code_lines(lines[top:])\n",
     "    return [True] * top + [False] * len(lines[top:])\n", f"{LITERAL}[code]"),

    ("the front matter becomes a list", JIRA,
     "    return [True] * top + code_lines(lines[top:])\n",
     "    return code_lines(lines)\n", f"{LITERAL}[front-matter]"),

    ("`update_body` sends the card as paragraphs", JIRA,
     "{\"fields\": {\"description\": self._adf(body)}}",
     "{\"fields\": {\"description\": {\"type\": \"doc\", \"version\": 1, \"content\": [\n"
     "            _paragraph(line) for line in body.splitlines()]}}}",
     f"{TEST}::test_a_card_read_changed_and_written_back_keeps_its_headings_and_lists"),

    ("the document recorded from a live site loses its lists", JIRA,
     "            end = at if literal[at] else _list_end(lines, literal, at)\n",
     "            end = at\n",
     f"{TEST}::test_the_recorded_editor_document_keeps_its_heading_and_its_lists"),

    ("`#412` is drawn as a heading", JIRA,
     "_HEADING = re.compile(r\"(#{1,6}) (", "_HEADING = re.compile(r\"(#{1,6}) ?(",
     f"{TEST}::test_a_line_that_is_neither_is_sent_as_it_is"),

    ("a list with a heading right under it is drawn as a list", JIRA,
     "    return end if end == len(lines) or not lines[end] else at\n",
     "    return end\n",
     f"{TEST}::test_a_list_with_a_heading_right_under_it_is_sent_as_it_is"),

    ("a blank line carries an empty text node, which the schema refuses", JIRA,
     "[{\"type\": \"text\", \"text\": line}] if line else []}",
     "[{\"type\": \"text\", \"text\": line}]}",
     f"{TEST}::test_no_node_is_one_jira_refuses"),

    ("a list is written as a numbered one", JIRA,
     "{\"type\": \"bulletList\", \"content\": items}",
     "{\"type\": \"orderedList\", \"content\": items}",
     f"{TEST}::test_numbered_items_written_by_an_editor_come_back_as_bullets"),
]
