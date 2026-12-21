"""#749, proven by breaking it — two deployments that share one board never both work a card.

THE CLAIMS:

  1. A job of a shared board claims its card first; a job that finds it claimed elsewhere ends
     `claimed_elsewhere`, having run nothing but its journal line, and its note names the holder.
  2. The claim activity says `BEEVERFORGE_CLAIMED_ELSEWHERE` once, answers the holder, and a claim
     that cannot be decided is never a win.
  3. The scan leaves a card another deployment claimed in the column before the floor counts it,
     keeps its own and an unread one, starts nothing on a forge that cannot claim, and with
     `shared_board` off builds no forge.
  4. Whoever starts a job stamps only whether its board is shared; the worker that runs the claim
     names the deployment, and the worker knows the activity.
  5. A card worked without the engine — the non-durable start, `run`, `poll` — is refused on a
     shared board.
  6. A claim GitHub did not answer (5xx) is asked again, and the card worked.
"""

TEST = "tests/test_two_deployments_that_share_one_board_never_both_work_a_card.py"
ACTS = "beeverforge/runtime/temporal/activities.py"
WF = "beeverforge/runtime/temporal/workflow.py"
WORKER = "beeverforge/runtime/temporal/worker.py"
CLAIMS = "beeverforge/runtime/claims.py"
CATALOG = "beeverforge/actions/catalog.py"
CLI = "beeverforge/cli.py"

MUTATIONS = [
    ("the job never claims its card",
     WF,
     "        if params.shared_board and workflow.patched(_CLAIM_THE_CARD_FIRST):\n",
     "        if False:\n"),

    ("a job that found its card claimed elsewhere works it anyway",
     WF,
     "            if elsewhere is not None:\n                return elsewhere\n",
     "            pass\n"),

    ("the ending's note no longer names the holder",
     WF,
     'note=f"another deployment, {holder}, holds this card',
     'note=f"another deployment, someone, holds this card'),

    ("the claim activity answers a held card as this deployment's",
     ACTS,
     "        return str(said.holder)\n",
     '        return ""\n'),

    ("the claim activity no longer says BEEVERFORGE_CLAIMED_ELSEWHERE",
     ACTS,
     '"BEEVERFORGE_CLAIMED_ELSEWHERE %s#%s %s',
     '"claimed elsewhere %s#%s %s'),

    ("a claim that cannot be decided is a win",
     ACTS,
     '        raise ApplicationError(str(exc), type="ClaimFailed", non_retryable=True) from exc\n',
     '        return ""\n'),

    ("the scan no longer leaves a card claimed elsewhere in the column",
     ACTS,
     "    admitted = await _not_claimed_elsewhere(project, admitted)\n",
     ""),

    ("the scan reads claims with shared_board off",
     ACTS,
     "    if not admitted or not claims.shared_board(project):\n",
     "    if not admitted:\n"),

    ("the scan drops a card this deployment holds too",
     ACTS,
     "        if holder is not None and holder.deployment != me:\n",
     "        if holder is not None:\n"),

    ("the scan starts cards on a forge that cannot claim",
     ACTS,
     'project.name, display_name(forge))\n        return []\n',
     'project.name, display_name(forge))\n'),

    ("an unread claim drops the card instead of leaving it to its job",
     ACTS,
     '"before working it", project.name, ref, str(exc)[:160])\n'
     "            kept.append(ref)\n",
     '"before working it", project.name, ref, str(exc)[:160])\n'),

    ("the poller's start does not say the board is shared",
     ACTS,
     # re-pinned 2026-12-20: the pickup position rides after the shared board (#507)
     "adjust_passes=project.adjust_passes, shared_board=claims_first,\n"
     "                          queue_position=len(started) + 1),",
     "adjust_passes=project.adjust_passes, shared_board=False,\n"
     "                          queue_position=len(started) + 1),"),

    ("a card started by name does not say the board is shared",
     CATALOG,
     "                           shared_board=shared_board(found))  # #749",
     "                           shared_board=False)  # #749"),

    ("every project shares its board",
     CLAIMS,
     '    return getattr(project, "shared_board", False) is True',
     "    return True"),

    ("the claim names a deployment the worker did not decide",
     ACTS,
     "    me = Holder(deployment=claims.deployment_id(), run=inp.run)\n"
     "    project = ProjectRegistry().get(inp.project)\n",
     '    me = Holder(deployment="the-starters-name", run=inp.run)\n'
     "    project = ProjectRegistry().get(inp.project)\n"),

    ("a claim GitHub did not answer fails the job instead of being asked again",
     ACTS,
     "    except ClaimFailed as exc:\n",
     "    except Exception as exc:\n"),

    ("the non-durable start works a shared board's card without a claim",
     CATALOG,
     "        if why := refused_without_the_engine(found):\n"
     "            return refused(CONFLICT, why)\n",
     ""),

    ("`run` works a shared board's card without a claim",
     CLI,
     "    _not_on_a_shared_board(project)\n"
     "    from beeverforge.runtime.start_scope import refusal as start_scope_refusal\n",
     "    from beeverforge.runtime.start_scope import refusal as start_scope_refusal\n"),

    ("`poll` works a shared board's cards without a claim",
     CLI,
     "    _not_on_a_shared_board(project)\n"
     "    from beeverforge.adapters.board import build_board\n",
     "    from beeverforge.adapters.board import build_board\n"),

    ("no door refuses a shared board without the engine",
     CLAIMS,
     '    if not shared_board(project):\n        return ""\n    return (f"{project.name} shares',
     '    if True:\n        return ""\n    return (f"{project.name} shares'),

    ("the worker does not register the claim activity",
     WORKER,
     # re-pinned: the id the worker claims as is registered beside the claim (review, #749)
     "    claim_card, the_claim_id,\n",
     "    the_claim_id,\n"),

    ("the worker does not register the activity that answers its claim id",
     WORKER,
     "    claim_card, the_claim_id,\n",
     "    claim_card,\n"),

    ("the real worker does not register doctor's deployment probe",
     WORKER,
     "                   GateKeyProbeWorkflow,\n"
     "                   # `beeverforge doctor`'s other question: which id does this worker claim as?\n"
     "                   DeploymentProbeWorkflow,",
     "                   GateKeyProbeWorkflow,"),
]
