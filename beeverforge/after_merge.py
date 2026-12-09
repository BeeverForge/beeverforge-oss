"""What follows a merge — the question and the sentence, said once (ADR-0049 slice 5).

THE CARD COULD NOT REACH DONE, AND IT WAS FIXED ON ONE PATH ONLY. `JobState.MERGED` maps to *In
review* on purpose: a merged change is still overseen while it deploys, and the column past it is
written by the promotion tail, which runs only for a manifest that declares `environments:`. A
project without them — which is every project this platform's own onboarding creates — therefore
merged, freed the floor, and left its card in *In review* for ever. The durable workflow learned
that on 2026-08-16 (`workflow.patched("merge-is-the-end-when-nothing-follows")`), and
`orchestrator/machine.py` — what `beeverforge run` and `poll` build, the driver a person on ONE
MACHINE uses before anything durable is started — never did. Two drivers, one question, opposite
answers; found by running the one-machine proof, not by reading either of them.

So the question and the words live here, once, and both drivers ask them.

WHO MAY SAY WHICH SENTENCE. `watching_a_deploy` is the durable path's alone: it spawns the watcher
(`_spawn_deploy_watch`) and can honestly say the factory is looking. The attended driver watches
nothing, so it settles at the merge only when NOTHING follows at all and says the other sentence —
a run that promised a watch nobody is performing would be a worse lie than the silence this fixes.
"""

from __future__ import annotations


def nothing_follows(*, deploy: object = None, environments: object = (), promote: bool = False,
                    ) -> bool:
    """Whether the merge is the end of the road: no deploy watch, no promotion chain, nobody asked.

    `promote` is the durable path's start-time flag; the attended driver has no promotion tail at
    all, so it passes nothing and reads the same answer."""
    return not deploy and not tuple(environments or ()) and not promote


#: WHAT A PRODUCT OWNER READS comes first in every note here, in words that name no setting; what
#: only whoever runs the factory needs (an exact command, a file to edit) follows on its own line,
#: after this introduction, so a reader can stop before it (#998).
OPERATOR = "\nFor whoever runs the factory: "

#: The environments whose name says the change reached the people it is for. "Live" is said of
#: these alone: a change on `staging` is not live, and a note that said so told a product owner a
#: change had shipped that nobody outside the team could see (#998).
_LIVE_NAMES = frozenset({"live", "production", "prod"})


def _where(env: str) -> str:
    """How a note says the change is at `env`: `live` for the production-like one, `on staging`
    for any other."""
    return "live" if str(env).strip().casefold() in _LIVE_NAMES else f"on {env}"


#: What a project that declares neither is told.
NOTHING_FOLLOWS = (
    "Merged — the change is in the project's code and the factory's job on this card is done. "
    "The factory is not watching any deploy, so it cannot say whether the change is live: ask "
    "whoever runs the project's pipeline."
    + OPERATOR + "to have it watch a deploy and tell whoever asked, declare `post_merge_deploy:` "
    "or `environments:` in `.beeverforge/project.yaml` (ONBOARDING §13).")


def no_local_promotion(box: str, step: str = "staging") -> tuple[str, str]:
    """`(what, remedy)` — why a promotion chain cannot be walked on a LOCAL box, and the way out.

    ONE SENTENCE, TWO SPEAKERS (#172). The promotion phase runs the box program with
    `BEEVERFORGE_PROMOTE_PHASE` set, and only a remote box runs that program; a local box runs a
    `JobRunner`, which has no promotion verb. `_run_promotion` said so — but only AFTER THE MERGE,
    the one moment it costs the most: the change is on the base, the job ends failed,
    `_finish_at_the_merge` never runs and the card never reaches Done. Reported by a deployment
    whose manifest declared `environments:` on a local box: `beeverforge doctor` said
    `ok post_merge after a merge: the promotion chain observes …`, `beeverforge conformance` said
    the project was runnable, and the job failed after the merge with this refusal. The doctor now
    says the same words before any card is taken, and it asks this function for them so the two
    cannot drift apart.

    `staging` IS THE DEFAULT because it is the first promotion phase the durable workflow runs
    (`promote_staging`), whatever the manifest calls its stages — `step` is the box program's
    verb, not an environment name. Not called `phase`: here a `phase` with a default is an AGENT
    phase, and `test_every_phase_the_tree_passes_sits_in_EXACTLY_one_set` holds every such
    default to one of the agent phase sets (it went red on the first draft of this function).

    BOTH KEYS in the remedy, because dropping `environments:` alone leaves `promote:` naming stages
    nothing declares, and the manifest refuses to load
    (`Manifest._the_chain_names_only_declared_environments`)."""
    what = (f"the {step!r} promotion phase has no implementation for the local {box!r} box: "
            f"promotion runs the box program on a remote box only")
    remedy = ("run the deployment on a remote box, or drop `environments:` (and `promote:`, which "
              "names them) from the manifest until a local promotion exists")
    return what, remedy


def _pipeline_watched(cfg) -> str:
    """The pipeline's file name, on the operator's line: no use to a product owner (#998)."""
    return f"{OPERATOR}the pipeline watched is `{cfg.workflow}`."


def watching_a_deploy(cfg) -> str:
    """What a project that DOES declare a post-merge deploy is told — said only by a
    driver that really watches it.

    SAID NOW ONLY BY A JOB WHOSE HISTORY PREDATES #448 SLICE 5, which settled its card Done at the
    merge and replays that way. A job merging today says `delivered_when_deployed` instead: the
    deploy is the card's last stage, and the card is Done when it is green, not before."""
    return (
        f"Merged — the factory's job on this card is done. The project's pipeline is putting the "
        f"change {_where(cfg.env)}; the factory is watching it for up to {cfg.timeout_minutes} "
        f"minutes and will say here how it went."
        f"{_pipeline_watched(cfg)}")


# ── the deploy is the last stage (#448 slice 5) ─────────────────────────────────────────────────
#
# DELIVERED MEANS DELIVERED. A project that declares `post_merge_deploy:` and no `environments:`
# was settled Done at the merge, and Done is what a delivery is announced from — so the person who
# asked heard "it is ready, did it work?" while the one stage the project declares had not happened
# and could still fail. The card now waits In review for the watched deploy, and these are what the
# card says at each end of that wait. Team-facing, like the two sentences above.


def delivered_when_deployed(cfg) -> str:
    """What the card says at the merge when the watched deploy is its last stage: why it is still
    In review, what the factory is watching, and what makes it Done."""
    return (
        f"Merged, but not {_where(cfg.env)} yet: the project's pipeline is putting the change "
        f"{_where(cfg.env)}, and the factory is watching it for up to {cfg.timeout_minutes} "
        f"minutes. "
        f"When it finishes green this card moves to Done and whoever asked for it is told; "
        f"nobody needs to do anything until then.{_pipeline_watched(cfg)}")


def deployed(env: str, url: str = "") -> str:
    """What the card says when the watched deploy is green: it reached its last stage."""
    where = f" — {url}" if str(url or "").strip() else ""
    return f"The {env} deploy is green{where}: the change is {_where(env)} and this card is Done."



#: THE ACT A PERSON TAKES ON A CARD HELD HERE (#979): the board's own move into Done, which the
#: action layer accepts from a person for exactly this card — its pull request merged and its
#: watched deploy held it (`catalog._delivered_by_hand`). Named here so the sentence that sends a
#: person to it and the row that answers it cannot drift apart.
DELIVER_IT = "card_move"
#: The column it names: the neutral key, which every board answers whatever it calls its Done.
INTO = "done"


def deliver_it(project: str = "", issue: str = "") -> str:
    """The command that delivers a card its watched deploy held, as a person types it."""
    if not (str(project or "").strip() and str(issue or "").strip()):
        return f"`{DELIVER_IT}` with `column={INTO}`"
    return f"`beeverforge act {DELIVER_IT} -p {project} -i {issue} -P column={INTO}`"


def not_deployed(env: str, status: str, minutes: int, *, project: str = "",
                 issue: str = "") -> str:
    """What the card says when the watched deploy failed or was never seen to finish: nothing is
    delivered, and a person is who moves it on — by the act that does (#979).

    IT NAMED AN ACT THAT WAS REFUSED. "Moving this card to Done is what delivers it", and a person's
    move into Done was refused as the factory's column, while a close recorded the merged card as
    withdrawn. The move now delivers exactly this card, and the sentence names it — on the board,
    and as the command, with the card's own project and number when the watch knows them."""
    what = ("failed" if status == "failure"
            else f"was not seen to finish within {minutes} minutes")
    return (f"The {env} deploy {what}: the change is merged but not {_where(env)}, and nobody "
            f"has been told it is ready. "
            f"Someone who runs the project's pipeline needs to check it; once the change is "
            f"{_where(env)}, moving this card to Done tells whoever asked for it."
            f"{OPERATOR}move the card to Done on the board, or with {deliver_it(project, issue)}.")


def deployed_by_hand(who: str) -> str:
    """What the card says when a PERSON says its change is live after the watched deploy held it
    (#979) — who said so, and what it means: the card is Done, as a green deploy makes it."""
    return (f"{who} says the change is live, although the factory did not see the deploy go "
            f"green. This card is Done.")
