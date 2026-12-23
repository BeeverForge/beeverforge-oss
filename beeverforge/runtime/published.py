"""WHICH VERSION A CARD IS TO USE, when it waited for a card of ANOTHER repository of its product
(#1288): what that card's delivery published, read off the run that delivered it.

A card that waits for a library in its own repository finds it in the base it is built from. One
that waits for a library in another repository gets a package, and nothing told it which: the wait
ended when the library's pipeline went green, and the consumer's builder chose a version from
memory. So, for each card it waited for that lives in another repository, the run that contains the
merge is asked what it published — the package files among its artefacts, whose names carry a
version — and its commit which tags it carries. Both are facts of that run; a registry is not
asked, because no hosted one says which run published a version.

WHEN NO VERSION CAN BE READ, THAT IS SAID, AND WHAT IS MISSING: no pipeline the platform watches, a
run that published no package file, a forge that cannot list one. The builder is told not to guess,
and the card says it to the person who can.

NEVER RAISES, and asks nothing for a card whose every wait is in its own repository.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger("beeverforge.runtime.published")

#: The most cards a card is told the published version of, and the most names told of each.
CARDS_TOLD = 6
NAMED_AT_MOST = 12

#: A package file's name, by what makes it: its name, then its version. A symbols package is the
#: same version again.
_PACKAGES = (
    re.compile(r"^(?P<name>.+?)\.(?P<version>\d+\.\d+(?:\.\d+){0,2}(?:-[0-9A-Za-z.-]+)?)\.nupkg$"),
    re.compile(r"^(?P<name>[^-]+)-(?P<version>\d[^-]*)(?:-[^-]+)?-[^-]+-[^-]+-[^-]+\.whl$"),
    re.compile(r"^(?P<name>.+?)-v?(?P<version>\d+\.\d+(?:\.\d+)*(?:[-.+][0-9A-Za-z.+-]+)?)"
               r"\.(?:tgz|tar\.gz|jar|gem|crate)$"),
)

#: Why no version could be read, each said in `_SAID`.
NO_PIPELINE, NO_RUN, NOT_LISTED = "no_pipeline", "no_run", "not_listed"
NO_PACKAGE, UNREAD = "no_package", "unread"


@dataclass(frozen=True)
class Published:
    """What the delivery of `card` (as its tracker names it), in `repository`, published:
    `packages` (`name version`) and `tags`, or `missing`, why no version is known."""

    card: str
    repository: str
    packages: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    run: str = ""
    missing: str = ""

    @property
    def known(self) -> bool:
        return bool(self.packages or self.tags)


def package_of(path: str) -> str:
    """`name version` of the package file at `path`, `""` for a file that is none."""
    leaf = str(path or "").rstrip("/").rpartition("/")[2]
    for shape in _PACKAGES:
        found = shape.match(leaf)
        if found:
            return f"{found['name']} {found['version']}"
    return ""


def look(forge, *, merge: str, workflow: str, branch: str) -> Published:
    """What the delivery of the change merged as `merge` published, asked of the forge of its
    repository: the green run of `workflow` that contains it, its package files, and the tags of
    the commit it ran on. A row that cannot answer one of them is not asked twice."""
    from beeverforge.runtime import later_deploy

    here = Published(card="", repository="")
    if not merge:
        return _but(here, missing=NO_RUN)
    run, sha, why = "", merge, ""
    if workflow:
        found = later_deploy.look(forge, merge_sha=merge, workflow=workflow, branch=branch)
        if found.proof is None:
            why = NO_RUN
        else:
            run, sha = found.proof.run, found.proof.sha or merge
            here = _but(here, run=found.proof.url or run)
    else:
        why = NO_PIPELINE
    tags = _tags(forge, dict.fromkeys((sha, merge)))
    packages: tuple[str, ...] = ()
    if run:
        packages, why = _packages(forge, run)
    return _but(here, packages=packages, tags=tags, missing="" if packages or tags else why)


def _but(published: Published, **changed) -> Published:
    from dataclasses import replace

    return replace(published, **changed)


def _packages(forge, run: str) -> tuple[tuple[str, ...], str]:
    """`(the packages `run` published, "")`, or `((), why)`."""
    import time

    from beeverforge.adapters.forge.base import lists_a_run
    from beeverforge.runtime.run_contents import ARTEFACTS_OPENED, WITHIN

    if not lists_a_run(forge):
        return (), NOT_LISTED
    until = time.monotonic() + WITHIN
    try:
        rows = [r for r in forge.run_artefacts(run=run) if r.get("name")]
    except Exception as exc:  # noqa: BLE001 — not read, said: never "it published nothing"
        log.info("what run %s published could not be read (%s)", run, str(exc)[:160])
        return (), UNREAD
    names = [str(r["name"]) for r in rows]
    unread = len(rows) > ARTEFACTS_OPENED
    for row in rows[:ARTEFACTS_OPENED]:
        left = until - time.monotonic()
        try:
            files = forge.artefact_files(run=run, artefact=row, timeout=left) if left > 0 else None
        except Exception as exc:  # noqa: BLE001 — that one artefact is unread
            log.info("the files of %s in run %s could not be listed (%s)", row["name"], run,
                     str(exc)[:160])
            files = None
        unread = unread or files is None
        names += files or ()
    found = tuple(dict.fromkeys(p for p in map(package_of, names) if p))
    return found[:NAMED_AT_MOST], "" if found else UNREAD if unread else NO_PACKAGE


def _tags(forge, commits) -> tuple[str, ...]:
    from beeverforge.adapters.forge.base import tags_at

    found = (tag for sha in commits for tag in tags_at(forge, sha=sha))
    return tuple(dict.fromkeys(found))[:NAMED_AT_MOST]


def of_what_it_waited_for(project, waits, *, repository_of: Callable[[str], str], home: str,
                          ask: Callable[[str, str], Published]) -> list[Published]:
    """`Published` for each of `waits` (refs) whose change is in another repository than `home`, the
    waiting card's own: `repository_of(ref)` says which, and `ask(ref, repository)` what its
    delivery published. One that could not be asked is `UNREAD`."""
    out: list[Published] = []
    for ref in waits:
        if len(out) >= CARDS_TOLD:
            log.info("BEEVERFORGE_PUBLISHED_CUT %s: the first %d cards it waited for in another "
                     "repository are told, and the rest are not", getattr(project, "name", "?"),
                     CARDS_TOLD)
            break
        repository = ""
        try:
            repository = repository_of(ref)
            if not repository or repository.casefold() == home.casefold():
                continue
            found = ask(ref, repository)
        except Exception as exc:  # noqa: BLE001 — said on the card and in the brief as not known
            log.warning("BEEVERFORGE_PUBLISHED_UNREAD %s: what %s published could not be read (%s)",
                        getattr(project, "name", "?"), ref, str(exc)[:160])
            if not repository:
                continue
            found = Published("", "", missing=UNREAD)
        out.append(_but(found, card=str(ref), repository=repository))
    return out


# ── what is said ────────────────────────────────────────────────────────────────────────────────

_SAID = {
    "en": {
        "use": "{card} was delivered in `{repository}` and published {what}. Use this version.",
        "packages": "{packages}", "tags": "the tag {tags}", "and": " and ",
        "unknown": ("{card} was delivered in `{repository}`, and which version it published is not "
                    "known: {why}. If this work needs an exact version, say it on this card."),
        NO_PIPELINE: "that repository declares no pipeline for the factory to watch after a merge, "
                     "and the merge carries no tag",
        NO_RUN: "no green run that contains its change was found, and the merge carries no tag",
        NOT_LISTED: "this code service does not say what a run published, and the commit carries "
                    "no tag",
        NO_PACKAGE: "its run kept no package file among its artefacts, and the commit carries no "
                    "tag",
        UNREAD: "what its run published could not be read just now",
    },
    "pt-BR": {
        "use": "O {card} foi entregue em `{repository}` e publicou {what}. Use esta versão.",
        "packages": "{packages}", "tags": "a tag {tags}", "and": " e ",
        "unknown": ("O {card} foi entregue em `{repository}`, e não se sabe qual versão ele "
                    "publicou: {why}. Se este trabalho precisa de uma versão exata, diga qual é "
                    "neste cartão."),
        NO_PIPELINE: "esse repositório não declara nenhum pipeline para a fábrica acompanhar "
                     "depois do merge, e o merge não tem tag",
        NO_RUN: "nenhuma execução verde que contenha a mudança foi encontrada, e o merge não tem "
                "tag",
        NOT_LISTED: "este serviço de código não diz o que uma execução publicou, e o commit não "
                    "tem tag",
        NO_PACKAGE: "a execução não guardou nenhum arquivo de pacote entre os artefatos, e o "
                    "commit não tem tag",
        UNREAD: "não deu para ler agora o que a execução publicou",
    },
}


def said(found: Published, *, language: str | None = None) -> str:
    """`found` in one sentence: for the card's thread in the project's language, and for the
    builder's brief in the platform's."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.product.voice import _pick

    words = _pick(_SAID, language)
    named = {"card": ref_label(found.card), "repository": found.repository}
    if not found.known:
        return words["unknown"].format(why=words[found.missing or UNREAD], **named)
    what = [words["packages"].format(packages=", ".join(f"`{p}`" for p in found.packages))
            ] if found.packages else []
    if found.tags:
        what.append(words["tags"].format(tags=", ".join(f"`{t}`" for t in found.tags)))
    return words["use"].format(what=words["and"].join(what), **named)
