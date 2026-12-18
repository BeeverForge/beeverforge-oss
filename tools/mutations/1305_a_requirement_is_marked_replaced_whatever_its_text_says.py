"""A requirement is marked replaced from its status line, never from the words in its text,
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/1305_a_requirement_is_marked_replaced_whatever_its_text_says.py

The claims, each a row:

  1. "already stamped" is read from the status line, not searched for in the whole file;
  2. a status that says `superseded` but names no replacement is not "already stamped";
  3. a requirement that was dropped is still skipped, with who and why kept;
  4. a requirement whose status line cannot be read is a failure the caller sees, so nothing lands.
"""

TEST = "tests/test_a_requirement_is_marked_replaced_whatever_its_text_says.py"
AUTHORING = "beeverforge/product/authoring.py"

MUTATIONS = [
    ("the whole text is searched for the words again, not the status line", AUTHORING,
     "        status, replaced_by, _ = _status_of(text, file.name)\n"
     "        if status == SUPERSEDED and replaced_by is not None:\n",
     '        if re.search(r"superseded[-\\s]?by", text, re.IGNORECASE):\n'),

    ("a `superseded` status with no replacement counts as already stamped", AUTHORING,
     "        if status == SUPERSEDED and replaced_by is not None:\n",
     "        if status == SUPERSEDED:\n"),

    ("a dropped requirement is stamped over", AUTHORING,
     "        if _is_dropped(text):\n",
     "        if False:\n"),

    ("a status line that cannot be read is skipped, not put in `failed`", AUTHORING,
     "            failed.append(n)\n            continue\n        # AN AGREEMENT IS NOT ERASED",
     "            continue\n        # AN AGREEMENT IS NOT ERASED"),
]
