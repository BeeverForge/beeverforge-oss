"""A merged change is delivered when a later green deploy contains it — the platform checks, never
the person (T3).

SEEN ON A DEPLOYMENT: a card's change merged, the deploy run that followed failed, and the card sat
in Needs Action for days saying "Once the deploy is green, moving this card to Done is what
delivers it". A later run of the same pipeline went green. Asked about the card, the product owner
role told a business requester to "check in DEV that the record is there" — "how can I know
this?". Six cards of one project went this way; an operator closed three by hand.

WHETHER A LATER RUN CARRIES THE CHANGE IS ANCESTRY: the run's commit contains the card's merge
commit when the merge is that commit or one of its ancestors — a question the forge answers
(`DeployHistoryForge.contains`). So, for a card its watched deploy left undelivered, `look` reads
the pipeline's latest runs on the default branch, newest first, and asks the forge of each green
one whether it contains the merge: the first that does is the PROOF the card is delivered — the
run, its commit, "contains the merge of this card" — and the card goes to Done with it on its
record and its requester is told (the door's `delivered`). A green run that does not contain the
merge ends the look: no older run can.

WHILE THE DEPLOY KEEPS FAILING, it is the operators' problem: `failing` is the newest failed run,
with its stage, link and the end of its log when the forge can say (`deploy_failure`), for the one
telling of the operators and for the card's record, where the roles read why a deploy failed.

NEVER RAISES. A forge that cannot list the runs, or cannot tell whether one contains the merge, is
`why`: the card is not delivered on a guess, and it is looked at again on the next round.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.runtime.later_deploy")

#: How many of the pipeline's latest runs one look reads, and how many of the green ones that
#: contain the merge it looks inside, for a card whose criteria name an artefact.
RUNS_READ = 20
RUNS_OPENED = 5


@dataclass(frozen=True)
class Proof:
    """The run that delivers a card: a green run of the watched pipeline whose commit contains the
    card's merge commit."""

    run: str
    sha: str
    url: str
    at: str = ""
    merge: str = ""
    #: what the run was seen to have published for the card's criteria (`run_contents.Seen`), None
    #: for a card that names no artefact
    seen: object = None

    def facts(self) -> dict:
        return {"run": self.run, "run_sha": self.sha, "run_url": self.url, "run_at": self.at,
                "merge_sha": self.merge}


@dataclass(frozen=True)
class Look:
    """What one look found: the `proof`, or the newest `failing` run (`{id, sha, url, at,
    stage, excerpt}`), and `why` when something could not be read."""

    proof: Proof | None = None
    failing: dict | None = None
    why: str = ""


def look(forge, *, merge_sha: str, workflow: str, branch: str, limit: int = RUNS_READ,
         expected=(), language: str | None = None) -> Look:
    """Whether a run of `workflow` on `branch` after the merge `merge_sha` delivers it — see the
    module. One list of runs, then one ancestry question per green run, newest first, until one
    answers.

    `expected` (`contracts.run.ExpectedArtefact`s): the card's criteria name what the run must have
    published, and a green run that contains the merge delivers it ONLY when it has that
    (`run_contents.look`) — the newest one that does, among the first `RUNS_OPENED`. When none
    does, `why` is what the newest of them lacks, in `language`, or that it could not be read."""
    from beeverforge.adapters.forge.base import contains_of, deploy_runs_of
    from beeverforge.contracts.forge_capabilities import can, cannot
    from beeverforge.runtime import run_contents
    from beeverforge.runtime.failure_evidence import read_deploy_failure

    if not merge_sha:
        return Look(why="the card's merge commit is not known")
    runs = deploy_runs_of(forge, workflow=workflow, branch=branch, limit=limit)
    if runs is None:
        return Look(why=f"the forge could not list the runs of {workflow} on {branch}"
                    + ("" if can(forge, "deploy_history")
                       else f": {cannot(forge, 'deploy_history')}"))
    failing: dict | None = None
    unknown = opened = 0
    older_cannot = False    # a green run without the merge was met: no older one has it
    lacking = None      # what the newest green run that contains the merge does not have
    for run in runs:
        status, sha = str(run.get("status") or ""), str(run.get("sha") or "")
        if status == "failure" and failing is None:
            failing = dict(run)
        if status != "success" or not sha:
            continue
        said = contains_of(forge, sha=merge_sha, commit=sha)
        if said is True:
            seen = run_contents.look(forge, run=str(run.get("id") or ""),
                                     expected=expected) if expected else None
            if seen is not None and not seen.ok:
                lacking = lacking or seen
                opened += 1
                if opened >= RUNS_OPENED:
                    break
                continue
            return Look(proof=Proof(run=str(run.get("id") or ""), sha=sha,
                                    url=str(run.get("url") or ""), at=str(run.get("at") or ""),
                                    merge=merge_sha, seen=seen))
        if said is False:
            # THE NEWEST GREEN RUN THAT DOES NOT CARRY IT: no older one can, on a branch
            older_cannot = True
            break
        unknown += 1
    if failing is not None and failing.get("id"):
        failing.update(read_deploy_failure(forge, run=str(failing["id"])) or {})
    why = (f"the forge could not tell whether {unknown} green run(s) contain the merge"
           if unknown else "")
    if lacking is not None:
        why = run_contents.findings(lacking, language=language)
    elif not why and not older_cannot and len(runs) >= limit:
        why = f"only the newest {limit} runs of {workflow} were looked at"
    return Look(failing=failing, why=why)


# ── what is said ───────────────────────────────────────────────────────────────────────────────

_DELIVERED = {
    "en": ("Delivered: the {env} deploy run {run} went green on commit {sha}, which contains the "
           "merge of this card ({merge}). {url}"),
    "pt-BR": ("Entregue: a execução {run} do deploy de {env} ficou verde no commit {sha}, que "
              "contém o merge deste cartão ({merge}). {url}"),
}
_BEING_LOOKED_AT = {
    "en": ("The change is merged. The {env} deploy that should bring it live did not go green, "
           "and the people who run the factory are looking at it. This card is delivered as "
           "soon as a later deploy contains it — the factory checks that itself; nobody needs "
           "to verify anything."),
    "pt-BR": ("A mudança foi integrada. O deploy de {env} que deveria colocá-la no ar não ficou "
              "verde, e quem opera a fábrica está olhando. Este cartão é entregue assim que um "
              "deploy seguinte a contiver — a fábrica verifica isso sozinha; ninguém precisa "
              "conferir nada."),
}
_FOR_OPERATORS = {
    "en": ("{project}#{issue}: the {env} deploy {what}{stage} — {url}\n{excerpt}\nThe card is "
           "merged and waits for a green deploy that contains it; the factory delivers it then."),
    "pt-BR": ("{project}#{issue}: o deploy de {env} {what}{stage} — {url}\n{excerpt}\nO cartão "
              "está integrado e espera um deploy verde que o contenha; a fábrica o entrega "
              "então."),
}
#: What the watch saw, said: a deploy never seen to finish is never said to have failed.
_WHAT_IT_DID = {
    "en": {"failure": "failed", "timeout": "was not seen to finish", "": "did not go green"},
    "pt-BR": {"failure": "falhou", "timeout": "não foi visto terminar", "": "não ficou verde"},
}


def _pick(table: dict, language: str | None) -> str:
    from beeverforge.product.voice import _pick as pick

    return pick(table, language)


def delivered_note(proof: Proof, *, env: str, language: str | None = None) -> str:
    """The evidence on the card: the run, its commit, that it contains the merge, and what it was
    seen to have published for the criteria that name it."""
    from beeverforge.runtime import run_contents

    said = _pick(_DELIVERED, language).format(env=env, run=proof.run or "?",
                                             sha=proof.sha[:12], merge=proof.merge[:12],
                                             url=proof.url).strip()
    return said if proof.seen is None else (
        f"{said} {run_contents.findings(proof.seen, language=language)}")


def being_looked_at(*, env: str, language: str | None = None) -> str:
    """What the card and its requester are told while the deploy keeps failing: merged, being
    looked at, delivered by the factory itself — never a request to verify anything."""
    return _pick(_BEING_LOOKED_AT, language).format(env=env)


def for_operators(project: str, issue: str, *, env: str, failing: dict | None,
                  language: str | None = None, seen: str = "failure") -> str:
    """The one telling of the operators: what the watch saw (`seen`: "failure", "timeout", or ""
    when not known), the failing stage, its link and the end of its log."""
    failing = failing or {}
    stage = f" at {failing['stage']}" if failing.get("stage") else ""
    excerpt = str(failing.get("excerpt") or "").strip()
    said = _pick(_WHAT_IT_DID, language)
    return _pick(_FOR_OPERATORS, language).format(
        what=said.get(seen, said[""]),
        project=project, issue=issue, env=env, stage=stage, url=failing.get("url") or "",
        excerpt=f"```\n{excerpt[-1500:]}\n```" if excerpt else "").strip()


# ── the roles read it again when a person asks ─────────────────────────────────────────────────

#: How often the roles read a project's held cards again while people talk to them: once per this
#: many seconds per project — the hourly round reads them too.
READ_AGAIN_EVERY = 600

_READ_AT: BoundedDict[str, float] = BoundedDict(256)


def _any_held(name: str) -> bool:
    """Whether the project's record holds a card its watched deploy left undelivered — one read of
    the deployment's own store, so a project with none costs nothing more."""
    from beeverforge.lifecycle import reading, record

    try:
        histories = record.cards(record.keyed_sink(), name)
    except record.Unrecordable:
        return False
    except Exception as exc:  # noqa: BLE001 — said; the cards are read again next time
        log.info("the cards' record of %s could not be read (%s)", name, str(exc)[:120])
        return False
    return any(reading.held_by_its_deploy(h) or reading.merged_unconfirmed(h)
               for h in histories.values())


def read_again(project, every: float = READ_AGAIN_EVERY) -> None:
    """The cards its watched deploy left undelivered, read again (`recheck_held`) when the product
    owner role or the Tech Lead is asked about the project — so "was #N delivered?" is answered
    after the platform looked, never with "please check". At most once per `READ_AGAIN_EVERY` per
    project (`every` seconds: the poller's tick asks for its own, shorter one). CALLED FROM A
    THREAD; NEVER RAISES: a look that failed is said in the log."""
    import time

    name = str(getattr(project, "name", "") or "")
    now = time.monotonic()
    if not name or now - _READ_AT.get(name, -every - 1.0) < every:
        return
    _READ_AT[name] = now
    if not _any_held(name):
        return
    try:
        from beeverforge import actions
        from beeverforge.policy.vocabulary import OPERATOR
        from beeverforge.runtime.temporal.standing import from_a_thread

        out = from_a_thread(lambda: actions.perform("recheck_held", project=name, by=actions.Actor(
            id="techlead", display="the Tech Lead", via="techlead", admin=True,
            roles=frozenset({OPERATOR}), scopes=None)))
    except Exception as exc:  # noqa: BLE001 — the answer goes on; said by name
        log.warning("BEEVERFORGE_RECHECK_HELD_FAILED %s (%s)", name, str(exc)[:160])
        return
    if (out.data or {}).get("delivered"):
        log.info("BEEVERFORGE_DELIVERED_BY_A_LATER_RUN %s: %s", name,
                 ", ".join(f"#{c}" for c in out.data["delivered"]))
