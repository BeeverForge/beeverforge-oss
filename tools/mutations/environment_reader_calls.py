"""Calls can precede their readers, and only readers reserve a name."""

TEST = ("tests/test_the_names_the_code_reads_are_derived_once.py"
        "::test_a_call_can_precede_the_module_that_reads_its_key")
SOURCE = "beeverforge/environ.py"
MUTATIONS = [
    ("Keep every parsed module until the scan ends", SOURCE,
     "for text in sources:\n        tree = ast.parse(text)",
     "for tree in [ast.parse(text) for text in sources]:",
     "tests/test_the_names_the_code_reads_are_derived_once.py"
     "::test_deriving_names_releases_earlier_trees_before_parsing_the_last_module"),
    ("Only remember calls to readers already encountered", SOURCE,
     "(callee := _callee(node)) is not None", "(callee := _callee(node)) in readers"),
    ("Treat every call as an environment read", SOURCE,
     "for reader in readers:", "for reader in candidates:"),
    ("Forget the caller's module constants", SOURCE,
     "_key_of(arg, bound)", "_key_of(arg, {})"),
]
