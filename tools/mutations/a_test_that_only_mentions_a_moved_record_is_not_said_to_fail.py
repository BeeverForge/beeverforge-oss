"""`records move` says "will fail until adapted" only of a test whose code reads a moved record,
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_test_that_only_mentions_a_moved_record_is_not_said_to_fail.py

The claims, each a row:
  1. comments, docstrings, sentences and web addresses are mentions;
  2. a path in a string used as a path, its parts joined, or a glob of the folder is an open;
  3. a document is a document in any folder, and data opens nothing;
  4. a mention is listed apart, in the dry run and on the card.
"""

TEST = "tests/test_a_test_that_only_mentions_a_moved_record_is_not_said_to_fail.py"
MOVE = "beeverforge/onboarding/move_records.py"
CARD = "beeverforge/onboarding/records_card.py"

MENTION = f"{TEST}::test_a_mention_opens_nothing"
OPENS = f"{TEST}::test_code_that_reads_the_path_opens_it"

MUTATIONS = [
    ("TODAY'S RUN: the test's whole text is read for what it opens", MOVE,
     "    code = _code_of(text, path)\n", "    code = text\n", MENTION),
    ("a docstring is code", MOVE,
     "            spans += alone if opening else []\n", "            pass\n", MENTION),
    ("a comment of a file the tokenizer refuses is code", MOVE,
     "            end = n if end < 0 else end\n            spans.append((i, end))\n",
     "            end = n if end < 0 else end\n", MENTION),
    ("a sentence that names the path opens it", MOVE,
     "r\"([^\\\"'`\\s]*)\" + re.escape(needle)", "r\"([^\\\"'`]*)\" + re.escape(needle)", MENTION),
    ("a web address opens it", MOVE,
     "    return any(\"://\" not in m.group(1) and m.group(1)[-1:]",
     "    return any(m.group(1)[-1:]", MENTION),
    ("a glob of the folder opens nothing", MOVE,
     "                      + r\"(?:/[^\\\"'`\\s]*[*?\\[][^\\\"'`\\s]*|/)?\" + _QUOTE)",
     "                      + r\"/?\" + _QUOTE)", OPENS),
    ("a document under a spec folder is a test", MOVE,
     "    if rel.suffix.lower() in _PROSE:\n        return DOCUMENTS\n    if (folders",
     "    if (folders",
     f"{TEST}::test_a_document_is_never_a_test_whatever_folder_it_is_in"),
    ("a data file of a test opens what it names", MOVE,
     "    if suffix in _PROSE or suffix in _CONFIG_SUFFIXES:\n        return \"\"\n", "",
     f"{TEST}::test_a_data_file_of_a_test_opens_nothing"),
    ("the card calls a mention a test that cites one", CARD,
     "Tests that only mention one, in a comment or a sentence, and open none ({n}):",
     "Other tests that cite one ({n}):",
     f"{TEST}::test_the_card_says_which_tests_fail_and_which_only_mention"),
]
