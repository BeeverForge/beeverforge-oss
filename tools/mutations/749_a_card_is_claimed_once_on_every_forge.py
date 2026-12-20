"""#749, proven by breaking it — a card is claimed once on every forge: only one deployment can win
it, the deployment that already holds it wins it again, and a failure is never a win.

THE CLAIMS:

  1. GitHub: the claim ref is `refs/beeverforge/claims/<card>`, created at an annotated tag whose
     message names deployment and run; `422 Reference already exists` is the holder's claim, and
     any other refusal raises; a claim that is not there reads as None.
  2. Azure DevOps: one push with `oldObjectId` zeroes; a refusal with no claim there raises; the
     claim of `4` is not `41`'s.
  3. Local: a unique insert, per repository.
  4. A claim the same deployment holds is `Claimed`, whatever the run.
  5. A row without an atomic create (or a double) reports `claims: unsupported` and never claims.
  6. The deployment's id: configured, else namespace and task queue.
  7. `doctor` prints the deployment and `shared_board`, refuses the setting on a forge that cannot
     claim and while the id is derived, and `probes_for` wires the probe.
  8. GitHub: a 5xx is not a refusal — the claim is read back (Claimed or HeldBy), and with none
     there `ClaimUnanswered` is raised, which is retried, never `ClaimFailed`.
  9. Two different cards never share a claim key; a Holder cannot be changed.
 10. Azure DevOps: a 5xx or no answer is not a refusal — read back, else `ClaimUnanswered`; a 4xx
     stays `ClaimFailed`.
 11. `doctor` judges the id the WORKER claims as: its own on the worker, else the live worker's
     answer through the engine — never a record on disk — and fails closed with none; it asks only
     for a shared board, once per doctor.
"""

TEST = "tests/test_a_card_is_claimed_once_on_every_forge.py"
#: the live worker's answer runs on the engine, in the two-deployments file
WORKFLOW_TEST = "tests/test_two_deployments_that_share_one_board_never_both_work_a_card.py"
BASE = "beeverforge/adapters/forge/base.py"
GH = "beeverforge/adapters/forge/github.py"
ADO = "beeverforge/adapters/forge/azure_devops.py"
LOCAL = "beeverforge/adapters/forge/local.py"
CLAIMS = "beeverforge/runtime/claims.py"
WORKER = "beeverforge/runtime/temporal/worker.py"
ACTS = "beeverforge/runtime/temporal/activities.py"
VIEW = "beeverforge/runtime/temporal/view.py"
DOCTOR = "beeverforge/doctor.py"

MUTATIONS = [
    ("the claim lives among the tags, where a release and `latest_tag` read it",
     BASE,
     'CLAIM_REFS = "refs/beeverforge/claims/"',
     'CLAIM_REFS = "refs/tags/beeverforge-claim-"'),

    ("the tag's message names the deployment only, not the job's run",
     GH,
     '"-f", f"message={holder.message()}",',
     '"-f", f"message=deployment: {holder.deployment}",'),

    ("GitHub: every answer to the ref's create is a win",
     GH,
     "        if made.returncode == 0:\n            return Claimed(holder=holder)\n",
     "        if True:\n            return Claimed(holder=holder)\n"),

    ("GitHub: `422 Reference already exists` is no longer read as the holder's claim",
     GH,
     'if "Reference already exists" in f"{made.stderr',
     'if "Reference already taken" in f"{made.stderr'),

    ("GitHub: an absent claim (404) is an error, not None",
     GH,
     'if "HTTP 404" in (p.stderr or ""):',
     'if "HTTP 4040" in (p.stderr or ""):'),

    ("the holder is decided by the run, not the deployment: its own resume is held",
     BASE,
     "    if existing.deployment == me.deployment:\n",
     "    if existing == me:\n"),

    ("Azure DevOps: the ref update no longer names oldObjectId as zeroes",
     ADO,
     '"oldObjectId": "0" * 40}],',
     '"oldObjectId": "f" * 40}],'),

    ("Azure DevOps: a refusal with no claim there is a win",
     ADO,
     # re-pinned: an unanswered push is asked again before a refusal is raised (review, #749)
     "            if existing is None:\n"
     "                _raise_if_unanswered(exc, card, target)\n",
     "            if existing is None:\n"
     "                return Claimed(holder=holder)\n"),

    ("Azure DevOps: the first ref the prefix filter answers is the card's claim",
     ADO,
     'r.get("name") == wanted), None)',
     'str(r.get("name")).startswith(wanted)), None)'),

    ("local: a refused insert is a win",
     LOCAL,
     "            return settled(self.claim_holder(card, repo=repo), holder)\n",
     "            return Claimed(holder=holder)\n"),

    ("local: the claim is keyed by the card alone, across repositories",
     LOCAL,
     "        where, key = self.clone_url(repo), claim_key(card)\n        try:\n",
     '        where, key = "", claim_key(card)\n        try:\n'),

    ("a double that answers everything reads as a row that can claim",
     BASE,
     'return "atomic" if can(forge, "claims") and not _a_double(forge) else "unsupported"',
     'return "atomic" if can(forge, "claims") else "unsupported"'),

    ("a row without an atomic create is asked to claim anyway",
     BASE,
     '    if claims_of(forge) != "atomic":\n        raise ClaimFailed(f"{display_name(forge)} '
     'reports claims: unsupported — it has no create "\n',
     '    if False:\n        raise ClaimFailed(f"{display_name(forge)} '
     'reports claims: unsupported — it has no create "\n'),

    ("the configured deployment id is ignored",
     CLAIMS,
     "    if named:\n        return named\n",
     ""),

    ("the derived id drops the task queue",
     CLAIMS,
     '    return f"{space}/{TASK_QUEUE}"',
     "    return space"),

    ("doctor passes shared_board on a forge that cannot claim",
     DOCTOR,
     '    if claims != "atomic":\n',
     "    if False:\n"),

    ("doctor prints neither the deployment nor shared_board",
     DOCTOR,
     '           _guarded("shared_board", lambda: _shared_board(probes))]\n'
     "          if probes.shared_board else []),\n",
     '           _guarded("shared_board", lambda: _shared_board(probes))]\n'
     "          if False else []),\n"),

    ("`probes_for` does not wire the shared_board probe",
     DOCTOR,
     "        shared_board=lambda: _shared_board_probe(project),\n",
     ""),

    ("doctor passes a shared board while the deployment id is derived",
     DOCTOR,
     # re-pinned: doctor judges the worker's id, not its own process's (review, #749)
     "    if not configured:\n        return Finding(\n",
     "    if False:\n        return Finding(\n"),

    ("GitHub: a 5xx on the ref's create is refused without reading the claim back",
     GH,
     '        if _A_5XX.search(made.stderr or ""):\n            existing = ',
     '        if False:\n            existing = '),

    ("GitHub: a 5xx with no claim there is a refusal, never asked again",
     GH,
     '        if _A_5XX.search(p.stderr or ""):\n            raise ClaimUnanswered(',
     '        if False:\n            raise ClaimUnanswered('),

    ("GitHub: nothing answering is read as anything but a 5xx",
     GH,
     '_A_5XX = re.compile(r"\\bHTTP 5\\d\\d\\b")',
     '_A_5XX = re.compile(r"\\bHTTP 9\\d\\d\\b")'),

    ("ClaimUnanswered is a ClaimFailed, which the job never retries",
     BASE,
     "class ClaimUnanswered(RuntimeError):",
     "class ClaimUnanswered(ClaimFailed):"),

    ("two cards that differ only in a character git does not take share a key",
     BASE,
     '                   else "".join(f"_{b:02X}" for b in ch.encode()) for ch in bare)',
     '                   else "-" for ch in bare)'),

    ("`_` is kept as it is, so an escape and a card collide",
     BASE,
     '    return "".join(ch if (ch.isascii() and ch.isalnum()) or ch == "-"',
     '    return "".join(ch if (ch.isascii() and ch.isalnum()) or ch in "-_"'),

    ("a Holder can be changed after it was made",
     BASE,
     "    model_config = ConfigDict(frozen=True)\n\n    deployment: str",
     "    deployment: str"),

    ("Azure DevOps: a push not answered with no claim there is a refusal, never asked again",
     ADO,
     "                _raise_if_unanswered(exc, card, target)\n"
     "                raise ClaimFailed(f\"Azure DevOps refused the claim",
     "                raise ClaimFailed(f\"Azure DevOps refused the claim"),

    ("Azure DevOps: a claim read not answered is a refusal, never asked again",
     ADO,
     "            _raise_if_unanswered(exc, card, target)\n            raise ClaimFailed(f\"Azure "
     "DevOps did not answer the claim of {card} in {target} \"\n"
     "                              f\"({str(exc)[:200]})\") from exc\n        row = ",
     "            raise ClaimFailed(f\"Azure "
     "DevOps did not answer the claim of {card} in {target} \"\n"
     "                              f\"({str(exc)[:200]})\") from exc\n        row = "),

    ("Azure DevOps: no answer at all (no status) is read as a refusal",
     ADO,
     "    if status is None or (isinstance(status, int) and status >= 500):\n",
     "    if isinstance(status, int) and status >= 500:\n"),

    ("Azure DevOps: a 5xx is read as a refusal",
     ADO,
     "    if status is None or (isinstance(status, int) and status >= 500):\n",
     "    if status is None:\n"),

    ("Azure DevOps: a 4xx is asked again, as if not answered",
     ADO,
     "    if status is None or (isinstance(status, int) and status >= 500):\n",
     "    if status is None or (isinstance(status, int) and status >= 400):\n"),

    ("doctor off the worker judges its own environment, not the worker's record",
     CLAIMS,
     "    if _this_is_the_worker():\n        return deployment_id(), deployment_id_configured()\n",
     "    if True:\n        return deployment_id(), deployment_id_configured()\n"),

    ("doctor with no worker's id known passes a shared board",
     DOCTOR,
     "    known = the_workers_deployment()\n    if known is None:\n        return Finding(\n"
     "            \"shared_board\", False,",
     "    known = the_workers_deployment()\n    if known is None:\n        return Finding(\n"
     "            \"shared_board\", True,"),

    ("the live worker answers a derived id as configured",
     ACTS,
     "    return ClaimId(deployment=claims.deployment_id(), "
     "configured=claims.deployment_id_configured())\n",
     "    return ClaimId(deployment=claims.deployment_id(), configured=True)\n",
     WORKFLOW_TEST),

    ("the probe reads the worker's answer as configured whatever it says",
     VIEW,
     '    return str(getattr(said, "deployment", "") or ""), getattr(said, "configured", False) '
     'is True\n',
     '    return str(getattr(said, "deployment", "") or ""), True\n',
     WORKFLOW_TEST),

    ("doctor off the worker reads a record on disk, not the live worker",
     CLAIMS,
     "        named, configured = _ask_the_worker()\n",
     "        import json as _json\n"
     "        from beeverforge.namespace import _state_dir as _sd\n"
     "        _rec = _json.loads((_sd() / \"deployment-worker.json\").read_text())\n"
     "        named, configured = _rec[\"id\"], _rec[\"configured\"]\n"),

    ("doctor asks the worker for a project whose board is not shared",
     DOCTOR,
     "    if not on and not _this_is_the_worker():\n",
     "    if False:\n"),

    ("doctor asks the worker again for every line and project",
     CLAIMS,
     "    if _answer is not None and now - _answer[0] < _ANSWER_KEPT_FOR:\n",
     "    if False:\n"),

    ("doctor's deployment line names this process's id, not the worker's",
     DOCTOR,
     '    return Finding("deployment", True, f"this deployment\'s worker is {named} ({source})")',
     '    from beeverforge.runtime.claims import deployment_id\n'
     '    return Finding("deployment", True, f"this deployment\'s worker is {deployment_id()} '
     '({source})")'),

    ("doctor's probe says off for a project that has it on",
     DOCTOR,
     "    if not shared_board(project):\n        return False, \"\", \"\"\n",
     '    if True:\n        return False, "", ""\n'),
]
