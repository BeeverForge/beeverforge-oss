"""#96: an Azure DevOps description keeps an item's text on its bullet and ends a list on a blank.

Claims (`_HtmlToMarkdown` in `beeverforge/adapters/tracker/azure_devops.py`):

  - C1. The `- ` goes on the item's first text line whatever block opens the item.
  - C2. A list ends on one blank line, so the next paragraph is not read into the last criterion.
"""

TEST = "tests/test_an_azure_devops_description_keeps_its_bullets_and_ends_its_lists.py"
ADO = "beeverforge/adapters/tracker/azure_devops.py"

_BULLET = ('        elif tag == "li":\n            self._newline()\n'
           '            self._bullet = True')
_LIST_BLANK = '                self._parts.append("\\n")\n'

MUTATIONS = [
    ("M1 THE DEFECT: the - is written at the li, before the item's block opens", ADO,
     "        if self._bullet:\n            if not data.strip():\n                return\n"
     '            self._parts.append("- ")\n            self._bullet = False\n',
     "", TEST + "::test_a_list_item_opened_by_a_block_reads_as_a_dash_and_its_text_on_one_line"),

    ("M2 THE DEFECT: a list does not end on a blank line", ADO,
     _LIST_BLANK, "                pass\n",
     TEST + "::test_a_paragraph_after_a_list_is_not_read_into_its_last_criterion"),

    ("M2 THE DEFECT, on the measured input", ADO,
     _LIST_BLANK, "                pass\n",
     TEST + "::test_the_measured_description_reads_as_the_person_wrote_it"),

    ("M3 a nested list ends the outer one: a blank line inside it", ADO,
     "            if not self._depth:\n", "            if True:\n",
     TEST + "::test_a_nested_list_does_not_end_the_outer_one"),
]
