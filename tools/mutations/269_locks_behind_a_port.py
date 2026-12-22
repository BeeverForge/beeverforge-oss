"""Mutation plan for #269 — every lock through the port, and the lock that holds across hosts.

Each row takes one rule away; every row turns tests/test_locks_are_behind_a_port.py red.
"""

TEST = "tests/test_locks_are_behind_a_port.py"
PLUGINS = "beeverforge/plugins.py"
REGISTRY = "beeverforge/adapters/lock/registry.py"
STORE = "beeverforge/adapters/lock/store.py"
LOCKS = "beeverforge/locks.py"
SEMAPHORE = "beeverforge/product/semaphore.py"
BOX_PROVE = "beeverforge/box_prove.py"

MUTATIONS = [
    ("the lock axis is not published to the open tree", PLUGINS,
     '    # ADR-0022: every lock the deployed processes take behind one kind → builder seam — '
     '`file`\n'
     '    # (flock, default) and `shared` (a lease in a directory every host sees), by '
     'BEEVERFORGE_LOCK.\n'
     '    "lock",\n',
     ""),

    ("shared becomes the default kind instead of file", REGISTRY,
     'DEFAULT_KIND = "file"', 'DEFAULT_KIND = "shared"'),

    ("an unknown lock kind falls back to file instead of raising", REGISTRY,
     '    if builder is None:\n'
     '        raise ValueError(f"unknown lock {chosen!r} — known: "\n'
     '                         f"{\', \'.join(plugins.known(AXIS, LOCKS))}")',
     '    if builder is None:\n'
     '        builder = _file'),

    ("the shared kind starts without a shared store", REGISTRY,
     '    if not root:', '    if False:'),

    ("lock_beside bypasses the configured kind", LOCKS,
     '    return lock_for(f"{path}.lock", key=key, kind=kind)',
     '    from beeverforge.adapters.lock.file import FileLock\n'
     '    return FileLock(f"{path}.lock")'),

    ("the shared kind keys by the local path, not the caller's product key", STORE,
     '        identity = key or str(path)', '        identity = str(path)'),

    ("a live lease is taken as stale by a second holder", STORE,
     '            return float(owner.get("expires", 0.0)) <= time.time()',
     '            return True'),

    ("a contender clears a live lease another host took after it saw stale "
     "(test_a_contender_that_saw_a_stale_lease_does_not_clear_the_new_holder)", STORE,
     '        if not self._still_stale():\n'
     '            claim.unlink(missing_ok=True)\n'
     '            return False\n',
     '        if False:\n'
     '            claim.unlink(missing_ok=True)\n'
     '            return False\n'),

    ("the product's semaphore leaves its key out, so two hosts do not share it", SEMAPHORE,
     '    lock = lock_for(_dir(key) / "semaphore.lock", key=f"product:{key}")',
     '    lock = lock_for(_dir(key) / "semaphore.lock")'),

    ("a core lock takes fcntl outside the port", "beeverforge/registry.py",
     'from __future__ import annotations\n\nimport logging\n',
     'from __future__ import annotations\n\nimport fcntl\nimport logging\n'),

    ("a core lock constructs FileLock outside the port", BOX_PROVE,
     '    is what every proof did before the lock existed, and the warning names the path."""\n'
     '    lock = lock_for(proof_lock_path(key), key=f"box-proof:{key}")',
     '    is what every proof did before the lock existed, and the warning names the path."""\n'
     '    lock = __import__("beeverforge.util.filelock", fromlist=["FileLock"]).FileLock('
     'proof_lock_path(key))'),
]
