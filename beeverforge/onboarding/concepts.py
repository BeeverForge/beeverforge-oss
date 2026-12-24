"""Concepts: the semantic half of the bundle, authored under a budget the client declares.

WHAT THIS ADDS, AND WHY THE MODULE MAP COULD NOT. `knowledge/` says where things live — path,
purpose, dependencies, public surface. That is the right artifact for an agent that needs to jump
to a file, and it structurally cannot hold the sentence a product owner or a tech lead actually
needs: *what rule does this enforce, and where is that written*. A concept is that sentence, with
the `file:line` that makes it checkable and the fingerprint that makes it expire.

THE BUDGET IS THE WHOLE DESIGN, AND IT AMENDS A RULE THIS PACKAGE ALREADY STATED — deliberately,
in the open, because the rule is a good one. `propose_context` says:

    EXACTLY ONE AGENT PASS. Not a loop, not a per-module fan-out. An onboarding step whose cost
    depends on the size of the client's monolith is one nobody can quote a price for.

What that protects is a QUOTABLE COST, and that protection stands here unchanged: this fan-out is
bounded by a number the project declares (`okf_concept_budget`), never by how many modules the
repository has. Ten modules and ten thousand cost the same declared N. What the original sentence
forbids — a cost that scales with the client's monolith — remains forbidden, and the code enforces
it rather than promising it: the ranking picks N, and N comes from the manifest.

The half that could not be amended away is coverage: N concepts on a 900-module monolith describe
N modules. So the manifest says so, per kind, in `CoverageRow.reason` — a bundle that admits it
described twelve of nine hundred is honest; one that omits the denominator is not.

WHERE THE BUDGET IS SPENT, and none of these signals is new — every one is already measured by
the survey and, until now, read by nothing:

  churn         `file_changes`      where the next change is most likely to land
  blast radius  `depended_on_by`    computed since the survey existed; `score` below is
                                    its FIRST consumer — say it in the row, because a row gets
                                    quoted without the line above it (measured 2026-09-04: it was)
  uncertainty   `purpose_is_folder_name`  the deterministic pass found no purpose at all — the
                                    exact set of modules the platform currently knows nothing about

A module nobody has touched in three years, that nothing depends on, and whose purpose the
deterministic pass already read out of its README, is the last place to spend a model call.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from beeverforge.knowledge import corrections, rounds
from beeverforge.knowledge.contracts import BusinessRule, Concept, ConceptSource, Gap
from beeverforge.knowledge.gaps import about as _gaps_about
from beeverforge.onboarding.context import RepoSurvey, SurveyedModule, _Anchorer

log = logging.getLogger("beeverforge.onboarding.concepts")

AskFn = Callable[[str], str]

#: How many modules a pass will author a concept for when the project declares no number. SMALL ON
#: PURPOSE: the first run on a legacy repository is the one nobody has budgeted for, and a default
#: that spends twenty model calls on a stranger's monolith is a default that gets the feature
#: switched off. A project that wants more says so — that is what the manifest field is for.
DEFAULT_CONCEPT_BUDGET = 5

#: Never author more than this in one pass, whatever the manifest says. A budget is a dial, not a
#: blank cheque, and a typo of two extra zeros must not become a bill.
MAX_CONCEPT_BUDGET = 50


def modules_for_sources(survey: RepoSurvey, paths: list[str]) -> list[SurveyedModule]:
    """The surveyed modules that own `paths` — longest directory prefix wins, each module once,
    in the order the survey lists them.

    A CONCEPT NAMES FILES AND A MODULE IS A DIRECTORY. `ConceptSource.path` is `billing/rules.py`;
    `SurveyedModule.path` is `billing`. Re-authoring is per module, because that is the unit the
    prompt describes and the unit the ranking spends on — so a broken concept is turned back into
    the module(s) it was read from, and those are what get a fresh pass. The longest prefix is the
    owner: `billing/refunds/late.py` belongs to `billing/refunds` when that is a module of its own,
    and to `billing` only when it is not. A root module (`"."` or `""`) owns what nothing else does.

    THE RULE IS `identity.owners`, the one a description's module is derived by when none was
    recorded: what a broken file has authored and what a description is taken to describe cannot
    disagree.
    """
    from beeverforge.knowledge.identity import owners

    by_path = {m.path: m for m in reversed(survey.modules)}
    return [by_path[p] for p in owners([m.path for m in survey.modules], paths)]


def rank_modules(survey: RepoSurvey, *, budget: int) -> list[SurveyedModule]:
    """The modules worth a model call, most valuable first, capped at `budget`.

    THE SCORE IS `churn × blast radius × uncertainty`, and it is deliberately crude: this decides
    where to look first, not what is true, and a subtle formula nobody can predict is worse here
    than a blunt one anybody can argue with. Each term is a measurement the survey already holds:

    * **churn** (`file_changes`) — one is added so a module with no recorded history still scores
      on its other terms rather than being multiplied to zero. A repository with no history at all
      (a flattened import, which much enterprise legacy is) then ranks purely on structure, which
      is the honest fallback rather than a refusal.
    * **blast radius** (`depended_on_by`) — the most-depended-on module is rarely the biggest, and
      it is where a wrong belief propagates. The survey has computed this since it existed and
      NOTHING has ever read it.
    * **uncertainty** — a module whose purpose is just its folder name is one the deterministic
      pass could say nothing about, which is precisely where a model call buys the most; one that
      also has no test naming it is worth more still, because nobody could learn it by reading the
      tests either.

    Ties break on name so the same repository always ranks the same way — a pass whose output
    reshuffles between runs makes every diff unreadable.
    """
    if budget <= 0:
        return []

    def score(module: SurveyedModule) -> tuple[int, str]:
        churn = 1 + max(0, module.file_changes)
        radius = 1 + len(module.depended_on_by)
        uncertainty = 1 + (2 if module.purpose_is_folder_name else 0) + (
            1 if module.named_by_no_test else 0)
        return (churn * radius * uncertainty, module.name)

    ranked = sorted(survey.modules, key=score, reverse=True)
    if min(budget, len(ranked)) > MAX_CONCEPT_BUDGET:
        log.warning("%d concepts were asked for and a pass writes %d (MAX_CONCEPT_BUDGET)",
                    budget, MAX_CONCEPT_BUDGET)
    return ranked[:min(budget, MAX_CONCEPT_BUDGET)]


def concept_prompt(module: SurveyedModule, *, language: str | None = None,
                   answered: list[Gap] | None = None,
                   refuted: list[dict] | None = None) -> str:
    """The per-module read-only prompt. Exposed rather than inlined for the same reason
    `build_prompt` is: a prompt nobody can read is a prompt nobody can review, and this one asks a
    model to describe a client's business.

    THE MODULE IS WHERE THE READING STARTS, NOT WHERE IT STOPS. The first live backfill
    (2026-09-06) recorded 40 open questions on a 133-file repository, and nearly all of them read
    "decided in `../auth/middleware.js`, not observable in this module" — the prompt said
    "THIS MODULE only", so the agent stopped at the folder's edge exactly where a person opens the
    next file. A citation anywhere in the repository resolves; the prompt now says so, and keeps
    the caveat for what the CODE does not decide.

    MEASURED THE SAME DAY, same five modules, same model, same budget: 40 questions became 36 —
    the COUNT does not fall, a budgeted pass raises about seven per module either way — but the
    13 "decided elsewhere" ones became 0, and the files the five concepts cite went from 65 to
    122. What is left are findings with a line each: a flag never reset, a bar hard-coded to 0%,
    a branch nothing reaches, a hook that answers 401 without returning. The change is in what a
    question IS, not in how many there are.

    `answered` ARE THE QUESTIONS A PERSON ALREADY CLOSED on this area — told to the author as
    facts, so it does not raise the same caveat in new words; a question that came back after it
    was answered is the one thing that would teach the person to stop answering."""
    lang = f"\nAnswer in {language}.\n" if language else ""
    known = module.purpose if not module.purpose_is_folder_name else (
        "(the deterministic pass could not read a purpose — its 'purpose' is just the folder name)")
    depended = ", ".join(module.depended_on_by[:10]) or "(nothing in this repo)"
    tested = ", ".join(module.tested_by[:5]) or "(none — nobody could find its tests by looking)"
    surface = ", ".join(module.public_surface[:15]) or "(none detected)"
    return "\n".join([
        f"# Describe one module of an existing system: `{module.path}`",
        "",
        "You are reading a repository that already exists. Describe THIS MODULE, reading",
        "whatever it leads you to, for a reader who has never opened it — a product owner or a",
        "tech lead, not a compiler.",
        lang,
        "## What the deterministic pass already knows (do not repeat it, build on it)",
        "",
        f"- path: `{module.path}` · files: {module.files}",
        f"- purpose: {known}",
        f"- depended on by: {depended}",
        f"- tests naming it: {tested}",
        f"- public surface: {surface}",
        "",
        *_already_answered(answered or []),
        *corrections.refuted_lines(refuted or []),
        "## The rules, and they are the product",
        "",
        "1. EVERY business rule cites `path:line`. Citations are CHECKED against the repository",
        "   before anything you write is published: a rule whose citations do not resolve is",
        "   dropped and becomes a question. Inventing a source loses the sentence.",
        "2. Describe what the code DOES, never what it should do. This is a reading of an existing",
        "   system, not a specification of it.",
        "3. FOLLOW THE REFERENCES. This module is where you start, not where you stop. When a",
        "   rule this module relies on is decided somewhere else — a middleware it mounts, a",
        "   shared package it imports, a config it reads — open that file and cite the rule THERE:",
        "   a citation anywhere in the repository resolves. 'Decided in another module' is not a",
        "   caveat; it is a rule you have not read yet.",
        "4. A caveat is for what the CODE does not decide: a value only the environment sets, a",
        "   behaviour the tests contradict, two files that disagree. Never for what this folder",
        "   does not contain. A gap said out loud is worth more than a confident sentence nobody",
        "   can check — and a gap that is only a closed door is worth nothing.",
        "5. `type` names what this module IS in the domain's own words — `service`, `contract`,",
        "   `integration`, `ui-surface`, `workflow`, `policy`, `configuration` are common, and a",
        "   kind this system needs that is not in that list is a better answer than a bad fit.",
        "",
        "## Answer with ONE fenced json object, and nothing else",
        "",
        "```json",
        _CONCEPT_SHAPE,
        "```",
        "",
        "Empty lists are a real answer. A module whose business rules you cannot see in the code",
        "comes back with `\"business_rules\": []` and a caveat, never with a sentence composed to",
        "fill the field.",
    ])


def _already_answered(answered: list[Gap]) -> list[str]:
    """The prompt's account of what a person already decided — facts, not open doors."""
    if not answered:
        return []
    lines = ["## What a person already answered about this area",
             "",
             "These were the pass's own caveats once; somebody answered them. Treat each answer",
             "as a fact of the product, cite the answer where it applies, and do not raise the",
             "same question again in other words.",
             ""]
    for gap in answered[:10]:
        who = f" ({gap.answered_by})" if gap.answered_by else ""
        lines.append(f"- ALREADY ANSWERED — do not ask again: {gap.detail} → "
                     f"{gap.answer or 'answered without a recorded text'}{who}")
    return [*lines, ""]


_CONCEPT_SHAPE = """{
  "type":        "service",
  "title":       "a short name a person would use for this",
  "description": "one sentence",
  "what_it_does": "2-4 sentences, plain language",
  "behaviour":    ["one observable behaviour"],
  "business_rules": [{"text": "the rule the code enforces", "cites": ["path/f.ext:12"]}],
  "depends_on":  ["what it needs to work"],
  "consumed_by": ["who uses it"],
  "caveats":     ["what the code, read wherever it leads, does not decide"]
}"""


def _parse(raw: str) -> dict | None:
    """The model's fenced JSON, or None. Never raises: a pass that cannot be parsed is a gap to
    record, not an exception to propagate into an onboarding session."""
    from beeverforge.adapters.reviewer.harness import extract_json

    try:
        data = json.loads(extract_json(raw))
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


#: The first words of a module's `not-described` gap, by why: the renewal tells them apart to say
#: why a module is behind (`knowledge/behind.py`).
PASS_FAILED = "the agent pass failed for this module"
UNREADABLE_ANSWER = "the agent's answer could not be read as the requested json"
NO_AGENT_CONFIGURED = "ranked for a concept and no agent was configured to write one"
NO_MODULE_OWNS = "no module of the map owns these paths"

class Authored(NamedTuple):
    """What one authoring produced: the concepts, the gaps their unresolved citations became,
    and the harness mode that ran (or why none did)."""

    concepts: list[Concept]
    gaps: list[Gap]
    mode: str
    #: whether a harness was consulted at all — False when none exists on this machine, or when
    #: no module of the map owns the paths; the caller's "why not" reads `mode` in that case
    ran: bool = True
    #: the modules whose pass was refused or answered nothing readable, each with why
    #: (`module → why`); one the round's time did not reach is not among them
    failed: dict[str, str] = {}


def author_for_paths(project, source: Path, paths: list[str], *, commit: str,
                     generated_at: str, answered: list[Gap] | None = None,
                     repo: str = "") -> Authored:
    """Author concepts for the modules that own `paths`, under the project's budget. `repo` is the
    repository `source` is a checkout of — the project's own when none is named.

    ONE AUTHORING FOR EVERY TRIGGER — the renewal's rule, kept: the harness the backfill would
    use (`semantic_pass_for`), the survey, the modules owning the paths by longest prefix
    (`modules_for_sources`), the budget the project declares, a fingerprint for every file a
    citation resolves to (`_Anchorer.fingerprint`), and `propose_concepts(modules=…)` so the
    budget goes to THESE modules and not to the ranking.
    Two callers so far — the merge-time renewal (broken concepts) and the knowledge gate (files
    nothing describes, ADR-0046) — and the reason they share this is the reason the renewal and
    the backfill share `propose_concepts`: two authoring paths would answer the same question
    differently. No harness on this machine is an answer, not an error: `mode` says so."""
    from beeverforge.onboarding import context as ctx
    from beeverforge.onboarding.history import read_history
    from beeverforge.onboarding.onboard import _concept_budget, semantic_pass_for

    ask_fn, mode = semantic_pass_for(project, source)
    if ask_fn is None:
        return Authored([], [], mode, ran=False)
    from beeverforge.adapters.forge.registry import repo_of

    # A MODULE ASKED FOR BY ITS PATH IS IN THE SURVEY even past its first two hundred: the renewal
    # asks for modules, and one left out would be authored as its parent, for ever
    survey = ctx.survey(str(source), history=read_history(source), label=repo or repo_of(project),
                        including=[p for p in paths if p])
    wanted = modules_for_sources(survey, [p for p in paths if p])
    if not wanted:
        return Authored([], [], NO_MODULE_OWNS, ran=False)
    budget = _concept_budget(project, source)
    holding, _ = corrections.standing(project, Path(source), at=generated_at, repo=repo)
    concepts, gaps = propose_concepts(
        survey, ask=ask_fn, budget=budget, modules=wanted, commit=commit,
        generated_at=generated_at, language=getattr(project, "language", None),
        answered=answered, refuted=holding)
    # WHY A MODULE ASKED FOR WAS NOT DESCRIBED, in the pass's own words: refused, or an answer
    # that could not be read. One the round's time did not reach has no gap, and is not here
    failed = {g.path: g.detail for g in gaps if g.kind == "not-described"}
    return Authored(concepts, gaps, mode, failed=failed)


def propose_concepts(
    survey: RepoSurvey,
    *,
    ask: AskFn | None,
    budget: int = DEFAULT_CONCEPT_BUDGET,
    language: str | None = None,
    commit: str = "",
    generated_at: str = "",
    modules: list[SurveyedModule] | None = None,
    answered: list[Gap] | None = None,
    refuted: list[dict] | None = None,
) -> tuple[list[Concept], list[Gap]]:
    """Author up to `budget` concepts, each verified. Returns `(concepts, gaps)`.

    `modules` NAMES THE MODULES OUTRIGHT, for the caller that already knows which ones — the
    refresh re-authoring the concepts a change invalidated (`onboarding/renew.py`). Ranking is
    for spending a budget where the platform knows least; a concept the checker has shown to be
    WRONG is not a candidate to weigh, it is a debt to pay first. Capped at `budget` all the same.

    `ask=None` IS A FIRST-CLASS MODE, exactly as it is for `propose_context`: no harness
    configured yet is the state of every client on the morning of day one, and it must produce a
    real answer rather than an error. With no `ask` there are no concepts and the ranking itself
    is the answer — the gaps say which modules a pass would have described, which is a useful
    thing to hand somebody even before a model is wired.

    A MODULE THAT FAILS IS A GAP, NEVER A CRASH AND NEVER A SILENCE. One unparseable answer among
    five must not lose the other four, and it must not vanish: the bundle records that this module
    was chosen and could not be described, which is the difference between "nothing to say here"
    and "we tried and could not".

    `answered` ARE THE QUESTIONS ALREADY CLOSED, bundle-wide; each module's prompt carries only
    the ones about its own area (`gaps.about`), and a caveat the author raises anyway on an
    answered question's key is dropped here rather than minted as a new gap.
    """
    repo = Path(survey.repo)
    chosen = (list(modules)[:min(budget, MAX_CONCEPT_BUDGET)] if modules is not None
              else rank_modules(survey, budget=budget))
    if not chosen:
        return [], []
    if ask is None:
        return [], [
            Gap(kind="not-described", path=m.path, detail=NO_AGENT_CONFIGURED)
            for m in chosen
        ]

    anchorer = _Anchorer(repo)
    concepts: list[Concept] = []
    gaps: list[Gap] = []

    closed = {g.key for g in (answered or [])}
    round_ = rounds.current()
    for done, module in enumerate(chosen, start=1):
        # THE BUDGET BOUNDS HOW MANY PASSES, THE ROUND HOW LONG (`knowledge/rounds.py`): a refresh
        # under a limit begins no pass it has no time for, and keeps what the others wrote. Not
        # `not-described`: the caller knows which concepts it left, and records each
        if round_ is not None:
            if not round_.room_for_a_pass():
                log.warning("BEEVERFORGE_KNOWLEDGE_ROUND the round's time ran out with %d of %d "
                            "module(s) not authored — the next round goes on",
                            len(chosen) - done + 1, len(chosen))
                break
            round_.at(f"describing module {done} of {len(chosen)} ({module.path})")
        known = _gaps_about(answered or [], module.path)
        wrong = corrections.of_module(refuted or [], module.path or ".",
                                      [m.path for m in survey.modules])
        try:
            answer = _parse(ask(concept_prompt(module, language=language, answered=known,
                                               refuted=wrong)))
        except Exception as exc:  # noqa: BLE001 — one module's failure is a gap, not the run's end
            log.warning("concept pass failed for %s (%s)", module.path, str(exc)[:200])
            gaps.append(Gap(kind="not-described", path=module.path,
                            detail=f"{PASS_FAILED} ({str(exc)[:120]})"))
            continue
        if answer is None:
            gaps.append(Gap(kind="not-described", path=module.path, detail=UNREADABLE_ANSWER))
            continue

        rules, sources = _verified_rules(answer.get("business_rules"), anchorer, commit)
        for rejected in _rejected_only(answer.get("business_rules"), anchorer):
            gaps.append(Gap(kind="unresolved", path=module.path, detail=rejected))
        for caveat in _strings(answer.get("caveats"))[:10]:
            question = Gap(kind="open-question", path=module.path, detail=caveat)
            if question.key in closed:
                continue  # asked again in the same words — the answer on record stands
            gaps.append(question)

        concepts.append(corrections.stamp(Concept(
            type=str(answer.get("type") or "module").strip() or "module",
            title=str(answer.get("title") or module.name).strip() or module.name,
            description=str(answer.get("description") or "").strip(),
            generated_by="machine:backfill",
            generated_at=generated_at,
            # THE IDENTITY, THE PLATFORM'S WORD: the module this pass was asked to describe. The
            # model chooses the type and the title, and a new title must not make a new concept
            module=module.path or ".",
            sources=sources or [ConceptSource(
                path=module.path, commit=commit, fingerprint=anchorer.fingerprint(module.path))],
            what_it_does=str(answer.get("what_it_does") or "").strip(),
            behaviour=_strings(answer.get("behaviour"))[:12],
            business_rules=rules,
            depends_on=_strings(answer.get("depends_on"))[:12],
            consumed_by=_strings(answer.get("consumed_by"))[:12],
            caveats=_strings(answer.get("caveats"))[:10],
        ), wrong))
    return concepts, gaps


def _strings(value: object, *, limit: int = 40) -> list[str]:
    """A list of non-empty strings out of whatever the model sent."""
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if not isinstance(value, list):
        return []
    return [v.strip() for v in value[:limit] if isinstance(v, str) and v.strip()]


def _verified_rules(
    raw: object, anchorer: _Anchorer, commit: str,
) -> tuple[list[BusinessRule], list[ConceptSource]]:
    """Keep only the rules whose citations survived, and derive the concept's sources from them.

    THE SOURCES ARE NOT DECLARED, THEY ARE EARNED. A concept's `sources` list is built from the
    citations that actually resolved, so the fingerprints that will later invalidate this concept
    describe exactly the files its claims were read from — not a list the model was asked to
    provide, which would be one more unverified field. EACH ONE FINGERPRINTED, whatever kind of
    file it is (`_Anchorer.fingerprint`): a source with none can never be checked.
    """
    rules: list[BusinessRule] = []
    seen: dict[str, ConceptSource] = {}
    for item in (raw if isinstance(raw, list) else [])[:30]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        kept, _rejected = anchorer.anchor(item.get("cites"))
        if not kept:
            continue  # a rule with no surviving citation is a gap, recorded by the caller
        cites: list[str] = []
        for evidence in kept:
            where = f"{evidence.path}:{evidence.line}" if evidence.line else evidence.path
            cites.append(where)
            if evidence.path not in seen:
                seen[evidence.path] = ConceptSource(
                    path=evidence.path, commit=commit,
                    fingerprint=anchorer.fingerprint(evidence.path),
                    lines=str(evidence.line) if evidence.line else "")
        rules.append(BusinessRule(text=text, cites=cites))
    return rules, [seen[k] for k in sorted(seen)]


def _rejected_only(raw: object, anchorer: _Anchorer) -> list[str]:
    """The rules that lost every citation, phrased as the gap they are.

    DEMOTED, NOT DELETED — the same move `_Anchorer`'s own caller makes for a claim that loses its
    citations. A sentence the model believed and could not support is a question worth putting in
    front of a developer, and dropping it silently would hide both the belief and the failure.
    """
    out: list[str] = []
    for item in (raw if isinstance(raw, list) else [])[:30]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        kept, rejected = anchorer.anchor(item.get("cites"))
        if not kept:
            cited = ", ".join(rejected[:5]) or "nothing"
            out.append(f"{text} — cited {cited}, which this repository does not contain")
    return out
