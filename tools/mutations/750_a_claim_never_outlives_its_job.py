"""#750, proven by breaking it — a claimed card is released when its job ends, and a deployment
releases the claims it holds with no job.

THE CLAIMS:

  1. A release is the holder's only: its deployment, and its run when it names one; an operator's
     release (no holder) frees any claim; a claim that changed between the read and the release is
     refused, never read as released.
  2. Each row releases what it read and lists what it holds: GitHub deletes the claim ref and reads
     a gone ref as released; Azure DevOps names the claim's own commit as the old object and reads
     a refused update as a failure; the local forge's delete names the holder.
  3. Every terminal ending of a job releases its own claim at the one exit — a park a person
     answers keeps it, and a board nobody shares makes no call.
  4. A card sent back to the queue has its old claim released and claimed again in the new job's
     name.
  5. A stop releases through the worker, after the terminate, and only on a shared board; a
     closed card's claim is released.
  6. At boot the worker releases the claims it holds whose job is not running, keeps one whose job
     cannot be read, says one line per release; the worker runs the release workflow and activity.
  7. Doctor fails, naming the cards, on claims held with no job running.
  8. `claim_release` is the operator's, on the floor, audited with the holder the claim had, and
     refuses a card with no claim by name.
"""

TEST = "tests/test_a_claim_never_outlives_its_job.py"
FORGES = "tests/test_a_claim_is_released_on_every_forge.py"
BASE = "beeverforge/adapters/forge/base.py"
GITHUB = "beeverforge/adapters/forge/github.py"
AZURE = "beeverforge/adapters/forge/azure_devops.py"
LOCAL = "beeverforge/adapters/forge/local.py"
CLAIMS = "beeverforge/runtime/claims.py"
ACTS = "beeverforge/runtime/temporal/activities.py"
WF = "beeverforge/runtime/temporal/workflow.py"
WORKER = "beeverforge/runtime/temporal/worker.py"
CATALOG = "beeverforge/actions/catalog.py"
LAYER = "beeverforge/actions/__init__.py"
DOCTOR = "beeverforge/doctor.py"

MUTATIONS = [
    # ── 1. only the holder releases ─────────────────────────────────────────────────────────────
    ("a release ignores whose deployment holds the claim",
     BASE,
     "    if me is not None and (existing.deployment != me.deployment\n",
     "    if me is not None and (False\n",
     FORGES),

    ("a release ignores which run took the claim",
     BASE,
     "                           or (me.run and existing.run != me.run)):\n",
     "                           or False):\n",
     FORGES),

    ("a claim that changed between the read and the release is read as released",
     BASE,
     "    if not forge.unclaim(card, existing, repo=repo):  # type: ignore[attr-defined]\n",
     "    if False:\n",
     FORGES),

    ("a claim key no longer reads back as its card",
     BASE,
     "            out.append(int(key[i + 1:i + 3], 16))\n",
     "            out += key[i + 1:i + 3].encode()\n",
     FORGES),

    # ── 2. each row ─────────────────────────────────────────────────────────────────────────────
    ("GitHub deletes a claim another holder has",
     GITHUB,
     "        if current != holder:\n            return False\n",
     "",
     FORGES),

    ("GitHub reads a claim already gone as a failed release",
     GITHUB,
     '"Reference does not exist" in f"{p.stderr',
     '"never answered" in f"{p.stderr',
     FORGES),

    ("GitHub lists no claim",
     GITHUB,
     "            if found is not None:\n                out.append((key, found))\n        return out\n\n    def latest_tag",
     "            pass\n        return out\n\n    def latest_tag",
     FORGES),

    ("Azure deletes whatever the claim ref points at now",
     AZURE,
     '"oldObjectId": str(row.get("objectId") or ""),',
     '"oldObjectId": "0" * 40,',
     FORGES),

    ("Azure reads a refused ref update as released",
     AZURE,
     'answers[0].get("success") is True:',
     "True:",
     FORGES),

    ("the local delete no longer names the holder",
     LOCAL,
     '"DELETE FROM claims WHERE repo = ? AND card = ? AND deployment = ? AND run = ?",\n'
     "                (where, key, holder.deployment, holder.run))",
     '"DELETE FROM claims WHERE repo = ? AND card = ?",\n'
     "                (where, key))",
     FORGES),

    # ── 3. every ending releases its own claim ─────────────────────────────────────────────────
    ("a job that returns releases nothing",
     WF,
     "        if result.state not in _PARKS_KEEP_THE_CLAIM:\n            await self._release_claim(params)\n",
     ""),

    ("a park a person answers releases its card",
     WF,
     "_PARKS_KEEP_THE_CLAIM = frozenset({JobState.ON_HOLD, JobState.NEEDS_REFINEMENT,\n"
     "                                   JobState.BLOCKED, JobState.PAUSED,\n",
     "_PARKS_KEEP_THE_CLAIM = frozenset({JobState.PAUSED,\n"),

    ("a failed job releases nothing",
     WF,
     "            await self._release_claim(params)  # failed: the card is free (#750)\n",
     ""),

    ("a stopped (cancelled) job releases nothing",
     WF,
     "            await self._release_claim(params, shield=True)  # stopped: the card is free (#750)\n",
     ""),

    ("a job of a board nobody shares asks its forge to release",
     WF,
     "        if not params.shared_board or not workflow.patched(_RELEASE_THE_CLAIM_AT_THE_END):\n",
     "        if not workflow.patched(_RELEASE_THE_CLAIM_AT_THE_END):\n"),

    ("a job's release frees whatever holder the claim names",
     ACTS,
     "    left = await _release_as(project, inp.issue, me, _forge_for(project),\n",
     "    left = await _release_as(project, inp.issue, None, _forge_for(project),\n"),

    ("a release says no BEEVERFORGE_CLAIM_RELEASED line",
     ACTS,
     '"BEEVERFORGE_CLAIM_RELEASED %s#%s held by %s — %s"',
     '"claim released %s#%s held by %s — %s"'),

    # ── 4. a card sent back to the queue ───────────────────────────────────────────────────────
    ("a card started again keeps the old job's claim",
     ACTS,
     "        if inp.run and isinstance(said, Claimed) and said.holder.run != inp.run:\n",
     "        if False:\n"),

    # ── 5. a stop and a close ───────────────────────────────────────────────────────────────────
    ("a stop no longer releases the claim",
     CATALOG,
     "        claim[\"said\"] = await _the_claim_after(client, found, issue)\n",
     ""),

    ("a stop that could not release says nothing of the claim",
     CATALOG,
     "        f\"the beginning, so whatever that run had in flight is gone.\"\n"
     "        + (f\" {claim['said']}\" if claim[\"said\"] else \"\"),\n",
     "        f\"the beginning, so whatever that run had in flight is gone.\",\n"),

    ("a stop asks the worker on a board nobody shares",
     CATALOG,
     "    if not shared_board(found):\n        return \"\"\n    try:\n"
     "        held = await tv.release_claim_on_worker(client, found.name, issue)\n",
     "    try:\n"
     "        held = await tv.release_claim_on_worker(client, found.name, issue)\n"),

    ("a closed card keeps its claim",
     CATALOG,
     "    claim = await _the_closed_cards_claim(proj, issue)\n",
     '    claim = ""\n'),

    # ── 6. at boot ─────────────────────────────────────────────────────────────────────────────
    ("the worker never reconciles its claims at boot",
     WORKER,
     "        await _claims.release_orphans(client)\n",
     "        pass\n"),

    ("a claim whose job is running is released at boot",
     CLAIMS,
     "if await job_running(client, project.name, card) is False]",
     "if True]"),

    ("a claim whose job could not be read is released at boot",
     CLAIMS,
     "if await job_running(client, project.name, card) is False]",
     "if await job_running(client, project.name, card) is not True]"),

    ("a job the engine does not know is read as unknown, and its claim kept for ever",
     CLAIMS,
     "        if exc.status == RPCStatusCode.NOT_FOUND:\n            return False\n",
     "        if exc.status == RPCStatusCode.NOT_FOUND:\n            return None\n"),

    ("the boot says no line for a release",
     CLAIMS,
     '"BEEVERFORGE_CLAIM_RELEASED_AT_BOOT %s#%s',
     '"released at boot %s#%s'),

    ("the claims held are read whoever holds them",
     CLAIMS,
     "            if holder.deployment == deployment]",
     "            if True]"),

    ("the worker does not run the release workflow",
     WORKER,
     "                   ClaimReleaseWorkflow],",
     "                   ],"),

    ("the worker does not know the release activity",
     WORKER,
     "    # #750 — a job's claim released at its exit, and by the worker for a job that is gone\n"
     "    release_claim,\n",
     ""),

    # ── 7. doctor ──────────────────────────────────────────────────────────────────────────────
    ("doctor passes a deployment holding claims with no job",
     DOCTOR,
     '        "claims", False,\n',
     '        "claims", True,\n'),

    ("doctor prints no claims line",
     DOCTOR,
     "          if probes.shared_board and probes.held_claims else []),",
     "          if False else []),"),

    ("doctor reads the claims of a board nobody shares",
     DOCTOR,
     '    if not on:\n        return Finding("claims", True, "shared_board is off',
     '    if False:\n        return Finding("claims", True, "shared_board is off'),

    # ── 8. the operator's release ──────────────────────────────────────────────────────────────
    ("claim_release no longer needs the operator",
     CATALOG,
     "            run=_claim_release,\n",
     "            run=_claim_release,\n            needs_admin=False,\n"),

    ("claim_release moves off the floor",
     CATALOG,
     "            run=_claim_release,\n",
     "            run=_claim_release,\n            scope=PRODUCT,\n"),

    ("the audit line does not name the holder the claim had",
     LAYER,
     '        out["previous"] = str(outcome.data.get("previous") or "")\n',
     "        pass\n"),

    ("a card with no claim is not refused by name",
     CATALOG,
     "    if not isinstance(said, Released):\n        return refused(NOT_FOUND,",
     "    if False:\n        return refused(NOT_FOUND,"),
]
