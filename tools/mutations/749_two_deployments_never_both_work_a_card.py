"""#749, proven by breaking it — two deployments that share one board never both work a card.

THE CLAIMS:

  1. A job of a shared board claims its card first; a job that finds it claimed elsewhere ends
     `claimed_elsewhere`, having run nothing but its journal line, and its note names the holder.
  2. The claim activity says `BEEVERFORGE_CLAIMED_ELSEWHERE` once, answers the holder, and a claim
     that cannot be decided is never a win.
  3. The scan leaves a card another deployment claimed in the column before the floor counts it,
     keeps its own and an unread one, starts nothing on a forge that cannot claim, and with
     `shared_board` off builds no forge.
  4. Whoever starts a job stamps the deployment only for a shared board, and the worker knows the
     activity.
"""

TEST = "tests/test_two_deployments_that_share_one_board_never_both_work_a_card.py"
ACTS = "beeverforge/runtime/temporal/activities.py"
WF = "beeverforge/runtime/temporal/workflow.py"
WORKER = "beeverforge/runtime/temporal/worker.py"
CLAIMS = "beeverforge/runtime/claims.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("the job never claims its card",
     WF,
     "        if params.claim_as and workflow.patched(_CLAIM_THE_CARD_FIRST):\n",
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

    ("the poller's start stamps no deployment",
     ACTS,
     "adjust_passes=project.adjust_passes, claim_as=claim_as),",
     'adjust_passes=project.adjust_passes, claim_as=""),'),

    ("a card started by name stamps no deployment",
     CATALOG,
     "                           claim_as=claim_as(found))  # #749",
     '                           claim_as="")  # #749'),

    ("every job claims, shared board or not",
     CLAIMS,
     '    return deployment_id() if shared_board(project) else ""',
     "    return deployment_id()"),

    ("the worker does not register the claim activity",
     WORKER,
     "    # #749 — a job's claim on its card, the first thing a job of a shared board does\n"
     "    claim_card,\n",
     ""),
]
