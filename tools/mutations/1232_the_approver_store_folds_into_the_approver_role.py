"""The legacy approver store, its verbs and the panel dialog, each guard broken once.

Run:  .venv/bin/python tools/mutate.py
      tools/mutations/1232_the_approver_store_folds_into_the_approver_role.py

The rows: the legacy store's entries grant the `approver` role, including scrypt and legacy
SHA-256 entries and only the usable ones; the store's unreadable reason reaches the log and a
signed-in approval answers UNAVAILABLE; the verbs print their deprecation notice and write the
store atomically so a stopped step leaves the old store whole and a rerun completes it; the
stale hash wording says salted scrypt with legacy SHA-256 accepted; the panel's approval dialog
says when the step-up is off, offers the step-up login on a stale sign-in, and returns to the
same card.
"""

TEST = "tests/test_the_approver_store_folds_into_the_approver_role.py"

AUTHZ = "beeverforge/policy/authz.py"
ACTIONS = "beeverforge/actions/__init__.py"
APPROVALS = "beeverforge/approvals.py"
CLI = "beeverforge/cli.py"
APP = "beeverforge/api/app.py"
PANEL = "beeverforge/api/panel.html"
ENV = ".env.example"

MUTATIONS = [
    # ── the legacy store is the source of the approver role ─────────────────────────────────
    ("the legacy store's entries no longer grant the approver role", AUTHZ,
     "    if any(str(login) in names for login in stored.logins):\n        roles.add(APPROVER)\n",
     "    if False:\n        roles.add(APPROVER)\n"),

    ("a malformed legacy entry is granted the approver role", AUTHZ,
     "    if any(str(login) in names for login in stored.logins):\n",
     "    if any(str(login) in names for login in stored.entries):\n"),

    ("a malformed legacy entry is never named as unusable", AUTHZ,
     '    if stored.malformed:\n        log.warning("BEEVERFORGE_APPROVER_ENTRY_UNUSABLE %s", '
     'stored.unusable)\n',
     "    if stored.malformed:\n        pass\n"),

    ("an unreadable legacy store says nothing in the log", AUTHZ,
     '    if stored.problem:\n        log.error("BEEVERFORGE_APPROVER_STORE_UNREADABLE %s", '
     'stored.unreadable)\n',
     "    if stored.problem:\n        pass\n"),

    ("an unreadable legacy store denies silently instead of answering unavailable", AUTHZ,
     '                return Decision(False, f"the approver role could not be read from the '
     'legacy "'
     '\n'
     '                                       f"approver store — {problem}", unavailable=True)\n',
     '                return Decision(False, f"the approver role could not be read from the '
     'legacy "'
     '\n'
     '                                       f"approver store — {problem}")\n'),

    ("an unavailable policy answer is handed back as a plain denial", ACTIONS,
     '            if getattr(decision, "unavailable", False):\n'
     "                return refused(UNAVAILABLE, decision.why, reason=UNAVAILABLE, "
     "role=found.role)\n",
     "            if False:\n"
     "                return refused(UNAVAILABLE, decision.why, reason=UNAVAILABLE, "
     "role=found.role)\n"),

    # ── the verbs: a deprecation notice and an atomic write ────────────────────────────────
    ("approver add stops saying it is deprecated", CLI,
     '    """Add/update an approver; prompts for a password (stored as salted scrypt; a legacy '
     'SHA-256\n    hash is still accepted)."""\n'
     "    from beeverforge import approvals\n\n"
     '    typer.echo(f"deprecated: {_APPROVER_STORE_NOTICE}")\n',
     '    """Add/update an approver; prompts for a password (stored as salted scrypt; a legacy '
     'SHA-256\n    hash is still accepted)."""\n'
     "    from beeverforge import approvals\n\n"
     "    pass\n"),

    ("approver remove stops saying it is deprecated", CLI,
     "def approver_remove(login: str) -> None:\n"
     "    from beeverforge import approvals\n\n"
     '    typer.echo(f"deprecated: {_APPROVER_STORE_NOTICE}")\n',
     "def approver_remove(login: str) -> None:\n"
     "    from beeverforge import approvals\n\n"
     "    pass\n"),

    ("approver add writes the store in place, so a stopped step leaves half a file", APPROVALS,
     "    src = _the_file_in_force()\n"
     "    store = {**src.entries, login: hash_password(password)}\n"
     "    replace_atomically(src.path, json.dumps(store, indent=2, sort_keys=True))\n",
     "    src = _the_file_in_force()\n"
     "    store = {**src.entries, login: hash_password(password)}\n"
     "    src.path.write_text(json.dumps(store, indent=2, sort_keys=True))\n"),

    ("approver remove writes the store in place, so a stopped step leaves half a file", APPROVALS,
     "    from beeverforge.util.filelock import replace_atomically\n\n"
     "    store = {k: v for k, v in src.entries.items() if k != login}\n"
     "    replace_atomically(src.path, json.dumps(store, indent=2, sort_keys=True))\n",
     "    store = {k: v for k, v in src.entries.items() if k != login}\n"
     "    src.path.write_text(json.dumps(store, indent=2, sort_keys=True))\n"),

    # ── the wording ─────────────────────────────────────────────────────────────────────────
    ("the module docstring says SHA-256 again instead of salted scrypt", APPROVALS,
     "with a password. Passwords are stored as salted scrypt hashes; a legacy unsalted SHA-256 "
     "hash is\nstill accepted. They live in a file-backed store",
     "with a password. Passwords are stored only as SHA-256 hashes. They live in a file-backed "
     "store"),

    ("the approver add help says only a hash again", CLI,
     '    """Add/update an approver; prompts for a password (stored as salted scrypt; a legacy '
     'SHA-256\n    hash is still accepted)."""\n',
     '    """Add/update an approver; prompts for a password (stored only as a hash)."""\n'),

    ("the example environment says sha256 again", ENV,
     "# --- Prod approvers (manage with `beeverforge approver add <login>`; passwords stored as "
     "salted scrypt\n",
     "# --- Prod approvers (manage with `beeverforge approver add <login>`; stored hashed in\n"),

    # ── the panel's approve dialog ──────────────────────────────────────────────────────────
    ("the promote info no longer carries the step-up window", APP,
     '        "step_up_seconds": window if isinstance(window, int) else None,\n',
     '        "step_up_seconds": None,\n'),

    ("the dialog does not say that step-up is off at zero", PANEL,
     "  else if(info.step_up_seconds===0)\n",
     "  else if(false)\n"),

    ("openPromote does not pass the loaded info to the dialog", PANEL,
     '  _promoteDialogShow(project,issue,info,"");\n',
     '  _promoteDialogShow(project,issue,{},"");\n'),

    ("the dialog does not offer a fresh sign-in on a stale one", PANEL,
     '    const again=said.includes("step_up=1")\n',
     "    const again=false\n"),

    ("the sign-in-again link forgets the card to return to", PANEL,
     "  return `/auth/login?step_up=1&next=${encodeURIComponent(next)}`;\n",
     "  return `/auth/login?step_up=1`;\n"),

    ("a refused approval never repaints the dialog with the link", PANEL,
     '    toast("Denied",said,"err");_promoteDialogShow(project,issue,_promoteInfo,said)}\n',
     '    toast("Denied",said,"err")}\n'),
]
