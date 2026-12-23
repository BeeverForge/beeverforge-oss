"""`beeverforge explain` — why an agent got this instruction, answered by the job's own code (#81).

THE QUESTION A DEVELOPER ASKS FIRST, and until this command the answer was a reading exercise:
`context.py` to see which tiers exist, the profile to see what it waives, the manifest to see what
the project names, and a guess about which of them reached the prompt. A guess is the wrong tool
for the one surface that is meant to change often.

THE CASCADE IT PRINTS IS THE REAL ONE, not the chain the issue imagined
(`org_defaults/roles/*.md` → deployment overlay → the project's profile). What exists today:

    the role prompt      ONE layer — the package's `org_defaults/roles/<role>.md`, or an add-on's
                         own text for a role the package does not ship (`roles.role_prompt`). The
                         deployment overlay ADR-0044 names does not exist yet.
    the guidelines       the framework's `org_defaults/*.md`, waived, replaced or extended by the
                         project's profile; then the operator's `$BEEVERFORGE_GUIDELINES_DIR`;
                         then the project's own `docs.guidelines` and `components.*.guidelines`.
                         A profile acts on these and on nothing else.
    the constraints      `docs.constraints`, each cut at 8,000 characters, newest first under
                         the deployment's prompt budget (ADR-0056).
    the index            `docs.architecture`, titles only, read on demand.

NOTHING HERE DECIDES ANYTHING. The rows are `context.Traced` entries written by `build_context`
itself, from the branch that kept, waived, replaced or refused each file, so this cannot say one
thing while the job does another. It is the job's code run on a blank card with a trace attached.
What the prompt budget makes of a kept document — left out and named, or cut — is the brief's own
`fit_documents` on that blank card (#364).

THE PRODUCT'S DESIGN RECORDS ARE READ FROM WHERE THEY LIVE. For a checkout that is a registered
project's and whose product names a context repository, the records are read from it as a run is
lent them (`product_material.records_at_rest`, through the worker's own cache) and named here: a
blank card cites none, so none is inlined. For any other checkout nothing can say which context
repository is its product's, and a manifest that keeps its records in one is said as that.

AND IT WRITES NOTHING. No knowledge bundle is read (that can fetch), no harness is asked anything,
the registry is only read, and no card is touched. The ticket brief itself is never printed: its
fence is drawn with a random marker (`base._marker_nonce`), so no two runs would print the same
text, and the card is each ticket's own — the blocks every ticket of this project carries are the
explanation.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import beeverforge
from beeverforge import namespace
from beeverforge.techlead.voice import say as _say

_log = logging.getLogger("beeverforge.orchestrator.explain")

#: The languages the labels and refusals are written in.
LANGUAGES = ("en", "pt-BR")

#: Where the package's own files are shown from: `beeverforge/org_defaults/...`, the same path in
#: this repository and in an installed wheel.
_PACKAGE_PARENT = Path(beeverforge.__file__).resolve().parent.parent

#: EVERY LABEL AND EVERY REFUSAL, in both languages. Manifest keys (`docs.guidelines`), file names
#: and the profile chain are identifiers and are never translated.
SAY: dict[str, dict[str, str]] = {
    # ── refusals: one sentence each, and the command exits 1 ──────────────────────────────────
    "refuse.language": {
        "en": "`--language` is en or pt-BR, not {asked!r}.",
        "pt-BR": "`--language` é en ou pt-BR, não {asked!r}."},
    "refuse.url": {
        "en": "{target} is an address, and explain reads a checkout on this machine — clone it "
              "and pass the directory.",
        "pt-BR": "{target} é um endereço, e o explain lê um checkout nesta máquina — clone o "
                 "repositório e passe o diretório."},
    "refuse.no_dir": {
        "en": "{target} is not a directory on this machine, so there is no checkout to read.",
        "pt-BR": "{target} não é um diretório nesta máquina, então não há checkout para ler."},
    "refuse.no_manifest": {
        "en": "{target} has no manifest at {manifest}, so nothing tells the platform what this "
              "project is — `beeverforge env read {target}` proposes one.",
        "pt-BR": "{target} não tem manifesto em {manifest}, então nada diz à plataforma o que é "
                 "este projeto — `beeverforge env read {target}` propõe um."},
    "refuse.retired": {
        "en": "{target} keeps its manifest under {retired}/, a name this platform no longer "
              "reads — rename the directory to {current}/.",
        "pt-BR": "{target} guarda o manifesto em {retired}/, um nome que a plataforma não lê "
                 "mais — renomeie o diretório para {current}/."},
    "refuse.invalid_manifest": {
        "en": "The manifest at {manifest} does not load: {why}.",
        "pt-BR": "O manifesto em {manifest} não carrega: {why}."},
    "refuse.no_profile": {
        "en": "The manifest declares `profile: {name}` and no such profile exists — looked in "
              "{looked}.",
        "pt-BR": "O manifesto declara `profile: {name}` e esse perfil não existe — procurei em "
                 "{looked}."},
    "refuse.bad_profile": {
        "en": "The profile `{name}` does not resolve, and a job would hold on it: {why}",
        "pt-BR": "O perfil `{name}` não resolve, e um job pararia nele: {why}"},
    "refuse.budget": {
        "en": "{variable} is {value!r}, which is neither a number of bytes nor `off`, and a job "
              "would hold on it — set a positive whole number of bytes, or `off`.",
        "pt-BR": "{variable} é {value!r}, que não é um número de bytes nem `off`, e um job "
                 "pararia nele — defina um número inteiro positivo de bytes, ou `off`."},
    "or": {"en": " or ", "pt-BR": " ou "},

    # ── the header ────────────────────────────────────────────────────────────────────────────
    "profile": {"en": "profile", "pt-BR": "perfil"},
    "profile.none": {
        "en": "none declared — every framework file is kept",
        "pt-BR": "nenhum declarado — todo arquivo do framework é mantido"},
    "profile.project": {"en": "the project's own", "pt-BR": "do próprio projeto"},
    "profile.shipped": {"en": "shipped with the package", "pt-BR": "vem com o pacote"},
    "operator": {"en": "operator", "pt-BR": "operador"},
    "gate_overlay": {"en": "gate overlay", "pt-BR": "camada de gates"},
    "intro": {
        "en": "What a planner or executor pass is handed, in order (the card is each ticket's "
              "own):",
        "pt-BR": "O que um passo de planner ou executor recebe, em ordem (o cartão é de cada "
                 "ticket):"},

    # ── the layers ────────────────────────────────────────────────────────────────────────────
    "layer.role": {"en": "role prompt", "pt-BR": "prompt do papel"},
    "layer.framework": {"en": "framework", "pt-BR": "framework"},
    "layer.profile": {"en": "profile", "pt-BR": "perfil"},
    "layer.operator": {"en": "operator", "pt-BR": "operador"},
    "layer.index": {"en": "index", "pt-BR": "índice"},
    "layer.knowledge": {"en": "knowledge map", "pt-BR": "mapa do código"},
    "layer.records": {"en": "design record", "pt-BR": "registro de design"},

    # ── what became of each ───────────────────────────────────────────────────────────────────
    "role.shipped": {
        "en": "{path} — the package's own; nothing overrides it",
        "pt-BR": "{path} — o do pacote; nada o sobrepõe"},
    "role.add-on": {
        "en": "the add-on's own prompt (its RoleSpec), one layer",
        "pt-BR": "o prompt do próprio add-on (seu RoleSpec), uma camada só"},
    "role.missing": {
        "en": "missing — {path} ships with the package, so the installation is incomplete",
        "pt-BR": "ausente — {path} vem com o pacote, então a instalação está incompleta"},
    "kept": {"en": "kept", "pt-BR": "mantido"},
    "kept.unreplaced": {
        "en": "kept — the profile replaces it with {detail}, which is not in the checkout",
        "pt-BR": "mantido — o perfil o substitui por {detail}, que não está no checkout"},
    "kept.extend": {
        "en": "added by the profile (extend)",
        "pt-BR": "acrescentado pelo perfil (extend)"},
    "kept.constraint": {"en": "inlined in full", "pt-BR": "incluído inteiro"},
    "kept.size_rule": {
        "en": "binding — read before any other sizing text, by the sizer and the planner only",
        "pt-BR": "vinculante — lida antes de qualquer outro texto de tamanho, só pelo sizer e "
                 "pelo planner"},
    "kept.size_rule.max": {
        "en": "binding — read before any other sizing text, by the sizer and the planner only; "
              "a plan estimating more than {detail} changed lines is held",
        "pt-BR": "vinculante — lida antes de qualquer outro texto de tamanho, só pelo sizer e "
                 "pelo planner; um plano que estime mais de {detail} linhas alteradas é retido"},
    # what the prompt budget made of a kept document (#364): left out and named in the prompt, or
    # cut at `_MAX_DOC_CHARS` with the rest named — never "inlined in full" over a cut
    "left_out": {
        "en": "left out — over the {budget}-byte prompt budget; named in the prompt at {path}",
        "pt-BR": "deixado de fora — acima do orçamento de {budget} bytes do prompt; citado no "
                 "prompt em {path}"},
    "truncated": {
        "en": "inlined up to {cut} of {whole} characters",
        "pt-BR": "incluído até {cut} de {whole} caracteres"},
    "waived": {"en": "waived by {detail}", "pt-BR": "dispensado por {detail}"},
    "replaced": {"en": "replaced by {detail}", "pt-BR": "substituído por {detail}"},
    "refused": {"en": "refused — {detail}", "pt-BR": "recusado — {detail}"},
    "unreadable": {
        "en": "left out — {detail}",
        "pt-BR": "deixado de fora — {detail}"},
    "missing": {
        "en": "missing — no such file in the checkout",
        "pt-BR": "ausente — esse arquivo não existe no checkout"},
    "missing.size_rule": {
        "en": "could not be read — the sizer leaves the card unsized with a note, and the planner "
              "runs without it",
        "pt-BR": "não pôde ser lida — o sizer deixa o cartão sem tamanho, com uma nota, e o "
                 "planner roda sem ela"},
    "missing.glob": {
        "en": "matched no .md files — the agent runs without them",
        "pt-BR": "não encontrou nenhum .md — o agente roda sem eles"},
    "missing.name": {
        "en": "named by the profile's `{detail}:` and no framework or operator guideline has "
              "that name — the line changes nothing",
        "pt-BR": "citado no `{detail}:` do perfil e nenhuma diretriz do framework ou do "
                 "operador tem esse nome — a linha não muda nada"},
    "missing.dir": {
        "en": "no such directory — every job runs without the operator's guidelines",
        "pt-BR": "esse diretório não existe — todo job roda sem as diretrizes do operador"},
    "empty": {
        "en": "holds no .md guidelines — every job runs without the operator's guidelines",
        "pt-BR": "não tem nenhuma diretriz .md — todo job roda sem as diretrizes do operador"},
    "unreachable": {
        "en": "{detail} document(s), indexed only by a box that can open the directory — "
              "explain runs in none, so they are not in the index below",
        "pt-BR": "{detail} documento(s), indexados só por uma caixa que consegue abrir o "
                 "diretório — o explain não roda em nenhuma, então não estão no índice abaixo"},
    "records.elsewhere": {
        "en": "in the product's context repository — this checkout is no registered project's, so "
              "explain cannot tell which one; a job is lent them",
        "pt-BR": "no repositório de contexto do produto — este checkout não é de nenhum projeto "
                 "registrado, então o explain não sabe qual é; um job os recebe"},
    "records.unread": {
        "en": "in the product's context repository, which could not be read here — the log below "
              "says why",
        "pt-BR": "no repositório de contexto do produto, que não pôde ser lido aqui — o log "
                 "abaixo diz por quê"},
    "knowledge": {
        "en": "on — added per job when a fresh bundle describes its checkout; not read here",
        "pt-BR": "ligado — entra por job quando um pacote atualizado descreve o checkout; não é "
                 "lido aqui"},
    "log": {
        "en": "The job's log says, on every pass:",
        "pt-BR": "O log do job diz, a cada passo:"},

    # ── why a path was refused (`context.resolve_inside`'s reasons) ───────────────────────────
    "why.outside the repository": {"en": "outside the repository",
                                   "pt-BR": "fora do repositório"},
    "why.the repository itself, not a file": {"en": "the repository itself, not a file",
                                              "pt-BR": "o próprio repositório, não um arquivo"},
    "why.could not be resolved": {"en": "could not be resolved",
                                  "pt-BR": "não pôde ser resolvido"},
    "why.not UTF-8": {"en": "not UTF-8 — save it as UTF-8",
                      "pt-BR": "não é UTF-8 — salve-o em UTF-8"},
    "why.could not be read": {"en": "could not be read — save it as UTF-8, readable by the worker",
                              "pt-BR": "não pôde ser lido — salve-o em UTF-8, legível pelo worker"},
}


class Refused(Exception):
    """One sentence, already in the reader's language. The command prints it and exits 1."""


def _shown(path: Path) -> str:
    """A package file as `beeverforge/org_defaults/...`; anything else as it was given."""
    try:
        return path.resolve().relative_to(_PACKAGE_PARENT).as_posix()
    except (OSError, ValueError):
        return str(path)


def _is_an_address(target: str) -> bool:
    """The same reading `env apply` and the doctor give a registered `repo_path`."""
    return "://" in target or target.startswith("git@")


@contextmanager
def _the_jobs_log() -> Iterator[list[str]]:
    """Every warning the job's own code logs while it runs here — captured and printed once, under
    its own heading, instead of interleaved with the table on stderr."""
    said: list[str] = []

    class _Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            said.append(record.getMessage())

    logger = logging.getLogger("beeverforge")
    keep = _Keep(level=logging.WARNING)
    propagated = logger.propagate
    logger.addHandler(keep)
    logger.propagate = False
    try:
        yield said
    finally:
        logger.removeHandler(keep)
        logger.propagate = propagated


def _manifest(checkout: Path, target: str, language: str):
    import yaml
    from pydantic import ValidationError

    from beeverforge.contracts import Manifest
    from beeverforge.util import utf8, yaml_io

    try:
        manifest_file = namespace.resolve(checkout, namespace.MANIFEST, project=checkout.name)
    except namespace.RetiredNamespace:
        raise Refused(_say(SAY, "refuse.retired", language, target=target,
                           retired=namespace.RETIRED_DIR, current=namespace.DIR)) from None
    if not manifest_file.is_file():
        raise Refused(_say(SAY, "refuse.no_manifest", language, target=target,
                           manifest=namespace.in_repo(checkout, namespace.MANIFEST)))
    shown = (Path(target) / namespace.in_repo(checkout, namespace.MANIFEST)).as_posix()
    try:
        data = yaml_io.load(utf8.text_of(manifest_file, shown)) or {}
        if not isinstance(data, dict):
            raise ValueError(f"a YAML mapping, not {type(data).__name__}")
        # VALIDATED WITHOUT THE REGISTRY'S CONTEXT, as every `Manifest(...)` outside
        # `loader.load_manifest` is: a path is not a registered project, and the one rule that
        # needs the registry (`CI_THAT_READS_NO_DEPLOY`) is about deploys, not about the prompt
        return Manifest.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first.get("loc", ())) or "manifest"
        why = f"{where}: {first.get('msg', '')}".rstrip(". ")
    except (ValueError, OSError, yaml.YAMLError) as exc:
        why = " ".join(str(exc).split()).rstrip(". ")
    raise Refused(_say(SAY, "refuse.invalid_manifest", language, manifest=shown, why=why))


def _profile(manifest, checkout: Path, language: str):
    from beeverforge.policy.profiles import ProfileError, resolve_profile

    try:
        return resolve_profile(manifest.profile, project_dir=checkout)
    except ProfileError as exc:
        looked = getattr(exc, "looked", ())
        if looked:
            joined = _say(SAY, "or", language).join(_shown(Path(p)) for p in looked)
            name = getattr(exc, "name", "") or manifest.profile
            raise Refused(_say(SAY, "refuse.no_profile", language, name=name,
                               looked=joined)) from None
        raise Refused(_say(SAY, "refuse.bad_profile", language, name=manifest.profile,
                           why=" ".join(str(exc).split()))) from None


def _header(profile, checkout: Path, language: str) -> list[str]:
    """The profile the project declares — its chain, and where each link was read — the
    operator's directory and the gate overlay when either is set."""
    from beeverforge.orchestrator import operator_guidelines
    from beeverforge.policy import gate_overlay
    from beeverforge.policy.profiles import FRAMEWORK_PROFILES_DIR, _locate

    overlay_state = gate_overlay.doctor_state()
    if overlay_state.status == "refused":
        raise Refused(overlay_state.message)
    overlay_line = ""
    if overlay_state.status == "applied" and overlay_state.overlay is not None:
        stamp = overlay_state.overlay.stamp
        overlay_line = f"{gate_overlay.ENV_VAR}={stamp.describe()}"
    labels = [_say(SAY, "profile", language), _say(SAY, "operator", language)]
    if overlay_line:
        labels.append(_say(SAY, "gate_overlay", language))
    width = max(len(label) for label in labels)
    if profile is None:
        lines = [f"  {labels[0].ljust(width)}  {_say(SAY, 'profile.none', language)}"]
    else:
        lines = [f"  {labels[0].ljust(width)}  {' → '.join(profile.names)}"]
        links = [(name, _locate(name, checkout)) for name in profile.names]
        named = max(len(name) for name, _ in links)
        for name, where in links:
            if where is None:
                continue
            if where.parent == FRAMEWORK_PROFILES_DIR:
                source = f"{_shown(where)} — {_say(SAY, 'profile.shipped', language)}"
            else:
                source = (f"{where.relative_to(checkout).as_posix()} — "
                          f"{_say(SAY, 'profile.project', language)}")
            lines.append(f"  {''.ljust(width)}    {name.ljust(named)}  {source}")
    directory = operator_guidelines.configured_dir()
    if directory is not None:
        lines.append(f"  {labels[1].ljust(width)}  {operator_guidelines.ENV_VAR}={directory}")
    if overlay_line:
        lines.append(f"  {labels[2].ljust(width)}  {overlay_line}")
    return lines


def _number(n: int, language: str) -> str:
    """`8,000` in English and `8.000` in Portuguese."""
    return f"{n:,}".replace(",", ".") if language == "pt-BR" else f"{n:,}"


def _budget_fate(doc, fit, language: str) -> str | None:
    """What the prompt budget made of a kept document, or None when it is inlined whole."""
    if any(doc is d for d in fit.left_out):
        return _say(SAY, "left_out", language, budget=_number(fit.budget, language),
                    path=f"`{doc.open_at}`")
    if doc.truncated:
        return _say(SAY, "truncated", language, cut=_number(len(doc.text), language),
                    whole=_number(doc.chars_on_disk, language))
    return None


def _fate(t, language: str) -> str:
    from beeverforge.orchestrator import context as ctx

    if t.fate == ctx.KEPT:
        if t.layer == "docs.constraints":
            return _say(SAY, "kept.constraint", language)
        if t.layer == ctx.SIZE_RULE_LAYER:
            return _say(SAY, "kept.size_rule.max" if t.detail else "kept.size_rule", language,
                        detail=t.detail)
        if t.layer == ctx.PROFILE:
            return _say(SAY, "kept.extend", language)
        if t.detail:
            return _say(SAY, "kept.unreplaced", language, detail=t.detail)
        return _say(SAY, "kept", language)
    if t.fate == ctx.REFUSED:
        return _say(SAY, "refused", language,
                    detail=_say(SAY, f"why.{t.detail}", language).removeprefix("why."))
    if t.fate == ctx.MISSING:
        if t.layer in ("docs.constraints", "docs.architecture"):
            return _say(SAY, "missing.glob", language)
        if t.layer == ctx.SIZE_RULE_LAYER:
            return _say(SAY, "missing.size_rule", language)
        if t.layer == ctx.OPERATOR:
            return _say(SAY, "missing.dir", language)
        if t.layer == ctx.PROFILE and t.detail:
            return _say(SAY, "missing.name", language, detail=t.detail)
        return _say(SAY, "missing", language)
    if t.fate == ctx.UNREADABLE:
        why = t.detail
        if "not UTF-8" in why:
            why = "not UTF-8"
        elif why.startswith("could not be read"):
            why = "could not be read"
        return _say(SAY, "unreadable", language,
                    detail=_say(SAY, f"why.{why}", language).removeprefix("why."))
    return _say(SAY, t.fate, language, detail=t.detail)


def _registered_at(checkout: Path):
    """The registered project `checkout` is the code of — by its `repo_path`, or by the tree the
    worker's cache serves for it — or None."""
    from beeverforge.factory import looks_like_a_clone_url
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.repo_cache import default_root, served_places

    here = checkout.resolve()
    for project in ProjectRegistry().list():
        raw = str(getattr(project, "repo_path", "") or "").strip()
        held = [*served_places(default_root(), project.name)]
        if raw and not looks_like_a_clone_url(raw):
            held.append(Path(raw).expanduser())
        if any(path.resolve() == here for path in held):
            return project
    return None


def _records(checkout: Path):
    """`(project, records)` — the registered project this checkout is of, and its design records
    where they live (`records_at_rest`). A registry that cannot be read is said in the log."""
    from beeverforge.runtime.product_material import records_at_rest

    try:
        project = _registered_at(checkout)
    except Exception as exc:  # noqa: BLE001 — the explanation stands; what it lacks is said
        _log.warning("BEEVERFORGE_EXPLAIN_REGISTRY_UNREAD the registry could not be read to find "
                     "whose checkout this is (%s)", str(exc)[:160])
        return None, None
    return project, (records_at_rest(project) if project is not None else None)


def _layer(t, language: str) -> str:
    from beeverforge.orchestrator import context as ctx

    if t.layer in (ctx.FRAMEWORK, ctx.PROFILE, ctx.OPERATOR):
        return _say(SAY, f"layer.{t.layer}", language)
    return t.layer  # a manifest key, which is an identifier


def explain(target: str, *, language: str = "en", full: bool = False) -> str:
    """The blocks a planner or executor pass of the project at `target` is handed, one line each,
    in the order the job inlines them — or `Refused`, one sentence, in `language`.

    `full` prints each block's text under its line, exactly as the prompt carries it."""
    from beeverforge.adapters.agent import roles
    from beeverforge.adapters.agent.base import fit_documents
    from beeverforge.orchestrator import context as ctx

    if language not in LANGUAGES:
        raise Refused(_say(SAY, "refuse.language", "en", asked=language))
    if _is_an_address(target):
        raise Refused(_say(SAY, "refuse.url", language, target=target))
    checkout = Path(target).expanduser()
    if not checkout.is_dir():
        raise Refused(_say(SAY, "refuse.no_dir", language, target=target))

    with _the_jobs_log() as said:
        manifest = _manifest(checkout, target, language)
        profile = _profile(manifest, checkout, language)
        project, records = _records(checkout)
        trace: list[ctx.Traced] = []
        # WHERE THE JOB'S BOX OPENS THE OPERATOR DIRECTORY, asked of the box this deployment runs,
        # built as the job builds it: without it the operator tier is pinned here and left out by
        # the job, and the fates below would name the project's own guideline instead (review of
        # #364). Nothing is built when no operator directory is configured.
        from beeverforge.orchestrator.operator_guidelines import deployment_root
        from beeverforge.runtime.temporal.io import default_sandbox

        try:
            context = ctx.build_context(manifest, checkout, ctx._BLANK_CARD, knowledge_map="",
                                        profile=profile, trace=trace, records=records,
                                        operator_root=deployment_root(default_sandbox()))
        except ctx.PromptBudgetError:
            raise Refused(_say(SAY, "refuse.budget", language, variable=ctx.ENV_VAR_PROMPT_BUDGET,
                               value=os.environ.get(ctx.ENV_VAR_PROMPT_BUDGET, "").strip())
                          ) from None
    # THE FIT A BLANK CARD'S BRIEF MAKES (#364): the job's own `fit_documents`, so a fate below is
    # the brief's decision and not a second one. The trace's inlined entries ARE the context's
    # documents, in order — `build_context` writes both from the same read.
    fit = fit_documents(context)
    inlined = iter(context.documents)

    # ── the rows: (layer, name, fate, text) ──────────────────────────────────────────────────
    rows: list[tuple[str, str, str, str | None]] = []
    for role in ctx._PASSES_THAT_INLINE_THE_DOCUMENTS:
        kind, path = roles.role_prompt_source(role)
        fate = _say(SAY, f"role.{kind}", language, path=_shown(path) if path else "")
        rows.append((_say(SAY, "layer.role", language), role, fate,
                     roles.role_prompt(role) if kind != roles.NOWHERE else None))
    for t in trace:
        if t.layer == "docs.records":
            # NOT WHAT THE JOB'S LOG SAYS ON EVERY PASS: a job of the project is lent them
            rows.append((_layer(t, language), t.name,
                         _say(SAY, "records.unread" if project is not None
                              else "records.elsewhere", language), None))
            said[:] = [line for line in said if line != ctx.RECORDS_NOT_LENT]
            continue
        fate = _fate(t, language)
        if t.text is not None:
            fate = _budget_fate(next(inlined), fit, language) or fate
        rows.append((_layer(t, language), t.name, fate, t.text))
    for line in context.doc_index.splitlines():
        name, _, summary = line.partition(" — ")
        rows.append((_say(SAY, "layer.index", language), name, summary, None))
    for line in context.records_index:
        name, _, title = line.partition(" — ")
        rows.append((_say(SAY, "layer.records", language), name, title, None))
    if manifest.knowledge_map:
        rows.append((_say(SAY, "layer.knowledge", language), "", _say(SAY, "knowledge", language),
                     None))

    out = [f"beeverforge explain · {target}", "", *_header(profile, checkout, language), "",
           _say(SAY, "intro", language), ""]

    width_layer = max(len(layer) for layer, _, _, _ in rows)
    width_name = min(max(len(name) for _, name, _, _ in rows), 40)
    for layer, name, fate, text in rows:
        out.append(f"  {layer.ljust(width_layer)}  {name.ljust(width_name)}  {fate}".rstrip())
        if full and text:
            out += [("      " + line).rstrip() for line in text.rstrip("\n").splitlines()]
            out.append("")

    if said:
        out += ["", _say(SAY, "log", language)]
        out += [f"  {' '.join(line.split())}" for line in said]
    return "\n".join(out) + "\n"
