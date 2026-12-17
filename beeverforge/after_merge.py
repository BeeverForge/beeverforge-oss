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

import re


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


#: The most criteria still to be seen a merge note names, each clipped: a note, not the card.
_STILL_SHOWN, _STILL_CLIP = 6, 160


def _inside(expected) -> str:
    """` — criterion 1 only if that run published refunds.json` — the criteria the watch looks
    inside the green run for (`contracts.run.ExpectedArtefact`), or `""` when there is none."""
    said = [f"criterion {e.criterion} only if that run published "
            + (" and ".join(e.names) if e.names else "an artefact")
            for e in list(expected or ())[:_STILL_SHOWN]]
    return (" — " + "; ".join(said) + ", which the factory looks for inside it") if said else ""


def run_unread(env: str, url: str = "") -> str:
    """What the card says when the green run could not be looked inside at all, by a watch whose
    question never came back: not confirmed, and not said to be missing."""
    where = f" ({url})" if url else ""
    return (f"The change is merged and the {env} deploy run went green{where}, but what that run "
            f"published could not be read, so the criteria that name an artefact are not "
            f"confirmed. The people who run the factory have been told, and the factory looks "
            f"again by itself: nobody needs to verify anything.")


def delivered_when_deployed(cfg, still: list[str] | tuple[str, ...] = (), inside=()) -> str:
    """What the card says at the merge when the watched deploy is its last stage: why it is still
    In review, what the factory is watching, and what makes it Done — and, for a card whose
    criteria are seen after the merge (proof at the source), what is still to be seen (`still`,
    `N. text` each): the watched run going green confirms them — and the ones that name an
    artefact (`inside`) only when that run published it."""
    seen = ""
    if still:
        shown = [s if len(s) <= _STILL_CLIP else s[:_STILL_CLIP].rsplit(" ", 1)[0] + "…"
                 for s in list(still)[:_STILL_SHOWN]]
        more = f" (and {len(still) - _STILL_SHOWN} more)" if len(still) > _STILL_SHOWN else ""
        seen = (" Still to be seen after the merge, confirmed by that run going green: "
                + "; ".join(shown) + more + _inside(inside) + ".")
    return (
        f"Merged, but not {_where(cfg.env)} yet: the project's pipeline is putting the change "
        f"{_where(cfg.env)}, and the factory is watching it for up to {cfg.timeout_minutes} "
        f"minutes. "
        f"When it finishes green this card moves to Done and whoever asked for it is told; "
        f"nobody needs to do anything until then.{seen}{_pipeline_watched(cfg)}")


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
    # NOBODY IS ASKED TO VERIFY A DEPLOYMENT (T3). The card said "once the change is live, moving
    # this card to Done tells whoever asked for it", and a business requester was told to check an
    # environment by hand. The factory checks it itself: a later green run of the same pipeline
    # that contains this merge delivers the card (`runtime/later_deploy.py`), and while the deploy
    # keeps failing it is the operators' problem, told to them with the failing stage.
    what = ("failed" if status == "failure"
            else f"was not seen to finish within {minutes} minutes")
    # FOR WHOEVER RUNS THE FACTORY, the act that delivers exactly this card (#979): a change can go
    # live by a route no run of the pipeline shows — a deploy by hand, a trigger that never fired —
    # and then no later green run will ever contain it
    return (f"The change is merged. The {env} deploy {what}, so it is not {_where(env)} yet, and "
            f"the people who run the factory are looking at it. As soon as a later {env} deploy "
            f"contains this change, the factory marks this card done and tells whoever asked: it "
            f"checks that itself, and nobody needs to verify anything."
            f"{OPERATOR}if the change went live by another route, deliver this card with "
            f"{deliver_it(project, issue)}.")


def not_confirmed(env: str, why: str, *, project: str = "", issue: str = "") -> str:
    """What the card says when the watch ended WITHOUT A VERDICT — it could not read the pipeline,
    or failed — and why. Nothing is delivered; the factory reads the pipeline again by itself, in
    its hourly round, and delivers the card when a later deploy contains the change."""
    return (f"The change is merged. The {env} deploy could not be confirmed ({why}), so it is not "
            f"{_where(env)} yet. The factory checks again by itself: as soon as a later {env} "
            f"deploy contains this change, it marks this card done and tells whoever asked, and "
            f"nobody needs to verify anything."
            f"{OPERATOR}should the change have gone live by another route, deliver this card with "
            f"{deliver_it(project, issue)}.")


def deployed_by_hand(who: str) -> str:
    """What the card says when a PERSON says its change is live after the watched deploy held it
    (#979) — who said so, and what it means: the card is Done, as a green deploy makes it."""
    return (f"{who} says the change is live, although the factory did not see the deploy go "
            f"green. This card is Done.")


# ── the platform's own notes, read back ────────────────────────────────────────────────────────

#: THE OPENINGS OF THE NOTES THIS MODULE HAS EVER WRITTEN ON A CARD WHOSE CHANGE IS MERGED and whose
#: delivery is still to come — every version, since a card merged before the lifecycle record
#: existed carries only its note (seen on a deployment: two such cards were taken for "not
#: started"): `not_deployed` now ("The change is merged. …"), and as it was ("The live deploy
#: failed: the change has not reached…", "… was not seen to finish within N minutes: …"); and the
#: merge's own notes (`delivered_when_deployed`, "Merged, but not …"; `watching_a_deploy`,
#: "Merged — …").
_MERGED_NOTE = re.compile(
    r"^\s*(?:The change is merged\b|Merged\b|The \S+ deploy (?:failed|was not seen to finish)\b)")


def says_merged(body: str) -> bool:
    """Whether `body` is one of this module's notes on a card whose change is merged and whose
    delivery is still to come — see `_MERGED_NOTE`. The caller asks only of the platform's own
    comments (`product.board.by_the_platform`)."""
    return bool(_MERGED_NOTE.match(str(body or "")))
