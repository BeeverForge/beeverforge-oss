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
     claim, and `probes_for` wires the probe.
"""

TEST = "tests/test_a_card_is_claimed_once_on_every_forge.py"
BASE = "beeverforge/adapters/forge/base.py"
GH = "beeverforge/adapters/forge/github.py"
ADO = "beeverforge/adapters/forge/azure_devops.py"
LOCAL = "beeverforge/adapters/forge/local.py"
CLAIMS = "beeverforge/runtime/claims.py"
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
     "        if made.returncode == 0:\n            return Claimed(holder)\n",
     "        if True:\n            return Claimed(holder)\n"),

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
     "            if existing is None:\n"
     "                raise ClaimFailed(",
     "            if existing is None:\n"
     "                return Claimed(holder)\n"
     "                raise ClaimFailed("),

    ("Azure DevOps: the first ref the prefix filter answers is the card's claim",
     ADO,
     'r.get("name") == wanted), None)',
     'str(r.get("name")).startswith(wanted)), None)'),

    ("local: a refused insert is a win",
     LOCAL,
     "            return settled(self.claim_holder(card, repo=repo), holder)\n",
     "            return Claimed(holder)\n"),

    ("local: the claim is keyed by the card alone, across repositories",
     LOCAL,
     "        where, key = self.clone_url(repo), claim_key(card)\n",
     '        where, key = "", claim_key(card)\n'),

    ("a double that answers everything reads as a row that can claim",
     BASE,
     'return "atomic" if able and not _a_double(forge) else "unsupported"',
     'return "atomic" if able else "unsupported"'),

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

    ("doctor's probe says off for a project that has it on",
     DOCTOR,
     "    if not shared_board(project):\n        return False, \"\", \"\"\n",
     '    if True:\n        return False, "", ""\n'),
]
