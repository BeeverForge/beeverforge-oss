"""Whatever the roles cite carries its link (T4).

SEEN ON A DEPLOYMENT: the product owner role cited a design record by number, and the person could
not find it. A name a person cannot open is a dead end in the middle of an answer.

A CARD, A REQUIREMENT OR A DESIGN RECORD THE ROLE NAMES IN A REPLY CARRIES ITS LINK, the panel's
own page. A pull request and a run carry none: they are not the panel's to open, and the number of
one is another namespace than the board's (`PR #22` is no card). `linked` rewrites the role's own
answer as the panel is served it (`served`): `#12` becomes `[#12](<the card's page>)`, `REQ-0007`
the requirement's page, `ADR-0037` the record's page in Documents (only a record the project
holds — a number nobody can open is left as written), and a bare address already is a link.
Text already inside a link, or inside code, is never touched, and a `#N` that is not a card is
left as written:
one that follows `PR`, `pull request`, `run`, `build`, `pipeline`, `job`, `nº` or `number`; a colour
(`#123456` after "colour", "cor", "fundo"); a rank (`#1 priority`).

THE PANEL'S PAGES are named here and nowhere else (`page`), so a page that moves changes one line;
a document's is the Documents page with it open (`/p/<project>/product/documents?d=<id>`), which
`delivery.document_link` names too.
"""

from __future__ import annotations

import logging
import re
from pathlib import PurePosixPath
from urllib.parse import quote

log = logging.getLogger("beeverforge.product.links")

#: A ref of the tracker's own numbers, as the role writes one: `#12`, never `owner/repo#12`.
_CARD = re.compile(r"(?<![\w/\[#])#(\d{1,9})\b(?!\]\()")
_REQUIREMENT = re.compile(r"(?<![\w\[/-])REQ-(\d{1,6})\b(?!\]\()")
_RECORD = re.compile(r"(?<![\w\[/-])ADR-?(\d{1,5})\b(?!\]\()", re.IGNORECASE)
#: What is never rewritten: a fenced block (backticks or tildes, one that is never closed running to
#: the end), a code span of any run of backticks (``` `` `x` `` ```), a markdown link whole, a URL.
_KEEP = re.compile(r"```.*?```|```.*\Z|~~~.*?~~~|~~~.*\Z|``[^\n]*?``|`[^`\n]*`"
                   r"|\[\[[^\n]*?\]\]|\[[^\]\n]*\]\([^)\n]*\)|https?://\S+", re.DOTALL)
#: WHAT BEFORE A `#N` SAYS IT IS NOT A CARD: another namespace's number (a pull request and a run
#: are numbered by the forge, and on Azure DevOps apart from the work items), "number", the
#: Portuguese "nº", and the word of a colour. Whole words, in English, Brazilian and European
#: Portuguese.
_NOT_A_CARD_AFTER = re.compile(
    r"(?:\b(?:pr|mr|pull\s+requests?|merge\s+requests?|runs?|builds?|pipelines?|jobs?|numbers?"
    r"|n[úu]meros?|colou?rs?|cor|hex|fundo|background)|n\.?[ºo°]\.?)\s*(?:is|é|:|=|of|de)?\s*$",
    re.IGNORECASE)
#: …AND WHAT AFTER IT SAYS IT IS A RANK: "the #1 priority", "o #1 motivo".
_A_RANK = re.compile(r"\s+(?:priority|prioridade|place|lugar|rank|posi[çc][ãa]o|position|spot"
                     r"|choice|escolha|reason|raz[ãa]o|motivo|seller|fan)\b", re.IGNORECASE)


def _base() -> str:
    from beeverforge.adapters.tracker.local import panel_url

    return panel_url()


def page(project: str, kind: str, ref: str) -> str:
    """The panel's page of one thing — `card`, `requirement`, `document` — or `""`."""
    name = quote(str(project or ""), safe="")
    ref = quote(str(ref or "").lstrip("#"), safe="")
    if not name or not ref:
        return ""
    where = {"card": f"/p/{name}/card/{ref}",
             "requirement": f"/p/{name}/product/requirements/{ref}",
             "document": f"/p/{name}/product/documents?d={ref}"}.get(kind, "")
    return f"{_base()}{where}" if where else ""


def linked(text: str, project: str, *, records: dict[int, str] | None = None) -> str:
    """`text` with every card, requirement and design record it names carrying its link — see the
    module. `records` maps a design record's number to its id in Documents; a record that is not
    in it is left as written. PURE but for the panel's address."""
    if not text or not project:
        return text or ""
    records = records or {}

    def card(m: re.Match) -> str:
        if (_NOT_A_CARD_AFTER.search(m.string[:m.start()])
                or _A_RANK.match(m.string, m.end())):
            return m.group(0)  # a pull request, a run, a colour, a rank: not a card
        return f"[#{m.group(1)}]({page(project, 'card', m.group(1))})"

    def requirement(m: re.Match) -> str:
        return f"[{m.group(0)}]({page(project, 'requirement', str(int(m.group(1))))})"

    def record(m: re.Match) -> str:
        ident = records.get(int(m.group(1)))
        return f"[{m.group(0)}]({page(project, 'document', ident)})" if ident else m.group(0)

    out, at = [], 0
    for kept in _KEEP.finditer(text):
        out.append(_rewrite(text[at:kept.start()], card, requirement, record))
        out.append(kept.group(0))
        at = kept.end()
    out.append(_rewrite(text[at:], card, requirement, record))
    return "".join(out)


def _rewrite(chunk: str, card, requirement, record) -> str:
    return _RECORD.sub(record, _REQUIREMENT.sub(requirement, _CARD.sub(card, chunk)))


def records_of(project) -> dict[int, str]:
    """`{number: id in Documents}` of every design record the product holds — in its context
    repository's records folder (T7), and an unmoved project's in its code repository
    (`design_records.listed`) — for `linked`. What could not be read is said in the log, and the
    numbers it holds are left as written."""
    from beeverforge.product import design_records, documents_view, records

    out: dict[int, str] = {}
    try:
        folder = documents_view._records_dir(project)
        for path in (documents_view._store(project).index().get("paths") or {}):
            if design_records.kind_in_context(path, folder) == design_records.RECORD:
                number = records.number_of(PurePosixPath(path).name)
                if number is not None:
                    out.setdefault(number, documents_view.doc_id(path))
    except Exception as exc:  # noqa: BLE001 — a number nobody can open is left as written
        log.info("BEEVERFORGE_LINKS_RECORDS_UNREAD the design records of %s could not be read for "
                 "their links (%s)",
                 getattr(project, "name", "?"), str(exc)[:120])
    rows, _gaps = design_records.listed(project)
    for row in rows:
        number = records.number_of(row.get("file", ""))
        if number is not None:
            out.setdefault(number, row["id"])
    return out


def names_a_record(text: str) -> bool:
    """Whether `text` names a design record by number (`ADR-0037`)."""
    return bool(_RECORD.search(text or ""))


_LINKED = re.compile(r"\[([^\]\n]+)\]\(([^)\n]*)\)")


def plain(text: str) -> str:
    """`text` with every link `linked` wrote read back as its label alone — what a reader that
    shows no links (a log line, a comparison) reads."""
    return _LINKED.sub(lambda m: m.group(1), text or "")


def served(text: str, project) -> str:
    """`text` as the PANEL is served it: every card, requirement and design record named carrying
    the link to its page (`linked`). THE ANSWER IS NEVER STORED LINKED: the transcript, the model's
    history and the platform's parsers read the plain words, and only the panel's own frames and
    history read (`api/product_chat.py`) call this — another channel gets the plain words. The
    records are read only when one is named. NEVER RAISES: unlinked words are still the words."""
    name = str(getattr(project, "name", project) or "")
    if not text or not name:
        return text or ""
    try:
        records = {}
        if names_a_record(text):
            from beeverforge.registry import ProjectRegistry

            whole = project if getattr(project, "product", None) is not None else \
                ProjectRegistry().get(name)
            records = records_of(whole)
        return linked(text, name, records=records)
    except Exception as exc:  # noqa: BLE001 — the words are served as they are
        log.info("BEEVERFORGE_LINKS_NOT_WRITTEN [%s] the links of a served answer could not be "
                 "written (%s)", name,
                 str(exc)[:120])
        return text
