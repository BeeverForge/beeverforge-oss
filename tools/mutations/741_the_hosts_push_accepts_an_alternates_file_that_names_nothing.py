"""#741, proven by breaking it — the host's push accepts an alternates file that names nothing.

Run:  .venv/bin/python tools/mutate.py tools/mutations/741_the_hosts_push_accepts_an_alternates_file_that_names_nothing.py

THE CLAIMS, each held by a row:
  1. **An `objects/info/alternates` or `http-alternates` of nothing but whitespace is accepted**
     (Claude Code's scrub mode writes an empty one), so the push goes on.
  2. **Every other one is still refused**: one read through a link (`O_NOFOLLOW`), a FIFO
     opened without blocking (`O_NONBLOCK`), one that is not a regular file, one past the cap
     (even of whitespace, by its `fstat` size and by what is read), and one naming anything at all.
  3. **An alternates file below `objects` but outside `objects/info` is refused**, because git
     reads a blank line as the relative path `objects/<blank>` and follows that directory's own
     alternates in turn. Its name is compared after NFC and `casefold()`, since a
     case-insensitive filesystem opens `Info/Alternates` as `info/alternates`.
  4. **A directory directly under `objects` whose name is only whitespace is refused**: it is
     where git goes for a blank alternates line.

The walk refuses a symlink before the helper runs, so rows 1 to 3 of the helper are killed by
tests calling it directly. The guard is real git: a bare forge, the job's clone and a decoy.
"""

TEST = "tests/test_the_hosts_push_accepts_an_alternates_file_that_names_nothing.py"

PUSH = "beeverforge/adapters/sandbox/host_push.py"

MUTATIONS = [
    ("the alternates file is read through a symlink to wherever it points", PUSH,
     "os.O_NOFOLLOW | os.O_RDONLY", "os.O_RDONLY",
     f"{TEST}::test_names_nothing_refuses_a_symlink_to_an_empty_file"),

    ("the alternates file is opened blocking, so a FIFO swapped in after the walk holds the push",
     PUSH, "os.O_RDONLY | os.O_NONBLOCK", "os.O_RDONLY",
     f"{TEST}::test_names_nothing_refuses_a_fifo_without_waiting_for_a_writer"),

    ("an alternates entry that is not a regular file is read as if it were one", PUSH,
     "        if not stat.S_ISREG(held.st_mode) or held.st_size > _MOST_ALTERNATES:\n",
     "        if held.st_size > _MOST_ALTERNATES:\n",
     f"{TEST}::test_names_nothing_refuses_what_is_not_a_regular_file"),

    ("an alternates file past the cap is judged only on what one short read returned", PUSH,
     "        if not stat.S_ISREG(held.st_mode) or held.st_size > _MOST_ALTERNATES:\n",
     "        if not stat.S_ISREG(held.st_mode):\n",
     f"{TEST}::test_names_nothing_refuses_a_file_past_the_cap_even_on_a_short_read"),

    ("an alternates file that grew past the cap after its fstat is accepted when what was read is "
     "whitespace", PUSH,
     "    if len(data) > _MOST_ALTERNATES:\n",
     "    if False:\n",
     f"{TEST}::test_names_nothing_refuses_a_file_that_grew_past_the_cap_after_its_fstat"),

    ("an alternates file naming a path, a URL or a comment is accepted as naming nothing", PUSH,
     "    return set(data) <= _BLANK\n",
     "    return True\n"),

    ("an alternates file nested below `objects` is followed through a blank line", PUSH,
     "            if _folded(entry.name) in _ALTERNATES and where != objects / \"info\":\n",
     "            if False:\n"),

    ("a mixed-case `Info/Alternates`, the same file on a case-insensitive filesystem, is "
     "compared exactly and passes", PUSH,
     "    return unicodedata.normalize(\"NFC\", name).casefold()\n",
     "    return name\n"),

    ("a whitespace-named directory under `objects`, where a blank alternates line leads, is "
     "walked into", PUSH,
     "                if where == objects and not entry.name.strip():\n",
     "                if False:\n"),

    ("the fix reverted: an alternates file that names nothing is refused for being there", PUSH,
     "        if _names_nothing(borrowed):\n            continue\n",
     ""),
]
