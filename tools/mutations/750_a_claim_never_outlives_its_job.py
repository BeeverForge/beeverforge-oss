"""#750, proven by breaking it — a claimed card is released when its job ends, and a deployment
releases the claims it holds with no job.

THE CLAIMS:

  1. A release is the holder's only, exactly: its deployment and its run — a release naming no run
     frees no claim that names one; an operator's release (no holder) frees any claim; a claim that
     changed between the read and the release is refused, never read as released.
  2. Each row releases what it read and lists what it holds: GitHub deletes the claim ref with
     `updateRefs` conditional on the object read, reads a ref gone as released, a ref moved as
     changed and a refused update as a failure; Azure DevOps names the claim's own commit as the
     old object and reads a refused update as a failure; the local forge's delete names the holder.
  3. Every terminal ending of a job releases its own claim at the one exit — a park a person
     answers keeps it, and a board nobody shares makes no call.
  4. A card sent back to the queue has its old claim released and claimed again in the new job's
     name.
  5. A stop releases through the worker, after the terminate, only on a shared board, naming the
     run it stopped; a closed card's claim is released naming the run it holds.
  6. At boot the worker releases the claims it holds for a job that is gone — its run not running,
     its card's journal not ending on a park — naming the run it listed; keeps one whose job cannot
     be read; says one line per release; the worker runs the release workflow and activity.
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
STATE = "beeverforge/contracts/state.py"
QUERY = "beeverforge/observability/query.py"
VIEW = "beeverforge/runtime/temporal/view.py"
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
     "    if me is not None and (existing.deployment != me.deployment or existing.run != me.run):\n",
     "    if me is not None and (existing.run != me.run):\n",
     FORGES),

    ("a release ignores which run took the claim",
     BASE,
     "    if me is not None and (existing.deployment != me.deployment or existing.run != me.run):\n",
     "    if me is not None and (existing.deployment != me.deployment):\n",
     FORGES),

    ("a release naming no run frees any run of its deployment",
     BASE,
     "    if me is not None and (existing.deployment != me.deployment or existing.run != me.run):\n",
     "    if me is not None and (existing.deployment != me.deployment\n"
     "                           or (me.run and existing.run != me.run)):\n",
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

    ("GitHub's delete is not conditional on the object it read",
     GITHUB,
     '"{repositoryId: $repo, refUpdates: [{name: $name, beforeOid: $before, "',
     '"{repositoryId: $repo, refUpdates: [{name: $name, force: true, "',
     FORGES),

    ("GitHub reads a refused delete as released",
     GITHUB,
     """        if p.returncode == 0 and '"errors"' not in (p.stdout or ""):\n""",
     "        if True:\n",
     FORGES),

    ("GitHub reads a claim already gone as a failed release",
     GITHUB,
     "        if after is None:\n            return True\n        if after[1] != read_at:\n",
     "        if after[1] != read_at:\n",
     FORGES),

    ("GitHub reads a claim retaken meanwhile as GitHub refusing",
     GITHUB,
     "        if after[1] != read_at:\n            return False\n",
     "",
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
     # re-pinned 2026-12-10: an ending for refinement releases its claim too
     "        if refined or result.state not in _PARKS_KEEP_THE_CLAIM:\n"
     "            await self._release_claim(params)\n",
     ""),

    ("a park a person answers releases its card",
     STATE,
     "KEEPS_ITS_CLAIM = frozenset({JobState.ON_HOLD, JobState.NEEDS_REFINEMENT, JobState.BLOCKED,\n",
     "KEEPS_ITS_CLAIM = frozenset({\n"),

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
     "        claim[\"said\"] = await _the_claim_after(client, found, issue, run=tv.chain_of(described))\n",
     ""),

    ("a stop names no run, and frees whatever run of its deployment holds the card",
     CATALOG,
     "_the_claim_after(client, found, issue, run=tv.chain_of(described))",
     '_the_claim_after(client, found, issue, run="")'),

    ("a stop names the job's latest run, not the one its claim names",
     VIEW,
     '    return str(getattr(info, "first_run_id", "") or getattr(described, "run_id", "") or "")\n',
     '    return str(getattr(described, "run_id", "") or "")\n'),

    ("a stop that could not release says nothing of the claim",
     CATALOG,
     # re-pinned 2026-12-10: the stop's answer says what lets the card start again
     "        f\"or a product admin starts it as it is — whatever that run had in flight is gone.\"\n"
     "        + (f\" {claim['said']}\" if claim[\"said\"] else \"\"),\n",
     "        f\"or a product admin starts it as it is — whatever that run had in flight is gone.\",\n"),

    ("a stop asks the worker on a board nobody shares",
     CATALOG,
     "    if not shared_board(found):\n        return \"\"\n    try:\n"
     "        held = await tv.release_claim_on_worker(client, found.name, issue, run=run)\n",
     "    try:\n"
     "        held = await tv.release_claim_on_worker(client, found.name, issue, run=run)\n"),

    ("a closed card keeps its claim",
     CATALOG,
     "    claim = await _the_closed_cards_claim(proj, issue)\n",
     '    claim = ""\n'),

    ("a closed card names no run",
     CATALOG,
     "    return await _the_claim_after(client, proj, issue, run=holder.run)\n",
     '    return await _the_claim_after(client, proj, issue, run="")\n'),

    ("a closed card with no claim asks the worker anyway",
     CATALOG,
     '    if holder is None:\n        return ""\n    client, unreachable = await _connected()\n',
     "    client, unreachable = await _connected()\n"),

    # ── 6. at boot ─────────────────────────────────────────────────────────────────────────────
    ("the worker never reconciles its claims at boot",
     WORKER,
     "        await _claims.release_orphans(client)\n",
     "        pass\n"),

    ("a claim whose job is running is released at boot",
     CLAIMS,
     "            if await claim_kept(client, project, card, holder) is False]",
     "            if True]"),

    ("a claim whose job could not be read is released at boot",
     CLAIMS,
     "            if await claim_kept(client, project, card, holder) is False]",
     "            if await claim_kept(client, project, card, holder) is not True]"),

    ("a job the engine does not know is read as unknown, and its claim kept for ever",
     CLAIMS,
     "        if exc.status != RPCStatusCode.NOT_FOUND:\n",
     "        if True:\n"),

    ("a running card keeps a claim naming any run",
     CLAIMS,
     "        return tv.chain_of(described) == holder.run\n",
     "        return True\n"),

    ("a card parked on a person loses its claim at the next boot",
     CLAIMS,
     "    return ended in {state.value for state in KEEPS_ITS_CLAIM} and why != A_CANCELLED_JOB\n",
     "    return False\n"),

    ("a cancelled job's on_hold is read as a park, and its left-behind claim kept for ever",
     CLAIMS,
     "    return ended in {state.value for state in KEEPS_ITS_CLAIM} and why != A_CANCELLED_JOB\n",
     "    return ended in {state.value for state in KEEPS_ITS_CLAIM}\n"),

    ("a cancelled job's ending no longer says it was cancelled",
     WF,
     "            await self._journal_outcome(params, JobState.ON_HOLD.value, A_CANCELLED_JOB,\n",
     '            await self._journal_outcome(params, JobState.ON_HOLD.value, "cancelled",\n'),

    ("the boot reads the park from the engine, which forgets it",
     CLAIMS,
     "        ended, why = await asyncio.to_thread(last_ending, project, card)\n",
     '        ended, why = "", ""\n'),

    ("the journal's ending is not read back",
     QUERY,
     '            said = (str(event.get("message") or "").strip(),\n',
     '            said = ("",\n'),

    ("a release that fails at a job's exit fails the job",
     WF,
     "        except Exception:  # noqa: BLE001 — never mask the ending this follows\n"
     "            workflow.logger.warning(\n"
     "                \"#%s ended and its claim could not be released",
     "        except ZeroDivisionError:\n"
     "            workflow.logger.warning(\n"
     "                \"#%s ended and its claim could not be released"),

    ("the boot releases any run of its deployment, not the one it listed",
     CLAIMS,
     "                said = await asyncio.to_thread(release, project, card, holder, forge=forge)\n",
     "                said = await asyncio.to_thread(release, project, card, Holder(deployment=me),\n"
     "                                               forge=forge)\n"),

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
