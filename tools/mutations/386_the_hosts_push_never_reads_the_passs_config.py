"""#386, proven by breaking it — the host's push never reads git configuration a pass can write.

Run:  .venv/bin/python tools/mutate.py tools/mutations/386_the_hosts_push_never_reads_the_passs_config.py

THE CLAIMS, each held by a row:
  1. **Each box pushes from a repository the host makes for it**, never with the pass's repository
     (the worktree, or the container's bind-mounted host clone) as its git directory.
  2. **No git command starts in the pass's repository** (review of #403): the host's repository
     borrows the pass's objects through `objects/info/alternates` and takes the branch's commit
     from the ref read as data — a plain object name, from the loose ref or `packed-refs`, never
     through a symbolic ref, a symlink or a reftable, and from the git directory the box settled
     before the pass ran. An objects directory that could reach another one is refused: an
     `info/alternates` or `info/http-alternates`, a symlink anywhere under `objects` (walked with
     `lstat`, following no link), or an entry that is neither a file nor a directory.
  3. **The forge door reads no user-level, system or ssh configuration** (review of #403): on the
     worktree box the pass runs as the worker's user and can write them.
  4. **The ambient door keeps the person's own configuration, in the workload's own environment**,
     with hooks off in the host's repository.
  5. **With no forge URL, the worktree box pushes to the origin it read before the pass ran**, a
     relative one resolved against the repository it belongs to, and refuses with a cause and a
     remedy when there is none.
  6. **The host's repository goes when the push is done**, and a failed step says which step
     failed and what to do.
  7. **The container box is frozen while the host reads it** (review of #403): paused, or where
     the daemon has no freezer (#928) stopped with `docker stop --time 0` and confirmed not
     running; refused in one sentence naming the cause and the remedy when neither holds; and
     afterwards unpaused if it was paused, started if it was stopped.

The guard is real git: scratch bare repositories, a pass-written `insteadOf`, `pushInsteadOf`,
`core.sshCommand`, `core.fsmonitor` and `core.hooksPath` whose stand-ins only create a sentinel
file, `example.invalid` hosts, and git's own trace of the processes a push starts.
"""

TEST = "tests/test_a_pass_written_git_config_never_steers_the_hosts_push.py"

BOX = "beeverforge/adapters/sandbox/worktree.py"
CONTAINER = "beeverforge/adapters/sandbox/container.py"
PUSH = "beeverforge/adapters/sandbox/host_push.py"

MUTATIONS = [
    # ── 1. the push runs from the host's own repository ────────────────────────────────────────
    # RE-PINNED 2026-11-09 (#450): the push carries the lease and answers what it pushed
    ("the worktree box pushes from the job's worktree again, reading the pass's config", BOX,
     "        pushed = push_from_the_hosts_own_repository(\n"
     "            git_dir=git_dir, branch=workspace.branch, target=target, run=_run,\n"
     "            redact=_redact, ambient_env=ambient_env, lease=workspace.lease)\n",
     "        rc, out = _run(gitpin.argv([\"-C\", str(workspace.path), \"push\", \"--force\", "
     "\"--\", target,\n"
     "                                    workspace.branch]))\n"
     "        if rc != 0:\n"
     "            raise RuntimeError(f\"push failed: {_redact(out)}\")\n"
     "        pushed = workspace.lease\n"),

    # RE-PINNED 2026-11-09 (#450): the push carries the lease and answers what it pushed
    ("the container box pushes from the bind-mounted host clone again, reading the job's config",
     CONTAINER,
     "            pushed = push_from_the_hosts_own_repository(\n"
     "                git_dir=git_dir, branch=workspace.branch, target=target, run=_host,\n"
     "                redact=_redact, ambient_env=ambient_env, lease=workspace.lease)\n",
     "            rc, out = _host(gitpin.argv([\"-C\", str(self._host_clone), \"push\", "
     "\"--force\",\n"
     "                                         \"--\", target, workspace.branch]))\n"
     "            if rc != 0:\n"
     "                raise RuntimeError(f\"push failed: {_redact(out)}\")\n"
     "            pushed = workspace.lease\n"),

    # RE-PINNED 2026-11-09 (#450): the push carries the lease and answers what it pushed
    ("the helper pushes with the pass's git directory as its own", PUSH,
     '[*_HOOKLESS, "-C", str(own), "push", *_force(ref, lease),', '[*_HOOKLESS, "-C", str(git_dir), "push", *_force(ref, lease),'),

    # ── 2. no git command in the pass's repository ─────────────────────────────────────────────
    ("the host's repository fetches the branch out of the pass's again, running its serving side "
     "there", PUSH,
     '[*_HOOKLESS, "-C", str(own), "update-ref", ref, commit]',
     '[*_HOOKLESS, "-C", str(own), "fetch", "--no-tags", "--", str(git_dir), f"+{ref}:{ref}"]'),

    ("the host's repository never borrows the pass's objects, so it holds no commit to push",
     PUSH,
     "        (own / \"objects\" / \"info\" / \"alternates\").write_text(f\"{git_dir / "
     "'objects'}\\n\")\n",
     "        pass\n"),

    ("a job-written alternates chain is followed, so the push sends another repository's objects",
     PUSH, "    _borrows_nothing(git_dir)\n", ""),

    ("a symlinked `objects` itself is followed to wherever it points", PUSH,
     "    if objects.is_symlink():\n        raise _a_link(objects)\n", ""),

    ("the walk below `objects` is gone, so a link anywhere in it is followed", PUSH,
     "    pending = [objects]\n", "    pending = []\n"),

    ("the walk stops at `objects/info`, as at d2e1df4: a link to a pack, a fan-out directory or "
     "an object file is followed", PUSH,
     "            if entry.is_symlink():\n                raise _a_link(path)\n",
     "            if entry.is_symlink():\n                if path == objects / \"info\":\n"
     "                    raise _a_link(path)\n                continue\n"),

    ("an entry that is neither a file nor a directory is handed to git", PUSH,
     "            elif not entry.is_file(follow_symlinks=False):\n",
     "            elif False:\n"),

    ("whatever the ref file holds is taken as the commit, a symbolic ref or a word included",
     PUSH,
     "    if _OBJECT_NAME.fullmatch(name):\n        return name\n",
     "    return name\n"),

    ("a ref that is a symlink is followed to wherever it points", PUSH,
     "os.O_RDONLY | os.O_NOFOLLOW", "os.O_RDONLY"),

    ("a repository keeping its refs in a reftable is read as if they were loose files", PUSH,
     '    if (git_dir / "reftable").exists():\n',
     "    if False:\n"),

    ("a branch held only in packed-refs is never found", PUSH,
     '    packed = _read_as_data(git_dir / "packed-refs", ref="packed-refs", git_dir=git_dir) '
     'or ""\n',
     '    packed = ""\n'),

    ("a SHA-256 repository fails in git's words, with no cause named and no remedy", PUSH,
     "    if _OBJECT_NAME.fullmatch(name) and len(name) == 64:\n",
     "    if False:\n"),

    ("a branch naming an object the pass's repository lacks fails with no step and no remedy",
     PUSH,
     "            raise RuntimeError(\n"
     "                f\"push failed: could not bring {branch!r}'s commits out of the job's "
     "repository \"\n"
     "                f\"{git_dir}: its branch names",
     "            raise RuntimeError(f\"push failed: {redact(out)}\")\n"
     "            raise RuntimeError(\n"
     "                f\"push failed: could not bring {branch!r}'s commits out of the job's "
     "repository \"\n"
     "                f\"{git_dir}: its branch names"),

    # RE-PINNED 2026-11-09 (#450): the push carries the lease and answers what it pushed
    ("the worktree box asks the worktree for its git directory at push time, after the pass "
     "could repoint it", BOX,
     "        return target, self._git_dir, None if",
     "        return target, _common_dir(workspace.path), None if"),

    ("a worktree box whose git directory could not be read at prepare pushes with none", BOX,
     # RE-PINNED 2026-12-19 (#400): the fetch before a job asks the same question
     "        if self._git_dir is None:\n            raise RuntimeError(\n"
     "                f\"push failed: the git directory",
     "        if False:\n            raise RuntimeError(\n"
     "                f\"push failed: the git directory"),

    ("the container box reads whatever the clone's `.git` now names", CONTAINER,
     "            if git_dir.is_symlink() or not git_dir.is_dir():\n",
     "            if False:\n"),

    # ── the container box's freeze (review of #403) ────────────────────────────────────────────
    # RE-PINNED 2026-12-04 (#928): docker is called through `_docker`, and a failed pause stops
    # the box instead
    ("the container box is never frozen, so a process the job left running can plant a link "
     "after the walk", CONTAINER,
     '        rc, out = self._docker("pause", self._container)\n',
     "        rc, out = 0, \"\"\n"),

    ("a box that could not be frozen is pushed from anyway", CONTAINER,
     "            if stopped:\n                raise RuntimeError(\n",
     "            if False:\n                raise RuntimeError(\n"),

    ("the box is unfrozen only when the push succeeds, so a refusal or a failed push leaves it "
     "frozen", CONTAINER,
     "        finally:\n            self._thaw(how)\n",
     "        except BaseException:\n            raise\n        else:\n            self._thaw(how)\n"),

    ("a box that cannot be unfrozen turns a pushed branch into a failure", CONTAINER,
     "        if rc != 0:\n            log.warning(\"could not %s the box",
     "        if rc != 0:\n            raise RuntimeError(\"push failed: thaw\")\n"
     "            log.warning(\"could not %s the box"),

    # ── the stop, where the daemon cannot pause (#928) ─────────────────────────────────────────
    ("a box that cannot be paused is refused as before, never stopped", CONTAINER,
     "            stopped = self._stopped()\n",
     "            stopped = cause\n"),

    ("the box is stopped with a grace period, so the job's processes run on while the host reads",
     CONTAINER,
     '        rc, out = self._docker("stop", "--time", "0", self._container)\n',
     '        rc, out = self._docker("stop", self._container)\n'),

    ("a stop that failed is taken as a stop", CONTAINER,
     "        if rc != 0:\n            return f\"docker stop exited",
     "        if False:\n            return f\"docker stop exited"),

    ("the stop is never confirmed: a box that still runs is pushed from", CONTAINER,
     "        if out.strip() != \"false\":\n",
     "        if False:\n"),

    ("a state that could not be read is taken as stopped", CONTAINER,
     "        if rc != 0:\n            return f\"docker inspect exited",
     "        if False:\n            return f\"docker inspect exited"),

    ("a refusal after a failed stop names only the pause, not why the stop did not hold",
     CONTAINER,
     "f\"the job's commits ({cause}; {stopped}) — a process",
     "f\"the job's commits ({cause}) — a process"),

    ("a stopped box is unpaused afterwards, not started, so it stays down", CONTAINER,
     '            how = "stopped"\n',
     '            how = "paused"\n'),

    ("a paused box is started afterwards, not unpaused, so it stays frozen", CONTAINER,
     '            how = "paused"\n',
     '            how = "stopped"\n'),

    # ── 3. the forge door reads no configuration the pass can write ────────────────────────────
    ("the forge door runs in the host's whole environment, reading every config again", PUSH,
     "else _own_configuration_only(scratch)", "else None"),

    ("the forge door reads the user-level git config again", PUSH,
     '        "GIT_CONFIG_GLOBAL": os.devnull,\n'
     '        "HOME": str(home),\n'
     '        "XDG_CONFIG_HOME": str(home / ".config"),\n',
     ""),

    ("the forge door reads the system git config again", PUSH,
     '        "GIT_CONFIG_NOSYSTEM": "1",\n', ""),

    ("the forge door's ssh reads the user's ssh config again", PUSH,
     '"GIT_SSH_COMMAND": "ssh -F /dev/null"', '"GIT_SSH_COMMAND": "ssh"'),

    # ── 4. the ambient door ────────────────────────────────────────────────────────────────────
    # RE-PINNED 2026-11-09 (#450): the door is settled once, for the push and the keep
    ("the worktree box's ambient door runs in the worker's whole environment", BOX,
     "None if remote_url else _scrubbed_env(self.extra_env)\n",
     "None if remote_url else dict(os.environ)\n"),

    # RE-PINNED 2026-11-09 (#450): the door is settled once, for the push and the keep
    ("the ambient door drops the person's own configuration, where their credential lives", BOX,
     "        return target, self._git_dir, None if remote_url else _scrubbed_env(self.extra_env)\n",
     "        return target, self._git_dir, None\n"),

    ("hooks are on in the host's repository, so a hooks path the user config names runs", PUSH,
     '_HOOKLESS = ("-c", "core.hooksPath=/dev/null")', "_HOOKLESS = ()"),

    # ── 5. the ambient origin ──────────────────────────────────────────────────────────────────
    ("the ambient door reads `origin` from the workspace at push time, after the pass wrote it",
     BOX,
     "        target = remote_url or self._origin\n",
     "        target = remote_url or _origin_of(workspace.path)\n"),

    ("a relative origin is pushed to as written, from a directory it is not relative to", BOX,
     "    return os.path.normpath(os.path.join(str(repo_path), url))\n",
     "    return url\n"),

    ("a repository with no origin and no forge URL fails in git's words, with no remedy", BOX,
     "        target = remote_url or self._origin\n        if not target:\n",
     "        target = remote_url or self._origin or \"origin\"\n        if not target:\n"),

    # ── 6. nothing left behind, and the step named ─────────────────────────────────────────────
    ("the host's repository is left in the temporary directory after every push", PUSH,
     "        shutil.rmtree(scratch, ignore_errors=True)\n", "        pass\n"),

    ("a branch the pass's repository no longer has reads with no step and no remedy", PUSH,
     "    raise RuntimeError(\n"
     "        f\"push failed: could not bring {branch!r}'s commits out of the job's repository \"\n"
     "        f\"{git_dir}: it has no such branch",
     "    raise RuntimeError(\"push failed\")\n"
     "    raise RuntimeError(\n"
     "        f\"push failed: could not bring {branch!r}'s commits out of the job's repository \"\n"
     "        f\"{git_dir}: it has no such branch"),
]
