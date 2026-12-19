"""Production is approved by the person signed in, after a step-up within the deployment's window
(five minutes unless it sets another) — each guard broken once.

Run:  .venv/bin/python tools/mutate.py tools/mutations/1231_production_is_approved_by_the_person_signed_in.py

The rows: a signed-in person is the approver and must hold the role; the deprecated name and
password are answered and never name the approver, the dialog's password is the person's own
step-up under their own name and nobody else's, and the old way with nobody signed in is release
1's exception whatever the window; the window is five minutes unless set, `0` turns it off, and
a value that is not one is refused by name, never guessed; the step-up is asked through the port, of the right
proof, and held to its window again when the release is sent; the panel's step-up login asks the
issuer for `max_age`; what a person presented reaches no log line; and an approval the old way
is recorded and logged as one, `via=approvers-store`, while a signed-in one is the person alone.

One cut is left out on purpose, because the code fails closed without it and no test can tell
the two apart: dropping `answer.at_time(...)` where the step-up is asked. A satisfied answer older
than the window then passes the check and is refused at the release by `_gone_stale`, with a
different sentence and the same refusal.
"""

TEST = "tests/test_production_is_approved_by_the_person_signed_in.py"

CATALOG = "beeverforge/actions/catalog.py"
APP = "beeverforge/api/app.py"
BASE = "beeverforge/actions/base.py"
ACTIONS = "beeverforge/actions/__init__.py"
LOCAL = "beeverforge/identity/local.py"


def _t(name: str) -> str:
    return f"{TEST}::{name}"


MUTATIONS = [
    # ── who approves ─────────────────────────────────────────────────────────────────────────
    ("THE DEFECT: the signed-in person is ignored and a typed name approves again", CATALOG,
     "    subject = named if named is not None and named.known else None\n",
     "    subject = None\n"),

    ("a signed-in person who is not an approver approves", CATALOG,
     "        if not _holds_the_approver_role(subject, allowed):\n",
     "        if False:\n"),

    ("a group the provider asserts no longer carries the role", CATALOG,
     "    return subject.id in names or any(group in names for group in subject.groups)\n",
     "    return subject.id in names\n"),

    # ── the deprecated name and password ────────────────────────────────────────────────────
    ("a signed-in person's client's name and password vanish in silence", CATALOG,
     '    notice = _read_as_step_up(subject.id) if typed else _not_used(subject.id) if sent else ""\n',
     '    notice = _read_as_step_up(subject.id) if typed else ""\n'),

    ("with the step-up off, they vanish in silence", CATALOG,
     '        return _Approval(subject.id, _not_used(subject.id) if sent else "")\n',
     '        return _Approval(subject.id, "")\n'),

    ("the deprecation line is not written for them", CATALOG,
     "    elif sent:\n        log.warning(", "    elif False:\n        log.warning("),

    ("a refusal does not answer the words that were sent", CATALOG,
     '"not approve for somebody signed in as somebody else" if sent else "")',
     '"not approve for somebody signed in as somebody else" if False else "")'),

    ("the old way is refused under a window, as it was before ADR-0057 D5 was followed", CATALOG,
     "        return refused(UNAVAILABLE, window)\n    from beeverforge.approvals import verify_approver\n",
     "        return refused(UNAVAILABLE, window)\n"
     "    if window:\n        return refused(DENIED, \"a window refuses the old way\")\n"
     "    from beeverforge.approvals import verify_approver\n"),

    ("a window that cannot be read leaves the old way open", CATALOG,
     "    if isinstance(window, str):\n        return refused(UNAVAILABLE, window)\n"
     "    from beeverforge.approvals import verify_approver\n",
     "    from beeverforge.approvals import verify_approver\n"),

    # ── the window ──────────────────────────────────────────────────────────────────────────
    ("unset is no step-up, as it was before ADR-0057 D4 was followed", CATALOG,
     "        return DEFAULT_STEP_UP_WINDOW\n", "        return 0\n"),

    ("the default is longer than five minutes", CATALOG,
     "DEFAULT_STEP_UP_WINDOW = 300\n", "DEFAULT_STEP_UP_WINDOW = 600\n"),

    ("`0` does not turn the step-up off", CATALOG,
     "    if not window:\n        _say_the_words(", "    if False:\n        _say_the_words("),

    ("a word in the window is read as no step-up", CATALOG,
     "        seconds = -1\n", "        seconds = 0\n"),

    ("a negative window is read as none, as `max(0, ...)` would", CATALOG,
     "        seconds = int(raw)\n", "        seconds = max(0, int(raw))\n"),

    ("the log tag names a variable other than the one read", CATALOG,
     'log.error("%s_UNREADABLE production approval refused — %s", STEP_UP_WINDOW_ENV, why)',
     'log.error("BEEVERFORGE_STEP_UP_UNREADABLE production approval refused — %s", why)'),

    # ── the panel's dialog, signed in ───────────────────────────────────────────────────────
    ("the dialog's password is never the person's own step-up", CATALOG,
     '    typed = "" if proof or redirect else password\n', '    typed = ""\n'),

    ("the dialog's password is a step-up under somebody else's name too", CATALOG,
     '        own = approver in ("", subject.id)\n', "        own = True\n"),

    ("the dialog's password is handed to a redirect provider as its proof", CATALOG,
     '    typed = "" if proof or redirect else password\n',
     '    typed = "" if proof else password\n'),

    ("the approver store is asked about a signed-in person", CATALOG,
     '        own = approver in ("", subject.id)\n',
     '        own = approver in ("", subject.id)\n'
     "        from beeverforge.approvals import verify_approver as _asked\n"
     "        _asked(approver or subject.id, password, allowed)\n"),

    ("the answer says the password was not used when it was the step-up", CATALOG,
     '    notice = _read_as_step_up(subject.id) if typed else _not_used(subject.id) if sent else ""\n',
     '    notice = _not_used(subject.id) if sent else ""\n'),

    ("a refusal does not say what became of what was typed", CATALOG,
     '{again}{_after(notice)}")\n\n\ndef _after(', '{again}")\n\n\ndef _after('),

    # ── the step-up ─────────────────────────────────────────────────────────────────────────
    ("a provider that cannot step anybody up waves the approval through", CATALOG,
     "    if answer is None:\n        return refused(UNAVAILABLE, f\"production needs a step-up",
     "    if answer is None:\n        return _Approval(subject.id, notice)\n    if False:\n"
     "        return refused(UNAVAILABLE, f\"production needs a step-up"),

    ("a redirect provider is handed only what was typed, never the id_token it reads", CATALOG,
     '    presented = proof or typed or (by.credential if redirect else "")\n',
     "    presented = proof or typed\n"),

    ("a session token is offered to the local row as its password", CATALOG,
     '    presented = proof or typed or (by.credential if redirect else "")\n',
     "    presented = proof or typed or by.credential\n"),

    ("each provider's refusal names the other's remedy", CATALOG,
     "    if _signs_in_by_redirect(provider):\n        return (f\"sign in again at",
     "    if not _signs_in_by_redirect(provider):\n        return (f\"sign in again at"),

    ("the step-up is not held to its window when the release is sent", CATALOG,
     "    if who.step_up is None or who.step_up.holds(_step_up_now()):\n",
     "    if True:\n"),

    ("the durable gate signals without holding the step-up to its window", CATALOG,
     "        late = _gone_stale(who)\n        if late is not None:\n            return late\n",
     ""),

    ("promote releases without holding the step-up to its window", CATALOG,
     "    late = _gone_stale(who)\n    if late is not None:\n        return late\n"
     "    result = runner.release_prod(",
     "    result = runner.release_prod("),

    # ── the panel's step-up login ───────────────────────────────────────────────────────────
    ("the step-up login asks the issuer for nothing", APP,
     '            asked["max_age"] = window\n', "            pass\n"),

    ("every login reads the window and asks for max_age", APP,
     "    if step_up:\n        from beeverforge.actions.catalog import _step_up_window\n",
     "    if True:\n        from beeverforge.actions.catalog import _step_up_window\n"),

    ("a window that cannot be read is handed to the issuer as max_age", APP,
     "        if isinstance(window, str):\n"
     '            return PlainTextResponse(f"login unavailable: {window}", status_code=503)\n',
     ""),

    # ── what a person presented ─────────────────────────────────────────────────────────────
    ("the step-up logs the proof it hands the provider", CATALOG,
     "    answer = ask_step_up(provider, subject, within=window, proof=presented)\n",
     '    log.debug("step-up for %s with %s", subject.id, presented)\n'
     "    answer = ask_step_up(provider, subject, within=window, proof=presented)\n"),

    ("a row reads the credential a second time, into its log line", CATALOG,
     "    who = _who_approves(by, _prod_allowlist(found), approver=approver, password=password,\n",
     '    log.debug("approval by %s presenting %s", by, by.credential)\n'
     "    who = _who_approves(by, _prod_allowlist(found), approver=approver, password=password,\n",
     _t("test_a_presented_credential_is_read_in_one_place_the_step_up")),

    ("an actor's repr prints the credential", BASE,
     '    credential: str = field(default="", compare=False, repr=False)\n',
     '    credential: str = field(default="", compare=False)\n'),

    ("the audit line digests a proof instead of masking it", ACTIONS,
     '_SECRET = frozenset({"password", "proof", "token", "secret", "key", "credential"})',
     '_SECRET = frozenset({"password", "token", "secret", "key", "credential"})'),

    # ── the old way is recorded as the old way (ADR-0057 D5, release 1) ──────────────────────
    ("an approval the old way is recorded as a person who signed in", CATALOG,
     '        return f"{self.approver} (via {self.via})" if self.via else self.approver\n',
     "        return self.approver\n"),

    ("a signed-in person is recorded as the approver store's", CATALOG,
     '        return f"{self.approver} (via {self.via})" if self.via else self.approver\n',
     '        return f"{self.approver} (via {self.via or APPROVERS_STORE})"\n'),

    ("the name-and-password path does not say it was the old way", CATALOG,
     "is deprecated — {remedy}.\",\n                     via=APPROVERS_STORE)\n",
     "is deprecated — {remedy}.\")\n"),

    ("approve_prod signals the login alone", CATALOG,
     "    approver, notice = who.recorded, who.notice\n    client, bad = await _connected()",
     "    approver, notice = who.approver, who.notice\n    client, bad = await _connected()"),

    ("promote releases under the login alone", CATALOG,
     "    approver, notice = who.recorded, who.notice\n    # EACH AXIS ASKS ITS OWN",
     "    approver, notice = who.approver, who.notice\n    # EACH AXIS ASKS ITS OWN"),

    ("the card's record leaves out how the approver was established", CATALOG,
     '"approver": approver, **who.facts, "note": ""}', '"approver": approver, "note": ""}'),

    ("the answer leaves out how the approver was established", CATALOG,
     "approver=approver, signaled=True,\n        **who.facts, **(",
     "approver=approver, signaled=True,\n        **("),

    ("the audit line names the approver that was typed, not the one recorded", ACTIONS,
     '        out["approved_by"] = str(outcome.data.get("approver") or "")\n',
     '        out["approved_by"] = str(params.get("approver") or "")\n'),

    ("the audit line leaves out `via`", ACTIONS,
     '            out["via"] = str(outcome.data["via"])\n', "            pass\n"),

    ("the deprecation line does not say `via=approvers-store`", CATALOG,
     '"%s production approval by %s via=%s: a name', '"%s production approval by %s (%s): a name'),

    ("the deprecation line names no remedy", CATALOG,
     "                login, APPROVERS_STORE, remedy)\n",
     '                login, APPROVERS_STORE, "deprecated")\n'),

    # ── the old way for a person signed in (ADR-0057 D5, release 1, as written) ──────────────
    ("a signed-in person whose own step-up did not pass is never offered the old way", CATALOG,
     "    if login and password:\n        from beeverforge.approvals import verify_approver\n",
     "    if False:\n        from beeverforge.approvals import verify_approver\n"),

    ("the old way is tried before the person's own step-up", CATALOG,
     "    answer = ask_step_up(provider, subject, within=window, proof=presented)\n",
     "    if login and password:\n"
     "        from beeverforge.approvals import verify_approver as _first\n"
     "        if _first(login, password, allowed):\n"
     "            return _the_old_way(login, remedy=\"\")\n"
     "    answer = ask_step_up(provider, subject, within=window, proof=presented)\n"),

    ("a step-up that passed is not enough when a login was typed beside it", CATALOG,
     "    if answer is not None and answer.status == SATISFIED:\n",
     "    if answer is not None and answer.status == SATISFIED and not (login and password):\n"),

    ("somebody else's login and password approve the old way for a signed-in person", CATALOG,
     '                                  password=password if own else "",\n'
     '                                  login=approver if approver == subject.id else "", sent=sent)\n',
     "                                  password=password,\n"
     "                                  login=approver, sent=sent)\n"),

    ("no login typed is read as the person's own, the old way", CATALOG,
     '                                  login=approver if approver == subject.id else "", sent=sent)\n',
     "                                  login=approver or subject.id, sent=sent)\n"),

    ("a stale sign-in is not offered the old way", CATALOG,
     "    if login and password:\n        from beeverforge.approvals import verify_approver\n",
     "    if login and password and not redirect:\n        from beeverforge.approvals import verify_approver\n"),

    ("the old way's answer to a person on a token row tells them to send a password", CATALOG,
     "            how = (_how_to_prove_it(provider, has_password=has_password) if answer is not None\n",
     "            how = (_how_to_prove_it(provider, has_password=True) if answer is not None\n"),

    ("a refusal does not say the approver store was asked and did not accept it", CATALOG,
     "        notice = _not_in_the_store(subject.id)\n", ""),

    ("a refusal after the approver store was asked writes no deprecation line", CATALOG,
     "        log.warning(\"%s %s's client sent their own approver login",
     "        (lambda *_: None)(\"%s %s's client sent their own approver login"),

    ("where no step-up can be asked, the old way's remedy is a step-up", CATALOG,
     "                   else _NO_STEP_UP_HERE)\n",
     "                   else _how_to_prove_it(provider, has_password=has_password))\n"),

    # ── a person with no password of their own ───────────────────────────────────────────────
    ("a person on a token row is told to send a password they do not have", CATALOG,
     "    return not callable(has_password) or bool(has_password(subject))\n",
     "    return True\n"),

    ("the local row says everybody has a password", LOCAL,
     "        return person is not None and bool(person.password_hash)\n",
     "        return True\n"),

    ("the token row's refusal leaves out the old way under their own login", CATALOG,
     '            f"or type your own approver login and its password from the approver store, in this "\n'
     '            f"release only; or whoever',
     '            f"or whoever'),

    ("the token row's refusal leaves out the operator's `0`", CATALOG,
     '            f"release only; or whoever runs this deployment sets {STEP_UP_WINDOW_ENV}=0 to "\n'
     '            f"approve with no step-up (tell the operator)")\n',
     '            f"release only")\n'),

    ("the token row's refusal names only the other ways to sign in", CATALOG,
     "    if has_password or _signs_in_by_redirect(provider):\n        return how\n",
     "    if True:\n        return how\n"),
]
