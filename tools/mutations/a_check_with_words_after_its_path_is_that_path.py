"""A check that names a path and then says in words what it checks is that path.

THE CHECK: the one grammar for what may follow a path (`contract._WHERE_IN_IT`) takes plain words,
an abbreviation is no path, and a refusal says what to write instead.
"""

TEST = "tests/test_a_check_with_words_after_its_path_is_that_path.py"
RULE = "beeverforge/product/contract.py"

MUTATIONS = [
    ("plain words after a path are refused again", RULE,
     "|\\s+-\\s.*$|\\s+\\S.*$)\"", "|\\s+-\\s.*$)\""),
    ("the refusal names no path", RULE,
     "    if path and no_place(path):\n", "    if False:\n"),
    ("the refusal drops the way to name one", RULE,
     "(`new test: <path>`, with \"\n            \"the words that say what it checks after the path if you like)",
     "(`new test: <path>`)"),
]
