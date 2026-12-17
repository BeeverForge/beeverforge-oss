"""The card that finishes `records move`: the code repository's half, filed as a change of that
code.

SEEN ON A REAL PROJECT'S DRY RUN (2026-12-12): 44 design records, cited by 191 files of the code
repository — 88 source files ("see docs/adr/0003-…md §5"), 43 other records, 17 other documents,
the README, AGENTS.md, the pipeline file, and 18 test files, several of which OPEN the record files
and assert on their text. The command used to open a pull request that deleted the records and left
a pointer: its tests would have failed and every reference dangled.

DECIDED: TAKING RECORDS OUT OF A CODE REPOSITORY IS A CHANGE TO THAT CODE, so the factory does it as
it does any change — a CARD of the project, built by the builder, under the project's gates and
review. `records move --apply` files the records into the context repository, then files ONE card
here, through the card's door (`lifecycle.transition`, `filed`), into the backlog — never the
queue: a person starts it (ADR-0019 §5). The card is the Tech Lead's:

  * the deliverable: remove the moved records, leave the pointer file (its words given), and make
    the manifest say `docs.records: context` (the one edit given);
  * every file of the code repository that cites them and stays, grouped — the tests that OPEN a
    moved file each named with what it opens, as failing until adapted; the tests that only mention
    one, source files, documents and configuration;
  * three criteria the gates prove, each with its proof (`proves_with`): the test suite passes (the
    project's suite gate); no file refers to a moved path that is gone (a new test, the check the
    card names); the pointer is there (the same new test).

It says it delivers CODE (`delivers: code`, `deliverable: code`): it names design records and the
context repository's folder, and a card that names them would otherwise be read as one that
delivers documents (`product/delivery.py`). Its title and objective name no records' folder: the
start check reads `adr` in `docs/adr/` there as a card that asks for a design record
(`readiness._ADR_DELIVERED`), and the paths live in its Context. Its words are in the project's
language (en, pt-BR); its title is the same for every run, so a second run finds it (`existing`)
and files nothing.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath

log = logging.getLogger("beeverforge.onboarding.records_card")

#: The proof of a criterion the card brings its own test for — today's vocabulary
#: (`contracts/criteria.py::_OWN_TEST`, `readiness._unprovable`): a check the suite gate runs.
OWN_TEST = "a new test"
#: How many files of one group the card names; the rest are counted.
NAMED_MAX = 300
#: How many moved files one test's line names.
OPENS_NAMED = 5

_CARD = {
    "en": {
        "title": ("Take out the design records that moved to the product's context "
                  "repository"),
        "objective_head": "Objective", "context_head": "Context",
        "criteria_head": "Acceptance criteria", "out_head": "Out of scope",
        "objective": (
            "The design records of this repository now live in the product's context repository, "
            "`{context_repo}`, in `{folder_to}/` — their ids and file names kept. Take them out of "
            "this repository: remove the {n} file(s) listed under Context, leave the one pointer "
            "file named there where they were, set `docs.records: context` in `{manifest}`, and "
            "adapt every file that cites them, so that nothing here refers to a path that is "
            "gone."),
        "filed_for": (
            "Filed by the Tech Lead for `beeverforge records move {project}`, once the records "
            "were committed into `{context_repo}` at `{commit}`. Until this card is delivered the "
            "project holds its records twice; every pass reads them once, from `{context_repo}`."),
        "to_remove": "**The files to remove** ({n}):",
        "pointer": "**The pointer file**, `{pointer}`, with these words:",
        "manifest": ("**The manifest**: in `{manifest}`, under `docs:`, replace "
                     "`constraints: {glob}` with `records: context`; nothing else of the file "
                     "changes."),
        "manifest_by_hand": ("**The manifest**: `{manifest}` could not be edited by the command "
                             "({why}); under `docs:`, replace `constraints:` with "
                             "`records: context`."),
        "citing": "**What cites them here** — every file that stays ({n}):",
        "citing_none": "**What cites them here**: nothing outside the records themselves.",
        "left": "**Left where they are** — the glob names them, and they are not records ({n}):",
        "rewritten": "its words were not the card's, and were written again",
        "opens": "Tests that open a moved file — they fail until adapted ({n}):",
        "opens_item": "`{path}` — opens {what}",
        "tests": "Tests that only mention one, in a comment or a sentence, and open none ({n}):",
        "source": "Source files ({n}):",
        "documents": "Documents ({n}):",
        "configuration": "Configuration ({n}):",
        "more": "and {n} more",
        "check": (
            "**The check of the second criterion**: a new test that lists every file the "
            "repository tracks (`git ls-files`) and fails when one of them names a path of "
            "\"The files to remove\", and when the pointer file is missing or does not name "
            "`{context_repo}`."),
        "c_suite": "The test suite passes, the tests that opened a moved file adapted.",
        "c_refs": ("No file of the repository refers to a moved path that no longer exists: the "
                   "new test named under Context passes."),
        "c_pointer": ("`{folder_from}/` keeps the pointer file, and it names `{context_repo}` and "
                      "`{folder_to}/`."),
        "out": ("The records' own words: they live in `{context_repo}` now, and this card changes "
                "none of them."),
        "p_title": "# Design records",
        "p_body": (
            "The design records of this product live in its context repository, "
            "`{context_repo}`, in `{folder_to}/` — with everything else about the product. They "
            "were moved there on {day} by `beeverforge records move {project}`, their ids and "
            "file names kept; each says where it came from (`{moved_from}`)."),
        "p_header": "| record | where it is now |",
        "p_new": ("A new design record is written there too: a card that asks for one delivers it "
                  "into the context repository, not here."),
    },
    "pt-BR": {
        "title": "Retirar daqui os registros de design que foram para o repositório de contexto",
        "objective_head": "Objetivo", "context_head": "Contexto",
        "criteria_head": "Critérios de aceitação", "out_head": "Fora do escopo",
        "objective": (
            "Os registros de design deste repositório agora vivem no repositório de contexto do "
            "produto, `{context_repo}`, em `{folder_to}/` — com seus ids e nomes de arquivo. "
            "Retire-os deste repositório: remova os {n} arquivo(s) listados em Contexto, deixe "
            "onde eles estavam o arquivo de ponteiro descrito lá, ponha `docs.records: context` "
            "em `{manifest}` e adapte todo arquivo que os cita, para que nada aqui aponte para um "
            "caminho que não existe mais."),
        "filed_for": (
            "Aberto pelo Tech Lead para `beeverforge records move {project}`, depois que os "
            "registros foram gravados em `{context_repo}` no commit `{commit}`. Até este cartão "
            "ser entregue o projeto tem seus registros em dobro; cada passada os lê uma vez só, "
            "de `{context_repo}`."),
        "to_remove": "**Os arquivos a remover** ({n}):",
        "pointer": "**O arquivo de ponteiro**, `{pointer}`, com estas palavras:",
        "manifest": ("**O manifesto**: em `{manifest}`, sob `docs:`, troque "
                     "`constraints: {glob}` por `records: context`; nada mais do arquivo muda."),
        "manifest_by_hand": ("**O manifesto**: `{manifest}` não pôde ser editado pelo comando "
                             "({why}); sob `docs:`, troque `constraints:` por "
                             "`records: context`."),
        "citing": "**O que os cita aqui** — todo arquivo que fica ({n}):",
        "citing_none": "**O que os cita aqui**: nada além dos próprios registros.",
        "left": "**Ficam onde estão** — o glob os nomeia, e não são registros ({n}):",
        "rewritten": "o texto dele não era o do cartão, e foi escrito de novo",
        "opens": "Testes que abrem um arquivo movido — falham até serem adaptados ({n}):",
        "opens_item": "`{path}` — abre {what}",
        "tests": "Testes que só mencionam algum, num comentário ou numa frase, e não abrem "
                 "nenhum ({n}):",
        "source": "Código-fonte ({n}):",
        "documents": "Documentos ({n}):",
        "configuration": "Configuração ({n}):",
        "more": "e mais {n}",
        "check": (
            "**A verificação do segundo critério**: um teste novo que lista todo arquivo que o "
            "repositório versiona (`git ls-files`) e falha quando algum deles cita um caminho de "
            "\"Os arquivos a remover\", e quando o arquivo de ponteiro falta ou não cita "
            "`{context_repo}`."),
        "c_suite": "A suíte de testes passa, com os testes que abriam um arquivo movido adaptados.",
        "c_refs": ("Nenhum arquivo do repositório aponta para um caminho movido que não existe "
                   "mais: o teste novo descrito em Contexto passa."),
        "c_pointer": ("`{folder_from}/` mantém o arquivo de ponteiro, e ele cita `{context_repo}` "
                      "e `{folder_to}/`."),
        "out": ("As palavras dos próprios registros: eles vivem em `{context_repo}` agora, e este "
                "cartão não muda nenhum."),
        "p_title": "# Registros de design",
        "p_body": (
            "Os registros de design deste produto vivem no seu repositório de contexto, "
            "`{context_repo}`, em `{folder_to}/` — com tudo o mais sobre o produto. Foram movidos "
            "para lá em {day} por `beeverforge records move {project}`, com seus ids e nomes de "
            "arquivo; cada um diz de onde veio (`{moved_from}`)."),
        "p_header": "| registro | onde está agora |",
        "p_new": ("Um registro de design novo também é escrito lá: um cartão que pede um o entrega "
                  "no repositório de contexto, não aqui."),
    },
}

#: The proof of the first criterion, when the project declares a suite: the gate that runs tests.
_SUITE = re.compile(r"test|spec|check|pytest|jest|vitest|mocha|junit|rspec", re.IGNORECASE)


def _said(language: str | None) -> dict[str, str]:
    """The card's sentences in `language`, each picked on its own: `pick` answers one sentence, and
    renders a Brazilian one as Portugal reads it — handed the whole table it raised for pt-PT."""
    from beeverforge.techlead.voice import pick

    return {key: pick({lang: said[key] for lang, said in _CARD.items() if key in said}, language)
            for key in _CARD["en"]}


def title(language: str | None) -> str:
    """The card's title in `language` — the same for every run, so a second run finds it."""
    return _said(language)["title"]


def titles() -> tuple[str, ...]:
    """The card's title in every language it is written in — what `existing` looks for, so a
    project whose language changed between two runs still finds the card the first one filed."""
    return tuple(dict.fromkeys([*(entry["title"] for entry in _CARD.values()), title("pt-PT")]))


def suite_gate(gates: list[str]) -> str:
    """The proof of "the test suite passes": `gate:<name>` of the project's blocking gate that runs
    its tests (its name or command says so), else its first blocking gate, else `""` — a project
    that declares no gate is warned at the start check, never refused."""
    names = [(g.split(":", 1)[0].strip(), g) for g in gates or () if g.split(":", 1)[0].strip()]
    for name, gate in names:
        if _SUITE.search(gate):
            return f"gate:{name}"
    return f"gate:{names[0][0]}" if names else ""


def proves_with(found) -> list[str]:
    """One proof per criterion, in order (`proves_with`): the suite gate, then the card's own test
    for the two others."""
    return [suite_gate(list(getattr(found, "gates", []) or [])), OWN_TEST, OWN_TEST]


def pointer(found, *, day: str, language: str | None = None) -> str:
    """The one file the code repository keeps where its records were — the card gives its words."""
    from beeverforge.onboarding.move_records import MOVED_FROM

    said = _said(language)
    lines = [said["p_title"], "",
             said["p_body"].format(context_repo=found.context_repo, folder_to=found.folder_to,
                                   day=day, project=found.project, moved_from=MOVED_FROM), "",
             said["p_header"], "|---|---|"]
    lines += [f"| {m.title.replace('|', '/')} | `{found.context_repo}`: `{m.dest}` |"
              for m in found.moves]
    lines += ["", said["p_new"]]
    return "\n".join(lines) + "\n"


def _bounded(items: list[str], said: dict[str, str]) -> list[str]:
    shown = [f"  - `{p}`" for p in items[:NAMED_MAX]]
    if len(items) > NAMED_MAX:
        shown.append(f"  - {said['more'].format(n=len(items) - NAMED_MAX)}")
    return shown


def _what_it_opens(opened: list[str], said: dict[str, str]) -> str:
    named = ", ".join(f"`{p}`" for p in opened[:OPENS_NAMED])
    more = len(opened) - OPENS_NAMED
    return named + (f", {said['more'].format(n=more)}" if more > 0 else "")


def _citing(found, said: dict[str, str]) -> list[str]:
    citing = found.citing
    if not citing.total:
        return [said["citing_none"]]
    out = [said["citing"].format(n=citing.total), ""]
    if citing.opens:
        out.append(f"- {said['opens'].format(n=len(citing.opens))}")
        out += [f"  - {said['opens_item'].format(path=p, what=_what_it_opens(o, said))}"
                for p, o in citing.opens[:NAMED_MAX]]
        if len(citing.opens) > NAMED_MAX:
            out.append(f"  - {said['more'].format(n=len(citing.opens) - NAMED_MAX)}")
    for group in ("tests", "source", "documents", "configuration"):
        items = getattr(citing, group)
        if items:
            out.append(f"- {said[group].format(n=len(items))}")
            out += _bounded(items, said)
    return out


def _left(found, said: dict[str, str]) -> list[str]:
    """What the glob names that is not a record, and stays — so the builder removes none of it."""
    left = list(getattr(found, "left", []) or [])
    if not left:
        return []
    return [said["left"].format(n=len(left)), "",
            *(f"- `{path}` — {why}" for path, why in left[:NAMED_MAX]), ""]


def body(found, *, context_commit: str, language: str | None = None) -> str:
    """The card, as the tracker keeps it: its front matter (what it delivers, that it waits for
    nothing — decided by the Tech Lead — and one proof per criterion), then its sections in
    `language`. The decision about what it waits for, and the pointer's date, are stamped now."""
    from beeverforge.contracts.ticket import DECIDED_AT, DECIDED_BY, TECH_LEAD

    said = _said(language)
    now = datetime.now(UTC)
    at, day = now.strftime("%Y-%m-%dT%H:%M:%SZ"), now.date().isoformat()
    folder_from = found.folder_from or PurePosixPath(found.pointer).parent.as_posix()
    keys = {"context_repo": found.context_repo, "folder_to": found.folder_to,
            "folder_from": folder_from, "manifest": found.manifest_path,
            "project": found.project, "commit": context_commit[:12], "n": len(found.moves)}
    front = ["---", 'deliverable: "code"', 'delivers: "code"', "depends_on: []",
             f"{DECIDED_BY}: {json.dumps(TECH_LEAD)}", f"{DECIDED_AT}: {json.dumps(at)}",
             f"proves_with: {json.dumps(proves_with(found))}", "---"]
    manifest = (said["manifest"].format(glob=found.glob, **keys) if found.manifest_after
                else said["manifest_by_hand"].format(why=found.manifest_unedited or "?", **keys))
    parts = [*front,
             f"## {said['objective_head']}", "", said["objective"].format(**keys), "",
             f"## {said['context_head']}", "", said["filed_for"].format(**keys), "",
             said["to_remove"].format(**keys), "", "```text",
             *(m.source for m in found.moves), "```", "",
             said["pointer"].format(pointer=found.pointer), "", "```markdown",
             pointer(found, day=day, language=language).rstrip("\n"), "```", "",
             manifest, "",
             *_left(found, said),
             *_citing(found, said), "",
             said["check"].format(**keys), "",
             f"## {said['criteria_head']}", "",
             f"- [ ] {said['c_suite']}",
             f"- [ ] {said['c_refs']}",
             f"- [ ] {said['c_pointer'].format(**keys)}", "",
             f"## {said['out_head']}", "",
             f"- {said['out'].format(**keys)}", ""]
    return "\n".join(parts)


# ── filing it ──────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Filed:
    """What filing the card came to: `ok`, its ref and address, whether it was filed already
    (`existed`), and one sentence — why it was not filed, or what of the filing did not land."""

    ok: bool
    ref: str = ""
    url: str = ""
    existed: bool = False
    detail: str = ""


def existing(tracker) -> str:
    """The ref of the OPEN card a run filed already — by its title, in any language it is written
    in — or `""` when there is none. RAISES when the tracker cannot be asked: the lookup is the gate
    in front of a create, and "could not look" read as "none" files the card twice."""
    for wanted in titles():
        ref = tracker.find_ticket(title=wanted)
        if ref:
            return str(ref)
    return ""


def url_of(tracker, ref: str) -> str:
    """The card's address, `""` when the tracker cannot say it — a card with no address is still
    filed, and that is said in the log."""
    try:
        return str(tracker.ticket_url(ref) or "")
    except Exception as exc:  # noqa: BLE001 — a card with no address is still a card
        log.info("BEEVERFORGE_RECORDS_CARD_NO_ADDRESS card=%s — the tracker filed it and could "
                 "not say its address (%s)", ref, str(exc)[:120])
        return ""


def held(tracker, board) -> str:
    """Why a card filed now must NOT be created — a card born in the pickup column would be built
    with nobody queueing it (ADR-0019 §5), and a board that cannot say holds it too — or `""`. The
    one decision every writer that creates a card asks (`board.base.intake_held`)."""
    from beeverforge.adapters.board.base import intake_held

    born = intake_held(tracker, board)
    if born is None:
        return ""
    if born.queued:
        return (f"a new card on this board is born in {born.column!r}, the column the factory "
                f"picks work up from, so it would be built with nobody queueing it")
    return "the board could not be read to see where a new card is born"


def file(project, found, *, context_commit: str, tracker, board) -> Filed:
    """THE CODE REPOSITORY'S HALF: ONE card in `project`, the Tech Lead's, through its door. A card
    filed already (`existing`) is named and nothing is filed. NEVER RAISES: what did not happen is
    the answer's sentence and a classed log line."""
    name = str(getattr(project, "name", "") or "")
    language = getattr(project, "language", None)
    try:
        ref = existing(tracker)
    except Exception as exc:  # noqa: BLE001 — "could not look" is never "there is none"
        log.warning("BEEVERFORGE_RECORDS_CARD_UNREAD project=%s (%s) — nothing was filed", name,
                    str(exc)[:160])
        return Filed(ok=False, detail=f"the tracker could not say whether the card is filed "
                                      f"already ({str(exc)[:160]}) — none was filed")
    if ref:
        return _made_whole(project, found, ref, context_commit=context_commit, tracker=tracker,
                           board=board)
    why = held(tracker, board)
    if why:
        log.warning("BEEVERFORGE_RECORDS_CARD_HELD project=%s — %s", name, why)
        return Filed(ok=False, detail=f"the card could not be filed: {why}")
    try:
        ref = str(tracker.create_ticket(
            title=title(language),
            body=body(found, context_commit=context_commit, language=language)))
    except Exception as exc:  # noqa: BLE001 — a tracker that refused is the answer, said
        log.warning("BEEVERFORGE_RECORDS_CARD_NOT_FILED project=%s (%s)", name, str(exc)[:160])
        return Filed(ok=False, detail=f"the card could not be filed ({str(exc)[:200]})")
    # A WRITE OF THE RUNNING TURN'S, when there is one (#1016): the card created. Its placement
    # goes through the card door, which counts what it moves
    from beeverforge.product import stop

    stop.wrote()
    detail = _placed(project, ref, tracker=tracker, board=board)
    log.info("BEEVERFORGE_RECORDS_CARD_FILED project=%s card=%s", name, ref)
    return Filed(ok=True, ref=ref, url=url_of(tracker, ref), detail=detail)


def _placed(project, ref: str, *, tracker, board) -> str:
    """THROUGH ITS DOOR (ADR-0055): `filed`, placed in the backlog — by the board's own name for
    it — and recorded like every other change of a card. `""`, or the sentence of what of the
    placement did not land (said in the log too): the card exists, and a person places it."""
    from beeverforge.adapters.board.base import stage_column
    from beeverforge.contracts.ticket import TECH_LEAD
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.lifecycle.table import State

    name = str(getattr(project, "name", "") or "")
    key = State.BACKLOG.value
    column = stage_column(board, key) if board is not None else ""
    placed, said = True, ""
    try:
        moved = transition(project, ref, CardEvent.FILED, by=TECH_LEAD,
                           why=f"records move {name}: the code repository's half",
                           facts={"column": key if board is not None else "",
                                  "column_name": column},
                           tracker=tracker, board=board, columns={})
        if moved.refused or (board is not None
                             and not moved.outcome("place").startswith("placed")):
            placed, said = False, moved.refused or moved.outcome("place") or "not placed"
    except Exception as exc:  # noqa: BLE001 — the card exists; its placement is repairable
        placed, said = False, str(exc)[:160]
    if placed:
        return ""
    log.warning("BEEVERFORGE_RECORDS_CARD_NOT_PLACED project=%s card=%s column=%s (%s) — the card "
                "exists and no queue sees it until a person places it", name, ref, column, said)
    return f"it is filed and was not placed in {column or 'the backlog'} ({said}) — place it there"


def is_whole(ticket) -> bool:
    """Whether `ticket` carries the card's words: it says it delivers code, and its three criteria
    each with a proof declared (`proves_with`). A card created whose words were not written — the
    tracker made it, then failed — is not."""
    raw = str(getattr(ticket, "raw", "") or "")
    return (str(getattr(ticket, "delivers", "") or "") == "code"
            and len(getattr(ticket, "acceptance_criteria", None) or ()) == 3
            and re.search(r"(?m)^proves_with:", raw) is not None)


def _made_whole(project, found, ref: str, *, context_commit: str, tracker, board) -> Filed:
    """THE CARD A RUN FILED ALREADY, named — and, when its words are not the card's (the tracker
    created it and then failed), written whole through its door (`edited`) and placed (`filed`):
    a re-run converges on ONE card, whole, never a second one nor one left as it was."""
    from beeverforge.contracts.ticket import TECH_LEAD
    from beeverforge.lifecycle import CardEvent, transition

    name = str(getattr(project, "name", "") or "")
    language = getattr(project, "language", None)
    url = url_of(tracker, ref)
    try:
        if is_whole(tracker.get_ticket(ref)):
            return Filed(ok=True, ref=ref, url=url, existed=True)
    except Exception as exc:  # noqa: BLE001 — "could not read it" is never "it is whole"
        log.warning("BEEVERFORGE_RECORDS_CARD_UNREAD project=%s card=%s (%s)", name, ref,
                    str(exc)[:160])
        return Filed(ok=False, ref=ref, url=url, existed=True, detail=(
            f"card {ref} is filed and could not be read to see whether its words are whole "
            f"({str(exc)[:160]})"))
    words = body(found, context_commit=context_commit, language=language)
    lost: list[str] = []

    def act():
        try:
            tracker.update_body(ref, words)
        except Exception as exc:  # noqa: BLE001 — the door answers it, nothing is recorded
            lost.append(str(exc)[:160])
            return "not written"
        return None

    try:
        moved = transition(project, ref, CardEvent.EDITED, by=TECH_LEAD, act=act,
                           tracker=tracker, facts={"note": _said(language)["rewritten"]})
        if moved.refused or moved.answer is not None:
            lost.append(moved.refused or "the door did not write it")
    except Exception as exc:  # noqa: BLE001 — said below
        lost.append(str(exc)[:160])
    if lost:
        log.warning("BEEVERFORGE_RECORDS_CARD_NOT_WRITTEN project=%s card=%s (%s)", name, ref,
                    lost[0])
        return Filed(ok=False, ref=ref, url=url, existed=True, detail=(
            f"card {ref} is filed and its words could not be written ({lost[0]})"))
    placed = _placed(project, ref, tracker=tracker, board=board)
    log.warning("BEEVERFORGE_RECORDS_CARD_REWRITTEN project=%s card=%s — its words were not the "
                "card's, and were written again", name, ref)
    return Filed(ok=True, ref=ref, url=url, existed=True,
                 detail="; ".join(x for x in (_said(language)["rewritten"], placed) if x))


__all__ = ["OWN_TEST", "Filed", "body", "existing", "file", "held", "is_whole", "pointer",
           "proves_with", "suite_gate", "title", "titles"]
