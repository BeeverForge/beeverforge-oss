"""A line comment can follow the opening parenthesis or precede the title."""

TEST = ("tests/test_a_jest_test_named_by_its_full_name_is_found.py"
        "::test_line_comments_before_a_jest_title_leave_the_call_open")
SOURCE = "beeverforge/contracts/handover.py"
MUTATIONS = [
    ("Forget the call when a comment follows the opening parenthesis", SOURCE,
     ' || index(rest, "//") == 1', ""),
    ("Consume the pending call on a comment-only line", SOURCE,
     r' && !/^[ \t]*[/][/]/', ""),
]
