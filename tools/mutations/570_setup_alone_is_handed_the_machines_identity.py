"""A local box's `setup:` alone is handed a token minted from the machine's identity (#570).

Run, on Linux with a Docker daemon (elsewhere the rows of one box or the other are skipped, and
their cuts survive):

    TEST_REQUIRE_DOCKER=1 .venv/bin/python tools/mutate.py \\
        tools/mutations/570_setup_alone_is_handed_the_machines_identity.py
"""

TEST = "tests/test_setup_alone_is_handed_the_machines_identity.py"

_CORE = "beeverforge/adapters/sandbox/setup_credential.py"
_CONTAINER = "beeverforge/adapters/sandbox/container.py"
_WORKTREE = "beeverforge/adapters/sandbox/worktree.py"
_MACHINE = "beeverforge/orchestrator/machine.py"
_PROOF = "beeverforge/box_prove.py"
_WHO = "beeverforge/credentials.py"

MUTATIONS = [
    # ── it reaches `setup:`, and nothing else ──
    ("the container box puts the token on the command line", _CONTAINER,
     "        shell = handed.argv(command) if handed else [command]\n",
     "        shell = ([f\"export {handed.env}='{handed._token}'; {command}\"] if handed\n"
     "                 else [command])\n"),
    ("the box goes on handing it after `setup:`", _CORE,
     "        box.handed = None\n", "        pass\n"),
    ("it is handed on a checkout of commits nobody merged", _MACHINE,
     "        merged = at_base and ws.base_branch == self.manifest.base_branch\n",
     "        merged = ws.base_branch == self.manifest.base_branch\n"),
    ("it is handed on a card stacked on another", _MACHINE,
     "        merged = at_base and ws.base_branch == self.manifest.base_branch\n",
     "        merged = at_base\n"),
    ("it is handed on a resumed job's checkout", _MACHINE,
     "self._run_setup(ticket, ws, at_base=not from_the_branch)\n",
     "self._run_setup(ticket, ws, at_base=True)\n"),
    ("it is handed on a CI repair's checkout", _MACHINE,
     "                self._run_setup(ticket, ws)\n            except SetupFailed as exc:\n",
     "                self._run_setup(ticket, ws, at_base=True)\n"
     "            except SetupFailed as exc:\n"),

    # ── it is gone, or nothing follows ──
    ("nothing looks for it after `setup:`", _CORE,
     "    if held := box.setup_left(workspace=workspace, handed=handed):\n",
     '    if held := "":\n'),
    ("a `setup:` that failed is not looked at", _CORE,
     "        failed = exc\n", "        raise\n"),
    ("a process left in the container is passed over", _CORE,
     '  [ -n "$left" ] || break\n', "  break\n"),
    ("the first process of the box is taken for the keep-alive, whatever it runs", _CORE,
     '[ "$ours" != "sleep infinity " ] || ', ""),
    ("a process left on this machine is passed over", _CORE,
     "    while (left := stopping._marked(needle)) and time.monotonic() < end:\n",
     "    while (left := set()) and time.monotonic() < end:\n"),
    ("a process left on this machine outlives the job", _CORE,
     "        stopping._kill_marked(needle)\n", ""),
    ("base64 is not looked for", _CORE,
     "            if len(spelled) >= _TELLING:\n", "            if False:\n"),
    ("a file dated back in the container is passed over", _CORE,
     "  stat -c %Z ", "  stat -c %Y "),
    ("a file dated back on this machine is passed over", _CORE,
     "st.st_ctime >= since", "st.st_mtime >= since"),
    ("what an earlier job left on this machine is passed over", _CORE,
     "time.time() - _EARLIER\n", "time.time() - _SKEW\n"),
    ("a look that did not run reads as clean", _CORE,
     "    if code != 0:\n", "    if False:\n"),
    ("a look that does not end is waited for", _CORE,
     "        wall.start()\n", ""),
    ("a daemon that hangs after the wall ends the job with a traceback", _CORE,
     "suppress(OSError, subprocess.SubprocessError)", "suppress(OSError)"),
    ("a file that could not be read reads as clean", _CORE,
     '    return _unconfirmed(f"{unread[0]} could not be read") if unread else ""\n',
     '    return ""\n'),
    ("the builder's mend follows a `setup:` that was handed it", _MACHINE,
     " or not failed.agent_may_follow:\n", ":\n"),
    ("the proof goes on in a box that still holds it", _PROOF,
     "    if not all(f.ok for f in ran):\n", "    if False:\n"),
    ("a `setup:` that left the token and passed is not said to hold it", _PROOF,
     "        return [held] if ran is None or ran.ok else [held, ran]\n",
     "        return [ran] if ran else [held]\n"),
    ("the proof's credential line lands without being announced", _PROOF,
     "    for finding in ran:  # one at a time: only `append` announces (`_Reporting`)\n"
     "        proof.findings.append(finding)\n",
     "    proof.findings.extend(ran)\n"),
    ("the readiness check runs `setup:` without it", _PROOF,
     "        ran = _setup_with_its_credential(p, setup, image, lambda cmd, label: "
     "p.run_in_box(cmd))\n",
     "        ran = [_setup_station(setup, image, lambda cmd, label: p.run_in_box(cmd),\n"
     "                              honours_image=p.honours_image)]\n"),

    # ── it is withheld ──
    ("the container box keeps what `setup:` printed as it was", _CONTAINER,
     "                clean=handed.withhold if handed else None,\n", ""),
    ("the worktree box keeps what `setup:` printed as it was", _WORKTREE,
     "                clean=handed.withhold if handed else None,\n", ""),

    # ── both boxes, off by default, by name, the narrowest ──
    ("the proof's box does not hand it", _PROOF,
     "            setup_credential=lambda: lent(box, workspace),\n", ""),
    ("neither box is built with it", "beeverforge/factory.py",
     '        knobs["setup_credential"] = lent\n', "        pass\n"),
    ("a deployment that stores a credential is handed one", _WHO,
     "    if not _declared(ref)[0]:\n", "    if False:\n"),
    ("a declaration that cannot be used is not refused", _WHO,
     "    if problem := credential_problem(ref):\n        raise ValueError(f\"{who}, and its",
     "    if problem := \"\":\n        raise ValueError(f\"{who}, and its"),
    ("the variable may be every command's too", _WHO,
     '    if name in (getattr(box, "env", None) or ()):\n', "    if False:\n"),
    ("a cache volume an agent writes to may be mounted beside it", _WHO,
     '    if getattr(box, "cache_volume", None):\n', "    if False:\n"),
    ("a vendor's package token is passed over for the wider one", _WHO,
     "if row is not None and row.packages is not None else", "if False else"),
    ("a remote box says nothing of the setting", _WHO,
     '    if name := getattr(getattr(project, "box", None), "setup_identity_env", None):\n',
     '    if name := "":\n'),
    ("a machine that cannot look for processes accepts it", _WORKTREE,
     "        if setup_credential is not None and (refusal := refused_here()):\n",
     '        if refusal := "":\n'),
]
