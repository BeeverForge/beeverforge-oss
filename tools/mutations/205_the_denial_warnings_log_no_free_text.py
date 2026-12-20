"""A refused message reaches no log line, proven by putting the words back.

Run:  .venv/bin/python tools/mutate.py tools/mutations/205_the_denial_warnings_log_no_free_text.py

`perform` prints `_loggable(key, params)` in its three denial warnings and in the INFO line. Each
row puts back one way the person's words reach a log.
"""

TEST = "tests/test_a_refused_message_reaches_no_log_line.py"
SOURCE = "beeverforge/actions/__init__.py"
GATE = TEST + "::test_a_refused_message_reaches_no_log_line_at_any_level"

MUTATIONS = [
    ("free text is printed as it was typed",
     SOURCE,
     'v if k in _SAFE or not _says(v) else _words(v))',
     'v)',
     GATE),
    ("a parameter that takes words is put back in the safe list",
     SOURCE,
     '"organization", "path", "people", "pickup", "pr", "product", "project", "projects",',
     '"organization", "path", "people", "pickup", "pr", "product", "project", "projects", "restated",',
     TEST + "::test_a_parameter_that_takes_words_is_digested_not_printed"),
    ("a catalogue parameter is neither safe nor digested",
     SOURCE,
     'if k in _SAFE or not _says(v)',
     'if k in _SAFE or not _says(v) or k == "decision"',
     TEST + "::test_every_string_parameter_in_the_catalogue_is_safe_or_digested"),
    ("the digest is dropped, the length alone is kept",
     SOURCE,
     'return {"chars": len(text), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}',
     'return {"chars": len(text)}',
     GATE),
    ("a secret is printed",
     SOURCE,
     '("***" if k in _SECRET else v',
     '(v if k in _SECRET else v',
     TEST + "::test_a_secret_is_still_masked_beside_free_text"),
    # #206: words under a name that reads like an id
    ("a capability's slug is printed as given",
     SOURCE,
     '"board_number", "board_owner", "card",',
     '"board_number", "board_owner", "capability", "card",',
     TEST + "::test_the_audit_line_of_a_real_row_holds_the_digest_and_not_the_words"),
    ("where an import came from is printed as given",
     SOURCE,
     '"organization", "path",',
     '"organization", "origin", "path",',
     TEST + "::test_the_audit_line_of_a_real_row_holds_the_digest_and_not_the_words"),
    ("a row describes a parameter on the safe list as words",
     "beeverforge/actions/catalog.py",
     '"an image reference, e.g. `ghcr.io/acme/box:1.2`; empty clears it "',
     '"an image, in your own words, e.g. `ghcr.io/acme/box:1.2`; empty clears it "',
     TEST + "::test_no_row_describes_a_parameter_printed_as_given_as_words"),
]
