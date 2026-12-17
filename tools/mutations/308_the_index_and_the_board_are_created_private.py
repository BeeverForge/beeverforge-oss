"""#308, proven by breaking it — the product index and the board are created `0600`, like #228's
metrics store, and an existing `0644` one is narrowed when it is opened.

The index holds client conversation text; the board holds cards, comments and registered accounts.
Left to `sqlite3.connect`, both took the process's umask (`0644` under `022`), and so did their
`-wal`/`-shm` and the board backup `project forget` takes.

THE CLAIMS:

  1. **A new index, a new board and a board backup are `0600` whatever the umask**, and so are
     their `-wal` and `-shm`.
  2. **An existing `0644` index or board, and an existing `0644` `-wal`, `-shm` or `-journal`
     (the board backup's copy is written under `journal_mode=DELETE`), become `0600`** when the
     store is opened.
  3. **An index rebuilt from a corrupt file is `0600` too.**
  4. **A symbolic link at any of the three paths is refused by name**, never followed.
  5. **A symbolic link at a sidecar's path is refused by name too** (review of #432), and its
     target keeps its mode and its content.
  6. **A file that is not regular — a FIFO — at the store's path or a sidecar's is refused by
     name**, opened without blocking (review of #432).

  7. **Making a store private never opens or closes a file one of this process's connections
     holds** (a worker died of SIGBUS on 2026-12-15): closing any descriptor drops the process's
     locks on the file, and a second process then truncates the `-shm` under the first's mapping.
     The narrowing looks with `lstat` and changes with `chmod` on the path, and so needs no
     `O_NONBLOCK`: a FIFO is seen, never opened.

The guard is `tests/test_the_index_and_the_board_are_created_private.py`; #228's own plan still
guards the metrics store through the same helper.
"""

TEST = "tests/test_the_index_and_the_board_are_created_private.py"

HELPER = "beeverforge/util/private_file.py"

STORE = "beeverforge/product/index/store.py"

BOARD = "beeverforge/adapters/board_db.py"

MUTATIONS = [
    ("THE DEFECT ITSELF for the index: it is created by sqlite under the umask", STORE,
     '        create_private(self.path, what="product index", remedy=_LINK_REMEDY, tighten=True)\n',
     ""),

    ("THE DEFECT ITSELF for the board: it is created by sqlite under the umask", BOARD,
     '    create_private(target, what="board", remedy=_LINK_REMEDY, tighten=True)\n',
     ""),

    ("the board backup is created by sqlite under the umask", BOARD,
     '    create_private(target, what="board backup",\n'
     '                   remedy="remove the link, or back up to another path", tighten=True)\n',
     ""),

    ("an existing 0644 index is left as it is", STORE,
     'remedy=_LINK_REMEDY, tighten=True)\n        con = sqlite3.connect',
     'remedy=_LINK_REMEDY, tighten=False)\n        con = sqlite3.connect',
     TEST + "::test_an_existing_0644_index_is_tightened_when_opened"),

    ("an existing 0644 board is left as it is", BOARD,
     'create_private(target, what="board", remedy=_LINK_REMEDY, tighten=True)',
     'create_private(target, what="board", remedy=_LINK_REMEDY, tighten=False)',
     TEST + "::test_an_existing_0644_board_and_its_wal_and_shm_are_tightened_when_opened"),

    ("the narrowing finds a wide mode and does not change it", HELPER,
     "            os.chmod(path, mode & ~0o077)\n",
     "            pass\n"),

    ("the sidecars are not narrowed, only the main file", HELPER,
     '    for name in ("", *SIDECARS):\n',
     '    for name in ("",):\n',
     TEST + "::test_an_existing_0644_board_and_its_wal_and_shm_are_tightened_when_opened"),

    ("no fchmod on creation: the umask still narrows the mode it is created with", HELPER,
     "        os.fchmod(fd, 0o600)\n",
     "        pass\n"),

    ("the existing file is never looked at: `tighten` is ignored", HELPER,
     "        if tighten:\n            _tighten(path, what, remedy)\n",
     ""),

    # RETIRED 2026-11-04: "a symbolic link at the path is followed, not refused" (cutting
    # `if path.is_symlink():`). Since the review of #432, `_narrow` opens the main path with
    # `O_NOFOLLOW` too, so for the three stores this plan covers — all `tighten=True` — a link at
    # the main path is refused by two lines, and cutting either alone still raises `LinkedPath`
    # naming the path (the row ran 22 passed). The `is_symlink` line is still proved where it is
    # the only one: #228's identical row, against the metrics store, which does not tighten. The
    # `ELOOP` line is proved by the "a link at a sidecar is logged" row below.

    ("the `-shm` is not narrowed: it is left out of the sidecars", HELPER,
     'SIDECARS = ("-wal", "-shm", "-journal")',
     'SIDECARS = ("-wal", "-journal")',
     TEST + "::test_an_existing_0644_board_and_its_wal_and_shm_are_tightened_when_opened"),

    ("the `-journal` is not narrowed: it is left out of the sidecars", HELPER,
     'SIDECARS = ("-wal", "-shm", "-journal")',
     'SIDECARS = ("-wal", "-shm")',
     TEST + "::test_an_existing_0644_journal_beside_a_board_backup_is_tightened"),

    ("a link at a sidecar is not recognised: it is chmodded through or opened", HELPER,
     "    if stat.S_ISLNK(found.st_mode):\n",
     "    if False:\n",
     TEST + "::test_a_link_at_a_sidecar_s_path_is_refused_by_name_and_its_target_is_untouched"),

    # THE CRASH OF 2026-12-15 (a worker killed by SIGBUS, no traceback): the check opened and
    # closed the `-shm`, which drops every lock this process holds on it.
    ("THE DEFECT ITSELF: the narrowing opens and closes each file, dropping this process's locks",
     HELPER,
     "def _narrow(path: Path, what: str, remedy: str) -> None:\n    try:\n",
     "def _narrow(path: Path, what: str, remedy: str) -> None:\n"
     "    if path.exists():\n"
     "        os.close(os.open(path, os.O_RDONLY | os.O_NONBLOCK))\n"
     "    try:\n",
     TEST + "::test_opening_the_board_does_not_release_the_locks_a_connection_of_this_process"
     "_holds"),

    ("a wide sidecar is narrowed through a descriptor that is then closed", HELPER,
     "            os.chmod(path, mode & ~0o077)\n",
     "            _fd = os.open(path, os.O_RDONLY)\n"
     "            os.fchmod(_fd, mode & ~0o077)\n"
     "            os.close(_fd)\n",
     TEST + "::test_tightening_a_wide_sidecar_does_not_release_the_locks_either"),

    ("a file that is not regular is narrowed and opened like a regular one", HELPER,
     "    if not stat.S_ISREG(found.st_mode):\n",
     "        if False:\n",
     TEST + "::test_a_fifo_at_the_board_or_its_journal_is_refused_by_name"),
]
