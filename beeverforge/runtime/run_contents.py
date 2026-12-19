"""What the watched run published, for the criteria that name it (proof at the source).

A GREEN RUN THAT PUBLISHED NOTHING CONFIRMED A CRITERION ABOUT A PUBLISHED DIGEST: a criterion seen
after the merge was met by the watched pipeline going green, and the factory never looked at what
that run left. `look` asks the project's forge (`adapters/forge/base.py::RunContentsForge`) what
the run published, and answers each expectation (`criteria.expected_artefacts`) in one of three
ways, never two:

  confirmed   every artefact it names is there — an artefact of that name, or a file of that name in
              one — or, for a claim that names nothing, the run published something;
  missing     the listing was read whole, and it is not there;
  unknown     the forge could not be asked, or an artefact that might hold it was not looked
              inside: nothing is assumed.

BOUNDED: an artefact is opened only for a name no artefact carries itself, at most
`ARTEFACTS_OPENED` of them, all within `WITHIN` seconds; what was not opened is "could not tell",
never "not there". Only names are read; no content is kept or written.

NEVER RAISES. The sentences are a voice table, `en` and `pt-BR`, served through the product voice's
choice: one for the card, whose reader may be the person who asked for it, and one for the
operators, who are also told what the forge answered.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

log = logging.getLogger("beeverforge.runtime.run_contents")

#: The most artefacts one look opens, and the seconds it may take over all of them.
ARTEFACTS_OPENED = 20
WITHIN = 60.0
#: How many of what a run published a sentence names.
NAMED_AT_MOST = 8


@dataclass(frozen=True)
class Seen:
    """What one look found: `(criterion, its names)` confirmed and missing, why the rest could not
    be told (`unknown`, `""` when everything was), and what the run published, by name."""

    confirmed: list[tuple[int, list[str]]] = field(default_factory=list)
    missing: list[tuple[int, list[str]]] = field(default_factory=list)
    undecided: list[tuple[int, list[str]]] = field(default_factory=list)
    unknown: str = ""
    published: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Every expectation is confirmed. Nothing missing is not enough: unknown is not yes."""
        return not self.missing and not self.unknown


def _same(name: str, path: str) -> bool:
    return path.rstrip("/").rpartition("/")[2].casefold() == name.casefold()


def look(forge, *, run: str, expected, within: float = WITHIN,
         clock: Callable[[], float] = time.monotonic) -> Seen:
    """What `run` (its id) published, against `expected` (`contracts.run.ExpectedArtefact`s)."""
    from beeverforge.adapters.forge.base import lists_a_run
    from beeverforge.contracts.forge_capabilities import cannot

    wanted = [(int(e.criterion), list(e.names)) for e in expected or ()]
    if not wanted:
        return Seen()

    def nobody_could_tell(why: str) -> Seen:
        return Seen(undecided=wanted, unknown=why)

    if not str(run or "").strip():
        return nobody_could_tell("the watch does not know which run went green")
    if not lists_a_run(forge):
        return nobody_could_tell(cannot(forge, "run_contents", instead=False))
    until = clock() + within
    try:
        rows = forge.run_artefacts(run=str(run))
        if not isinstance(rows, list):
            raise TypeError("the listing could not be read")
    except Exception as exc:  # noqa: BLE001 — unknown, said: never "it published nothing"
        log.info("what run %s published could not be read (%s)", run, str(exc)[:160])
        return nobody_could_tell(f"what run {run} published could not be read "
                                 f"({' '.join(str(exc).split())[:160]})")
    published = [str(r.get("name") or "") for r in rows if r.get("name")]
    names = list(dict.fromkeys(n for _c, many in wanted for n in many))
    there = {n for n in names if any(_same(n, p) for p in published)}
    # WHAT WAS NOT READ: a listing cut short, an artefact not opened
    unread = ["the rest of its artefacts"] if any(not r.get("name") for r in rows) else []
    for i, row in enumerate(r for r in rows if r.get("name")):
        if there >= set(names):
            break
        left = until - clock()
        files = None
        if i < ARTEFACTS_OPENED and left > 0:
            try:
                files = forge.artefact_files(run=str(run), artefact=row, timeout=left)
            except Exception as exc:  # noqa: BLE001 — that one artefact is unread
                log.info("the files of %s in run %s could not be listed (%s)", row["name"], run,
                         str(exc)[:160])
        if files is None:
            unread.append(str(row["name"]))
            continue
        there |= {n for n in names if any(_same(n, f) for f in files)}
    confirmed: list[tuple[int, list[str]]] = []
    missing: list[tuple[int, list[str]]] = []
    undecided: list[tuple[int, list[str]]] = []
    for criterion, many in wanted:
        absent = [n for n in many if n not in there] if many else ([] if published else [""])
        if not absent:
            confirmed.append((criterion, many))
        elif unread:
            undecided.append((criterion, [n for n in absent if n]))
        else:
            missing.append((criterion, [n for n in absent if n]))
    why = (f"nobody could look inside {', '.join(unread[:NAMED_AT_MOST])} of run {run}"
           if undecided else "")
    return Seen(confirmed=confirmed, missing=missing, undecided=undecided, unknown=why,
                published=published)


# ── what is said ───────────────────────────────────────────────────────────────────────────────

_SAID = {
    "en": {
        "confirmed": "Criterion {n} is confirmed: the run published {what}.",
        "something": "something ({published})",
        "missing": "Criterion {n} is not met: the run did not publish {what}.",
        "nothing_named": "any artefact",
        "published": "It published: {published}.", "none": "It published nothing.",
        "unknown": "Criterion {n} is not confirmed: whether the run published {what} could not be "
                   "read.",
        "held": ("The change is merged and the {env} deploy run went green, but that does not "
                 "confirm this card. {what} {url}\nThe people who run the factory have been told. "
                 "The card is delivered as soon as a run that contains this change is seen to have "
                 "it: the factory checks that itself, and nobody needs to verify anything."),
        "told": ("{project}#{issue}: the {env} deploy run is green and the card is not delivered. "
                 "{what} {url}{why}\nEither the pipeline does not publish it, or the card names "
                 "it wrongly."),
        "why": "\nWhat the forge answered: {why}.",
        "and": " and ",
    },
    "pt-BR": {
        "confirmed": "Critério {n} confirmado: a execução publicou {what}.",
        "something": "algo ({published})",
        "missing": "Critério {n} não atendido: a execução não publicou {what}.",
        "nothing_named": "nenhum artefato",
        "published": "Ela publicou: {published}.", "none": "Ela não publicou nada.",
        "unknown": "Critério {n} não confirmado: não foi possível ler se a execução publicou "
                   "{what}.",
        "held": ("A mudança foi integrada e a execução do deploy de {env} ficou verde, mas isso "
                 "não confirma este cartão. {what} {url}\nQuem opera a fábrica foi avisado. O "
                 "cartão é entregue assim que uma execução que contenha esta mudança tiver o que "
                 "falta: a fábrica verifica isso sozinha, e ninguém precisa conferir nada."),
        "told": ("{project}#{issue}: a execução do deploy de {env} está verde e o cartão não foi "
                 "entregue. {what} {url}{why}\nOu o pipeline não publica isso, ou o cartão dá o "
                 "nome errado."),
        "why": "\nO que o serviço do repositório respondeu: {why}.",
        "and": " e ",
    },
}


def _words(language: str | None) -> dict:
    from beeverforge.product.voice import _pick

    return _pick(_SAID, language)


def findings(seen: Seen, *, language: str | None = None) -> str:
    """Each expectation's answer, one sentence each, and what the run did publish when something
    is missing."""
    words = _words(language)
    published = ", ".join(seen.published[:NAMED_AT_MOST]) + (
        "…" if len(seen.published) > NAMED_AT_MOST else "")

    def what(names: list[str], otherwise: str) -> str:
        return words["and"].join(names) if names else otherwise

    out = [words["missing"].format(n=n, what=what(names, words["nothing_named"]))
           for n, names in seen.missing]
    out += [words["unknown"].format(n=n, what=what(names, words["nothing_named"]))
            for n, names in seen.undecided]
    out += [words["confirmed"].format(n=n, what=what(names, words["something"].format(
        published=published))) for n, names in seen.confirmed]
    if seen.missing:
        out.append(words["published"].format(published=published) if published else words["none"])
    return " ".join(out)


def held_note(seen: Seen, *, env: str, url: str = "", language: str | None = None) -> str:
    """What the card says when the green run does not confirm it: exactly what is missing or could
    not be read, and that nobody is asked to check. Never the forge's own words."""
    return _words(language)["held"].format(env=env, what=findings(seen, language=language),
                                           url=url).strip()


def for_operators(project: str, issue: str, seen: Seen, *, env: str, url: str = "",
                  language: str | None = None) -> str:
    """The operators' telling: the same finding, with what the forge answered when it could not be
    asked."""
    words = _words(language)
    return words["told"].format(
        project=project, issue=str(issue).lstrip("#"), env=env, url=url,
        what=findings(seen, language=language),
        why=words["why"].format(why=seen.unknown) if seen.unknown else "").strip()


def stage_of(seen: Seen) -> str:
    """The finding as the card's record keeps it, beside the run (`facts["deploy"]["stage"]`)."""
    names = [n for _c, many in seen.missing for n in many]
    if seen.missing:
        return f"its run did not publish {', '.join(names) or 'any artefact'}"
    return "what its run published could not be read" if seen.unknown else ""
