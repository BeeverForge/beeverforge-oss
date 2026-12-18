"""A PRIVATE KEY IS WITHHELD WHEREVER A CREDENTIAL IS, WHOLE OR CUT (`product.model.scrub_credentials`).

A key printed by a failing tool is lines of base64 with no name and no prefix, so none of the
shapes the scrub knew recognised it, and a failure's whole text now travels to a model. The scrub
blanks the block from its BEGIN line to its END line (or to the end of the text when the END was
cut away), the base64 lines before an END line whose BEGIN was cut away, and any run of three or
more consecutive lines of 60 to 76 base64 characters. What is not a key stays as it was.

The key here is invented: generated from a fixed pattern, never a literal.
"""

from __future__ import annotations

import hashlib

import pytest

from beeverforge.product.model import WITHHELD_CREDENTIAL, scrub_credentials

KIND = "RSA " + "PRIVATE " + "KEY"
BEGIN, END = f"-----BEGIN {KIND}-----", f"-----END {KIND}-----"
LINES = ["".join(chr(65 + (row * 7 + col * 3) % 26) for col in range(64)) for row in range(25)]
KEY = "\n".join([BEGIN, *LINES, END])


def _no_line_survives(text: str) -> bool:
    return not [line for line in LINES if line[8:56] in text]


def test_a_whole_key_is_withheld_and_what_surrounds_it_is_not():
    out = scrub_credentials(f"git said:\n{KEY}\nfatal: the decisive line")
    assert _no_line_survives(out) and BEGIN not in out and END not in out
    assert out.startswith("git said:\n") and out.endswith("\nfatal: the decisive line")


def test_a_key_whose_end_was_cut_away_is_withheld_to_the_end_of_the_text():
    out = scrub_credentials("before\n" + "\n".join([BEGIN, *LINES[:9]]))
    assert _no_line_survives(out) and out.startswith("before\n")


def test_a_key_whose_begin_was_cut_away_is_withheld_up_to_its_end_line():
    cut = LINES[3][20:] + "\n" + "\n".join(LINES[4:]) + "\n" + END
    out = scrub_credentials(cut + "\nfatal: the decisive line")
    assert _no_line_survives(out) and out.endswith("fatal: the decisive line")


def test_a_short_key_whose_begin_was_cut_away_is_withheld_up_to_its_end_line_too():
    """Fewer than three lines of base64 are no run, so the END line is what finds them."""
    out = scrub_credentials("start:\n" + LINES[0][20:] + "\n" + LINES[1][:40] + "\n" + END + "\nend")
    assert LINES[0][30:50] not in out and LINES[1][:30] not in out
    assert out.startswith("start:\n") and out.endswith("\nend")


def test_a_key_whose_begin_and_end_were_both_cut_away_is_withheld_as_lines_of_base64():
    out = scrub_credentials("start\n" + LINES[2][30:] + "\n" + "\n".join(LINES[3:20]) + "\nend")
    assert _no_line_survives(out) and out.startswith("start\n") and out.endswith("end")


@pytest.mark.parametrize("text", [
    hashlib.sha256(b"a").hexdigest(),                               # a hash
    "9fceb02d0ae598e95dc970b74767f19372d61af8",                     # a commit id
    "\n".join(["--- a/x.py", "+++ b/x.py", "@@ -1,2 +1,3 @@", " x = 1", "+y = 2", "-z = 3"]),
    "\n".join(["Traceback (most recent call last):",
               '  File "/srv/app/run.py", line 12, in <module>', "    main()",
               "RuntimeError: the decisive line"]),
    "\n".join([LINES[0], LINES[1], "a short line"]),                # two in a row, not three
])
def test_what_is_not_a_key_is_left_as_it_was(text):
    assert scrub_credentials(text) == text
    assert WITHHELD_CREDENTIAL not in scrub_credentials(text)


def test_a_key_whose_lines_end_in_a_carriage_return_is_withheld_too():
    out = scrub_credentials("start:\r\n" + "\r\n".join(LINES[3:12]) + "\r\nend")
    assert _no_line_survives(out) and out.startswith("start:\r\n") and out.endswith("end")


def test_a_cut_key_takes_the_word_it_began_on_and_leaves_the_readable_line_before_it():
    for glue in (" ", ":"):
        out = scrub_credentials("fatal: the key follows" + glue + LINES[0][20:] + "\n"
                                + LINES[1][:40] + "\n" + END + "\nend")
        assert out.startswith("fatal: the key follows") and LINES[0][30:50] not in out
        assert LINES[1][:30] not in out and out.endswith("\nend")

