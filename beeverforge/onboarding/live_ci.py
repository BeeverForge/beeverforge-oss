"""A command read from a RETIRED pipeline is not this client's gate (#117).

Found live on the pilot (2026-08-14). The proposed manifest carried

    uv run bandit -c pyproject.toml -r src

read verbatim from `.github/workflows/ci.yml` — a workflow whose forge state is
`disabled_manually`. The box proof then failed on a gate the client had deliberately switched off
months earlier, under a report that said, with full confidence, *"observed from ci.yml"*.

ON DISK A RETIRED WORKFLOW IS BYTE-IDENTICAL TO A LIVING ONE. That is not a bug in `infer`: it is
offline and vendor-neutral on purpose — it reads files, and no file says whether the forge is
ignoring it. The state lives at the provider, and `onboard` has a provider.

THE NEXT DEPLOYMENT MAKES IT WORSE. An enterprise arrives with years of retired Azure Pipelines
sitting in the same directory as the living ones, under the same extension, written by people who
have left. Reading all of them equally is how a first-day onboarding proposes a gate nobody has
run since 2023 and then fails its own proof on it.

WHAT THIS MODULE DOES, AND THE ORDER MATTERS:

    1. a proposal whose evidence is ALL from disabled files, when a live alternative exists, is
       re-pointed at the living one and says so;
    2. one with no live alternative is DEMOTED to a question naming the state — never dropped
       silently, because a client who deliberately disabled a workflow may deliberately want it
       back, and that is their call and not ours;
    3. a forge that cannot answer changes nothing at all.

THAT THIRD RULE IS THE LOAD-BEARING ONE. `disabled_ci_paths` returning None means "I could not
find out", and treating it as "nothing is disabled" would be this codebase's most expensive
recurring shape — an absence read as an answer — applied to the one decision that removes a
client's real gate from their manifest.
"""

from __future__ import annotations

import logging

from beeverforge.adapters.abilities import FORGE
from beeverforge.onboarding.infer import UNKNOWN, Candidate, ManifestProposal, Proposal

log = logging.getLogger("beeverforge.onboarding.live_ci")


def _norm(path: str) -> str:
    """One spelling for a repo-relative path, so the forge's answer and the evidence's citation
    can be compared as strings.

    `lstrip("./")` IS NOT THIS, and it was the first thing written here. `lstrip` takes a SET of
    characters, so `.github/workflows/ci.yml` came back as `github/workflows/ci.yml` — a file the
    client does not have, printed to them in a question about their own repository. The matching
    still worked, because both sides were corrupted identically, which is exactly why it would
    have survived every test that did not read the sentence."""
    out = str(path or "").strip().replace("\\", "/")
    while out.startswith("./"):
        out = out[2:]
    return out.lstrip("/")


def _evidence_paths(items) -> set[str]:
    return {_norm(getattr(e, "path", "")) for e in (items or [])
            if str(getattr(e, "path", "") or "")}


def _is_dead(candidate_or_proposal, dead: set[str]) -> bool:
    """Does every piece of evidence for this claim live in a file the forge is ignoring?

    ALL, NOT ANY. A command corroborated by a live `Makefile` and a dead `ci.yml` is still a
    command this repository runs; demoting it because one of its two witnesses retired would take
    a working gate away from the client, which is the more expensive error of the two."""
    paths = _evidence_paths(getattr(candidate_or_proposal, "evidence", None))
    return bool(paths) and paths <= dead


def _retired_templates(proposal: ManifestProposal, dead: set[str]) -> dict[str, list[str]]:
    """`{template: its pipelines}` for each one that only switched-off pipelines include. The forge
    reports pipelines, never the files they take their steps from."""
    return {_norm(template): by for template, by in proposal.included_by.items()
            if {_norm(p) for p in by} <= dead}


def _listed(value) -> list:
    return value if isinstance(value, list) else [value]


def _runners(proposal: ManifestProposal, command) -> set[str]:
    return {_norm(p) for p in proposal.run_by.get(str(command), [])}


def _still_run(proposal: ManifestProposal, value, dead: set[str]) -> list:
    """The commands of `value` that a pipeline still runs, or another file holds: each of a list
    speaks for itself, so one shared install step does not keep a retired template's others."""
    return [command for command in _listed(value) if _runners(proposal, command) - dead]


def _dead_for(proposal: ManifestProposal, value, dead: set[str],
              retired: dict[str, list[str]]) -> set[str]:
    """The files that no longer speak for `value`: the disabled ones, and the retired templates
    unless every command of it still runs. A template a living pipeline includes too does not
    speak for a command that only the disabled one's values make. An empty list holds no command: it
    was read from its files alone, and goes with them."""
    commands = _listed(value)
    if commands and len(_still_run(proposal, value, dead)) == len(commands):
        return dead
    gone = dead | set(retired)
    if commands and all(_runners(proposal, command) for command in commands):
        gone |= {_norm(template) for template in proposal.included_by}
    return gone


def _live_alternative(proposal: Proposal, dead_for) -> Candidate | None:
    """The best candidate whose evidence is NOT entirely from disabled files.

    Candidates are already best-first, so the first survivor is the one the same ranking would
    have chosen had the retired file never been read."""
    for candidate in proposal.candidates or []:
        if candidate.value is None:
            continue
        if not _is_dead(candidate, dead_for(candidate.value)):
            return candidate
    return None


def _question(field: str, where: set[str], *, taken: str = "") -> str:
    """What the client is asked. It names the FILE and the STATE, because "we ignored this" is not
    an answer somebody can act on — and it never tells them what to decide."""
    files = ", ".join(sorted(where))
    if taken:
        return (f"`{field}`: the strongest reading came from {files}, which the forge reports as "
                f"DISABLED — so `{taken}` was taken from a pipeline that still runs. If the "
                f"disabled one is the gate you want, re-enable it and re-run the onboarding.")
    return (f"`{field}`: the only command found for this came from {files}, which the forge "
            f"reports as DISABLED — a retired pipeline is not a gate, so nothing is proposed "
            f"here. Re-enable it if it should run, or tell us what does.")


def demote_disabled(proposal: ManifestProposal, disabled: list[str] | None) -> ManifestProposal:
    """Re-point or demote every field whose evidence lives only in switched-off CI. Mutates and
    returns `proposal`.

    `disabled is None` — the forge could not say — returns it UNTOUCHED. Not "assume nothing is
    disabled": the two answers are different and only one of them is knowledge.
    """
    if disabled is None:
        log.info("the forge could not say which pipelines are disabled — every command is being "
                 "taken at face value, which is what happened before this check existed")
        return proposal
    dead = {_norm(p) for p in disabled if str(p or "").strip()}
    if not dead:
        return proposal

    retired = _retired_templates(proposal, dead)
    for name, field in proposal.fields.items():
        if not field.known:
            continue
        gone = _dead_for(proposal, field.value, dead, retired)
        if not _is_dead(field, gone):
            continue
        by = ", ".join(sorted({p for c in _listed(field.value)
                               for p in _runners(proposal, c) & dead}))
        where = {f"{p} (included only by {', '.join(retired[p])})" if p in retired else
                 f"{p} (as {by} runs it)" if p not in dead else p
                 for p in _evidence_paths(field.evidence) & gone}
        kept = _still_run(proposal, field.value, dead)
        alternative = _live_alternative(
            field, lambda value: _dead_for(proposal, value, dead, retired))
        if kept:
            field.value = kept if isinstance(field.value, list) else kept[0]
            # of every command read: a field's own candidates keep one place for each value
            field.evidence = [e for c in proposal.ci_commands if c.value in kept
                              for e in c.evidence
                              if _norm(e.path) not in dead | set(retired)] or field.evidence
            question = _question(name, where, taken=", ".join(map(str, kept)))
            log.info("BEEVERFORGE_DISABLED_CI field=%s dropped=%s taken=%r",
                     name, sorted(where), kept)
        elif alternative is not None:
            # `setup:` is a list, and stays one when a single candidate takes its place
            field.value = ([alternative.value] if isinstance(field.value, list)
                           else alternative.value)
            field.confidence = alternative.confidence
            field.evidence = list(alternative.evidence)
            field.candidates = [alternative] + [c for c in field.candidates if c is not alternative]
            question = _question(name, where, taken=str(alternative.value))
            log.info("BEEVERFORGE_DISABLED_CI field=%s dropped=%s taken=%r",
                     name, sorted(where), alternative.value)
        else:
            field.value = None
            field.confidence = UNKNOWN
            field.candidates = []
            question = _question(name, where)
            log.info("BEEVERFORGE_DISABLED_CI field=%s dropped=%s taken=none", name, sorted(where))
        # THE NOTE IS THE QUESTION for an unknown field — `onboard` reads `unknown.note` into the
        # pull request's question list, so writing it anywhere else would lose it. It is added to
        # `questions` too for the re-pointed case, which stays `known` and is therefore never
        # walked by `unknowns()`.
        field.note = question
        if question not in proposal.questions:
            proposal.questions.append(question)
    return proposal


def ask_the_forge(forge, repo: str) -> list[str] | None:
    """`disabled_ci_paths` if this forge implements it, else None. Never raises.

    A PROVIDER THAT DOES NOT IMPLEMENT IT IS NOT A FAILURE. The port declares the method and two
    adapters answer it; a third — or a test double, or a future one — simply cannot say, which is
    the honest `None` the caller already handles. Raising here would make a capability that exists
    to improve a proposal able to stop the onboarding that carries it."""
    ask = FORGE.ask(forge, "disabled_ci_paths")
    if not callable(ask):
        return None
    try:
        got = ask(repo)
    except Exception as exc:  # noqa: BLE001 — an unanswerable question is not a failed onboarding
        log.warning("could not ask %s which pipelines are disabled (%s) — proceeding without it",
                    type(forge).__name__, str(exc)[:160])
        return None
    if got is None:
        return None
    return [str(p) for p in got if str(p or "").strip()]
