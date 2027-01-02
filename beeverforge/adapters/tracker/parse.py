"""Parse a ticket's board body into the Ticket contract.

Convention (shared across projects — strong convention on the human/agent interface,
ADR-0001): optional YAML front-matter (depends_on, base_branch, relevant_docs)
followed by markdown sections: `## Objective`, `## Context`, `## Acceptance criteria`
(a bullet list), `## In scope`, `## Out of scope`. The LEVEL is part of the convention: only `## `
opens a section, and `headings_at_another_level` is how a refusal names one that did not (#98).
One more is written by the platform itself: a
card the pre-flight sizer split from a parent carries `## From the parent card (#N)`, the parent's
other sections as its author wrote them, demoted to `### ` (#624; `carried_sections` reads them
off the parent, `Ticket.from_parent` holds them on the child).

THE CONVENTION IS ON THE MEANING, NOT ON THE SPELLING. The section names used to be matched as
literal lowercased English, so a ticket whose author wrote `## Critérios de aceite` parsed as a
ticket with no acceptance criteria — and the platform then told them their ticket was incomplete.
That happened on the first real ticket of the first open-source deployment, in the language its
users write in. `## AC`, `## Definition of Done` and `## Acceptance criteria:` failed the same way
in English, against templates clients already have.

So a heading is matched by what it MEANS: case, accents, bold markers and trailing colons are
noise, and each canonical section has an alias table covering both languages. This is C-14 (#46)
— *the client's vocabulary belongs to the client* — applied to the ticket body rather than to the
board columns, and the body half is the more urgent one: a mis-named column is visible to whoever
is looking at the board, while a mis-named heading deletes the acceptance criteria in silence.

WHAT THE TABLE CANNOT DO is anticipate every client's template, so `section_names()` exists beside
it: whatever fails to match must be able to SAY what it saw. A refusal that lists the headings it
found is a thirty-second fix; "no acceptance criteria" about a ticket full of them is an argument
with the machine.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

import yaml

from beeverforge.contracts import AcceptanceCriterion, Ticket
from beeverforge.contracts.criteria import is_a_heading
from beeverforge.contracts.refs import card_named, project_keys
from beeverforge.contracts.ticket import EARLIER_TEXT, WAITS_UNREAD
from beeverforge.contracts.waiting import title_in
from beeverforge.util import yaml_io
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.tracker.parse")

#: THE FENCES THAT DO NOT READ, so that one is parsed once and said once for each card that carries
#: it: a board is read every few seconds, by every reader. `("", mark)` holds why the text does not
#: read; `(card, mark)` that the log has named it for that card.
_UNREAD: BoundedDict[tuple[str, str], str] = BoundedDict(4096)

#: canonical section -> the spellings that mean it, already normalised (see `_normalise`).
#:
#: Deliberately conservative. Generic words that appear in templates for other reasons — an
#: unqualified "notes", "details", "summary" — are left out: capturing the wrong block is worse
#: than not capturing it, because the fallback (the ticket title as the objective) is honest while
#: a wrong capture is confidently wrong.
_ALIASES: dict[str, tuple[str, ...]] = {
    "objective": (
        "objective", "objectives", "goal", "goals", "what i want",
        "objetivo", "objetivos", "o que quero", "meta",
    ),
    "context": (
        "context", "background", "why",
        "contexto", "cenario", "por que", "porque",
    ),
    "acceptance criteria": (
        "acceptance criteria", "acceptance criterion", "acceptance", "criteria",
        "success criteria", "definition of done", "done when", "dod", "ac",
        "criterios", "criterios de aceite", "criterio de aceite",
        "criterios de aceitacao", "criterio de aceitacao",
        "criterios de sucesso", "aceite", "quando esta pronto",
    ),
    "how to build it": (
        "how to build it", "how to build", "build steps", "how it is built",
        "como construir", "como construir isso", "como construir o cartao",
    ),
    "in scope": (
        "in scope", "scope",
        "escopo", "no escopo", "dentro do escopo",
    ),
    "out of scope": (
        "out of scope", "out-of-scope", "non goals", "non-goals",
        "fora do escopo", "nao escopo", "fora de escopo",
    ),
}

_CANONICAL: dict[str, str] = {
    alias: canonical for canonical, aliases in _ALIASES.items() for alias in aliases
}


def _normalise(heading: str) -> str:
    """A heading reduced to what it MEANS: lowercase, unaccented, unadorned.

    `**Critérios de Aceite:**`, `CRITERIOS DE ACEITE` and `critérios de aceite` are one heading.
    Accents go because people write the same word both ways in the same repository, and a client
    should never lose their acceptance criteria to a missing tilde."""
    text = heading.strip()
    for _ in range(3):  # `**heading:**` needs markers, then the colon, then markers again
        text = text.strip("#*_`~ ").rstrip(":").strip()
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(stripped.lower().split())


def _keys_of(fence: str) -> tuple[dict | None, str, str]:
    """`(the keys, "", "")` of a fence's text, or `(None, why it does not read, its mark)`, with
    nothing said: `_split_front_matter` says it."""
    mark = hashlib.sha256(fence.encode("utf-8", "surrogatepass")).hexdigest()
    why = _UNREAD.get(("", mark))
    if why is None:
        try:
            fm = yaml_io.load(fence) or {}
        except yaml.YAMLError as exc:
            why = str(exc).splitlines()[0][:160]
        else:
            return (fm if isinstance(fm, dict) else {}), "", ""
    return None, why, mark


def _say_unread(fence: str, why: str, mark: str, card: str) -> None:
    """The log's line for a fence that does not read: once for a card and the text of its fence, and
    once for a text read with no card in hand."""
    if (card, mark) in _UNREAD:
        return
    _UNREAD["", mark] = why
    _UNREAD[card, mark] = why
    first = next((ln for ln in fence.splitlines() if ln.strip()), "")
    log.warning("the front matter of %s does not parse as YAML (first line %r): reading the whole "
                "body as markdown, with none of the fence's keys set — %s", card or "a ticket",
                first[:120], why)


def _split_front_matter(body: str, card: str = "") -> tuple[dict, str]:
    """The YAML fence a body may open with, and the markdown after it.

    A FENCE THAT DOES NOT PARSE IS BODY TEXT, NOT A DEAD TRACKER. `yaml.safe_load` raises on
    `requester: @octocat` — `@` cannot start a token — and this function is the single door of
    `get_ticket` on GitHub, Jira and Azure Boards: an unguarded load meant that one card a person
    edited by hand took every read of it down with a `ScannerError`, from `scan_todo` to the
    breakdown (found by the slice-2 design critique, 2026-09-06, verified in-tree). The keys are
    optional (`depends_on`, `base_branch`, `relevant_docs`), so the honest reading of a fence that
    cannot be read is: none of them were set, and the whole body is markdown. The warning names the
    fence's FIRST LINE and nothing more — the body is the client's, and a log is not the place to
    copy it. `card` names the card in it, for a caller that has one."""
    body = body.replace("\r\n", "\n").replace("\r", "\n")     # a CRLF body keeps its front matter
    if body.startswith("---"):
        parts = body.split("---", 2)
        if len(parts) == 3:
            fm, why, mark = _keys_of(parts[1])
            if fm is None:
                _say_unread(parts[1], why, mark, card)
                return {}, body
            return fm, parts[2]
    return {}, body


def _sections(md: str) -> list[tuple[str, str, str]]:
    """`(heading as written, heading normalised, body)` for each `## ` section, in order."""
    out: list[tuple[str, str, str]] = []
    heading: str | None = None
    buf: list[str] = []
    for line in md.splitlines():
        if line.startswith("## "):
            if heading is not None:
                out.append((heading, _normalise(heading), "\n".join(buf).strip()))
            heading, buf = line[3:].strip(), []
        elif heading is not None:
            buf.append(line)
    if heading is not None:
        out.append((heading, _normalise(heading), "\n".join(buf).strip()))
    return out


#: THE ONE SPELLING of the heading a split child's carried block sits under (#624), written by
#: `activities._child_body` and read back by `parse_ticket_body`. The writer appends `(#N)`, so the
#: reader matches the normalised heading by its START — the alias table is exact-match.
FROM_THE_PARENT = "From the parent card"

#: The two sections the sizer REWRITES for each child, by canonical key. The parent's would sit
#: beside the child's own, and a reader could not tell which one the card promises.
_REWRITTEN_BY_THE_SIZER = ("objective", "acceptance criteria")


def _lines_before_the_first_heading(md: str) -> list[str]:
    """The lines a body holds above its first `## ` heading — its preamble."""
    preamble: list[str] = []
    for line in md.splitlines():
        if line.startswith("## "):
            break
        preamble.append(line)
    return preamble


def carried_sections(body: str) -> tuple[str, list[tuple[str, str]]]:
    """What a split child carries of its parent's `body` (#624): the preamble above the first
    heading (front matter stripped), and `(heading as written, text)` for every `## ` section the
    sizer did not rewrite, in order.

    BY MEANING, NOT BY SPELLING: `## Critérios de aceite` and `## AC` are the criteria and are left
    out; `## Escopo` is a scope and is carried. Everything else a person wrote — `## Context`,
    `## Housekeeping`, the factory template's `## What was asked` — is carried whether or not the
    parser has a name for it, because the parent is closed and the child is all anybody reads.

    A BUILD STEP WRITTEN AMONG THE CRITERIA IS CARRIED TOO, under `## How to build it`:
    it is no criterion, so the sizer rewrites it for no child."""
    from beeverforge.contracts.criteria import is_a_build_step

    _fm, md = _split_front_matter(body or "")
    preamble = _lines_before_the_first_heading(md)
    kept = [(written, text) for written, norm, text in _sections(md)
            if _CANONICAL.get(norm, norm) not in _REWRITTEN_BY_THE_SIZER]
    lifted = "\n".join(f"- {line}" for line in _criteria_items(
        _split_sections(md).get("acceptance criteria", "")) if is_a_build_step(line))
    if lifted:
        at = next((i for i, (written, _text) in enumerate(kept)
                   if _CANONICAL.get(_normalise(written)) == "how to build it"), None)
        if at is None:
            kept.append(("How to build it", lifted))
        else:
            kept[at] = (kept[at][0], f"{kept[at][1].rstrip()}\n{lifted}".lstrip())
    return "\n".join(preamble).strip(), kept


def front_matter_of(body: str) -> dict:
    """The keys of the YAML fence `body` opens with (#62), as written; `{}` when it has none or
    it does not parse. What a split child inherits, so `parse_ticket_body` reads the same
    `base_branch`, `belongs_to`, `depends_on` and `relevant_docs` from it as from its parent."""
    fm, _md = _split_front_matter(body or "")
    return fm


#: The key a card names its repository with.
_HOME_KEY = "belongs_to"


@lru_cache(maxsize=2048)
def _repository_in(fence: str) -> str | None:
    """The repository a fence names, `""` for none; None for a fence that does not read."""
    fm = _keys_of(fence)[0]
    return None if fm is None else str(fm.get(_HOME_KEY) or "").strip()


def repository_named(body: str, card: str = "") -> str:
    """The repository a card's own front matter says its change belongs to, or `""`.

    A WHOLE BOARD IS ASKED THIS AT EVERY READ, so a fence that does not hold the word is not
    parsed, and one that does is parsed once for its text."""
    if not body.startswith("---"):
        return ""
    parts = body.split("---", 2)
    if len(parts) != 3 or _HOME_KEY not in parts[1]:
        return ""
    named = _repository_in(parts[1])
    if named is None:
        _split_front_matter(body, card)          # says it, once for the card
    return named or ""


def with_repository(body: str, repo: str) -> str:
    """`body` with its front matter naming `repo`, and every other byte of it as it was. A body with
    no front matter, or with one that does not read, gains one above it: what a person wrote
    stays whole."""
    line = f"{_HOME_KEY}: {json.dumps(repo, ensure_ascii=False)}"
    nl = "\r\n" if "\r\n" in body else "\n"
    parts = body.split("---", 2) if body.startswith("---") else []
    had = _keys_of(parts[1])[0] if len(parts) == 3 else None
    if had:
        fence = f"{nl}{line}{parts[1]}"
        if _keys_of(fence)[0] != {**had, _HOME_KEY: repo}:
            # the key is there with nothing in it, or the keys are not one to a line
            fence = "\n" + yaml_io.dump({**had, _HOME_KEY: repo}, default_flow_style=False,
                                        sort_keys=False, allow_unicode=True)
        return f"---{fence}---{parts[2]}"
    return f"---{nl}{line}{nl}---" + (body if body.startswith(("\n", "\r\n")) else nl + body)


def without_repository(body: str) -> str:
    """`body` with no repository named in its front matter, every other byte as it was; a front
    matter that held nothing else goes with it."""
    parts = body.split("---", 2) if body.startswith("---") else []
    had = _keys_of(parts[1])[0] if len(parts) == 3 else None
    if not had or _HOME_KEY not in had:
        return body
    kept = {key: value for key, value in had.items() if key != _HOME_KEY}
    if not kept:
        return parts[2].lstrip("\r\n")
    fence = "".join(line for line in parts[1].splitlines(keepends=True)
                    if not line.startswith(f"{_HOME_KEY}:"))
    if _keys_of(fence)[0] != kept:
        fence = "\n" + yaml_io.dump(kept, default_flow_style=False, sort_keys=False,
                                    allow_unicode=True)
    return f"---{fence}---{parts[2]}"


def section_names(body: str) -> list[str]:
    """The headings a ticket actually carries, AS WRITTEN, in order.

    As written and not normalised, because the reader of the resulting message has to find these
    headings in their own ticket — showing them `criterios de aceite` when they typed
    `Critérios de Aceite` would send them looking for a line that is not there."""
    _fm, md = _split_front_matter(body)
    return [written for written, _norm, _text in _sections(md)]


def heading_read_as(body: str, section: str) -> str:
    """The heading, as written, of the section `parse_ticket_body` reads as `section` (a canonical
    name of `_ALIASES`) — the FIRST of its names on the card, as `_split_sections` takes it; `""`
    when the card has none. For a writer that must rewrite what the builder reads and no other."""
    _fm, md = _split_front_matter(body or "")
    return next((written for written, norm, _text in _sections(md)
                 if _CANONICAL.get(norm, norm) == section), "")


def sections_read_as(body: str) -> list[tuple[str, str, str]]:
    """`(canonical name, heading as written, text)` of every section of `body` under a name this
    parser knows, in the card's order. The first of a name fills the field; the brief carries the
    others as they are (`unnamed_text`)."""
    _fm, md = _split_front_matter(body or "")
    return [(_CANONICAL[norm], written, text.strip()) for written, norm, text in _sections(md)
            if norm in _CANONICAL]
#: A heading at any level but the one that opens a section (`_sections`).
_OTHER_LEVEL = re.compile(r"(?:#|#{3,6})[ \t]+\S")
#: A code fence's marker and what follows it on its line, at any indent (a fence under a bullet is
#: indented).
_FENCE = re.compile(r"\s*(`{3,}|~{3,})(.*)$")


def code_lines(lines: list[str]) -> list[bool]:
    """For each line, whether it belongs to a code fence, the two marker lines included.

    As CommonMark closes one: on a line of the opener's character, at least as long, with nothing
    after it; a fence never closed runs to the end. A line that opens and closes backticks on
    itself is a code span, not a fence."""
    out: list[bool] = []
    opener = ""
    for line in lines:
        inside = bool(opener)
        found = _FENCE.match(line)
        if found:
            marker, rest = found.groups()
            if not opener:
                if marker[0] == "~" or "`" not in rest:
                    opener, inside = marker, True
            elif marker[0] == opener[0] and len(marker) >= len(opener) and not rest.strip():
                opener = ""
        out.append(inside)
    return out


def headings_at_another_level(body: str) -> list[str]:
    """The headings of `body` that open no section because they are not `## ` (#98) — as written,
    with their marks, in order.

    THE LEVEL STAYS STRICT, AND THE REFUSAL NAMES WHAT IT SKIPPED. Reading any level as a section
    would open the sections a split child carries from its parent, which are demoted to `### ` for
    exactly that reason (`FROM_THE_PARENT`). But an author who picked Heading 3 in Jira's editor
    was told the card had "no sections at all"."""
    lines = _split_front_matter(body or "")[1].splitlines()
    return [line.strip() for line, code in zip(lines, code_lines(lines), strict=True)
            if not code and _OTHER_LEVEL.match(line)]


def names_the_criteria(heading: str) -> bool:
    """Whether a heading, at whatever level it was written, means the acceptance criteria."""
    return _CANONICAL.get(_normalise(heading)) == "acceptance criteria"


def _split_sections(md: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    for _written, norm, text in _sections(md):
        # An unrecognised heading keeps its own normalised name rather than being dropped, so a
        # future reader of this dict can see it was there. FIRST occurrence wins: a template that
        # repeats a heading is more likely to be describing than redefining.
        sections.setdefault(_CANONICAL.get(norm, norm), text)
    return sections


#: What starts a block of its own, and so is NOT the tail of the list item above it: an ATX
#: heading, a code fence, a thematic break (or a setext underline), a quotation, a bullet in any
#: of Markdown's three markers, a numbered list, a table row, an HTML block. It is CommonMark's
#: list of what may interrupt a paragraph, which is exactly the list of what a lazy continuation
#: line may not be. A numbered list interrupts only from `1` — `2.` under a paragraph is text.
_STARTS_A_BLOCK = re.compile(
    r"#{1,6}(\s|$)|```|~~~|([-*_])(\s*\2){2,}\s*$|=+\s*$|>|[-*+](\s|$)|1[.)](\s|$)|\||<[A-Za-z/!?]")


def _continues_the_item(line: str) -> bool:
    """Whether `line`, directly under a list item's line, is that item's tail. ONE RULE, for the
    scope lists and the criteria alike (#139, #163).

    WHAT THE CARD SHOWS INSIDE THE BULLET IS WHAT THE FACTORY READS. #139 joined a wrapped line
    only when it was INDENTED, and called that "as Markdown reads it". Markdown reads more: a
    non-blank line directly under a list item continues it with or without the indent (CommonMark's
    lazy continuation), and every renderer a card is shown in draws it inside the bullet. So

        - the file is created
        and never executed

    was displayed as one criterion and read as `the file is created` — the same silent truncation
    #139 is named for, in the shape a person typing into the card form's plain textarea produces.

    THE RENDERER'S RULE, AS FAR AS THE RENDERER GOES AND NO FURTHER. A line that starts a block of
    its own is not a tail (`_STARTS_A_BLOCK`), and the CALLER ends the item at a blank line — so a
    paragraph separated from the list is never swallowed. A paragraph GLUED under a list, with no
    blank line between them, is read into the last item. That is the price, and it is the honest
    one: the renderer puts that sentence inside the bullet too, so the person looking at the card
    sees it there. Showing one thing and reading another is the defect; this reads what is shown.

    An indented line is a tail whatever it holds, as #139 left it."""
    stripped = line.strip()
    if not stripped:
        return False
    return line[:1].isspace() or not _STARTS_A_BLOCK.match(stripped)


def _read_list(text: str) -> tuple[list[str], list[str]]:
    """`(items, unlisted)` for a scope section: one string per `- ` bullet, with the lines a person
    wrapped it across joined back (#139), and the lines that are no bullet's — prose, a heading's
    worth of explanation — which `_list_items` has always dropped and `unnamed_text` now carries
    (#60)."""
    items: list[str] = []
    unlisted: list[str] = []
    open_item = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("- "):
            items.append(stripped[2:].strip())
            open_item = True
        elif open_item and _continues_the_item(line):
            items[-1] = f"{items[-1]} {stripped}"
        else:
            open_item = False
            unlisted.append(line.rstrip())
    return items, unlisted


def _list_items(text: str) -> list[str]:
    """One string per `- ` bullet, with the lines a person wrapped it across joined back (#139).

    A WRAPPED BULLET LOST ITS TAIL IN SILENCE. This read one bullet per line, so a criterion wrapped
    to fit eighty columns kept its first line and dropped the rest — and the rest is usually the
    operative clause, the condition or the "must not". The count did not change, so nothing looked
    wrong: on one real ticket 11 of 25 criteria lost their tails, and one of them kept "create the
    file" while dropping "and never execute it". A line under a bullet is that bullet's, indented
    or not — `_continues_the_item` is the rule and says where it stops. A blank line ends the
    item, and an indented `- ` is still a bullet of its own."""
    return _read_list(text)[0]


#: A Gherkin scenario's opening line, by what it MEANS (normalised as a heading is, so `Cenário:`,
#: `**Scenario:**` and `cenario:` are one). `Example` is Gherkin's own synonym for a scenario; on a
#: bullet with no steps under it, it is simply the criterion it always was.
_SCENARIO = ("scenario", "scenario outline", "scenario template", "example",
             "cenario", "esquema do cenario", "delineacao do cenario", "exemplo")
#: A step that BEGINS a scenario, and the steps that continue one. Case-sensitive, as Gherkin's
#: keywords are: a criterion that happens to open with the word "when" is not a step.
_GIVEN = ("Given", "Dado", "Dada", "Dados", "Dadas")
_STEP = ("When", "Then", "And", "But", "Quando", "Então", "Entao", "E", "Mas")
#: What else belongs to a scenario once it is open: its examples table and the heading over it.
_EXAMPLES = ("examples", "scenarios", "exemplos", "cenarios")


def _keyword(line: str) -> tuple[str, str, bool]:
    """`(kind, text, bulleted)` for one line of a criteria section. The text is the line without
    its bullet; the kind says whether it opens a scenario (`scenario`), begins one (`given`),
    continues one (`step`), belongs to one (`table`), or is a `bullet`, `prose` or `blank`."""
    stripped = line.strip()
    bulleted = stripped.startswith("- ")
    text = stripped[2:].strip() if bulleted else stripped
    if not text:
        return "blank", "", bulleted
    # THE CHECKBOX IS THE CARD'S MARKDOWN, NOT WHAT THE CRITERION SAYS: every card the platform
    # files writes `- [ ] …`, and the text kept it, so every reader that quoted a criterion quoted
    # `[ ] c` — the refusal a person read among them. Taken off once, here, for every reader.
    bare = _BOX.sub("", text, count=1)
    label = _normalise(bare.split(":", 1)[0]) if ":" in bare else ""
    first = bare.split(None, 1)[0]
    if label in _SCENARIO:
        return "scenario", bare, bulleted
    if first in _GIVEN:
        return "given", bare, bulleted
    if first in _STEP:
        return "step", bare, bulleted
    if label in _EXAMPLES or bare.startswith("|"):
        return "table", bare, bulleted
    return ("bullet" if bulleted else "prose"), bare, bulleted


#: A criterion's checkbox, ticked or not, with the criterion after it: `[ ] `, `[x] `, `[X] `. A
#: box with nothing after it is left as it was written: there is no criterion to quote instead.
_BOX = re.compile(r"^\[[ xX]\]\s+(?=\S)")


def _criteria_items(text: str) -> list[str]:
    """The criteria in one criteria section — see `_read_criteria`, which also says what it did
    not read."""
    return _read_criteria(text)[0]


def _read_criteria(text: str) -> tuple[list[str], list[str]]:
    """`(criteria, unread)` for one criteria section — see `_read_criteria_at`."""
    read, _at, unread = _read_criteria_at(text)
    return read, unread


@dataclass(frozen=True)
class WrittenCriterion:
    """One criterion as its card writes it: `text` as every reader reads it, `box` its checkbox
    (`[ ]`, `[x]`, `""` for none) and `lines` the card's own lines, wrapped and indented as they
    are."""

    text: str
    box: str
    lines: str


def written_criteria(section: str) -> list[WrittenCriterion]:
    """The criteria of one criteria section, each with what the card wrote for it — for whoever
    writes the section again and must leave what nobody changed exactly as it was."""
    lines = (section or "").splitlines()
    read, at, _unread = _read_criteria_at(section or "")
    out = []
    for text, ns in zip(read, at, strict=True):
        bare = lines[ns[0]].strip().removeprefix("- ").strip()
        box = _BOX.match(bare)
        out.append(WrittenCriterion(text=text, box=box.group().strip() if box else "",
                                    lines="\n".join(lines[ns[0]:ns[-1] + 1])))
    return out


def notes_among_criteria(section: str) -> list[str]:
    """What a criteria section says that is no criterion, BY WHERE IT STANDS: before the first
    criterion, before each of the others, and after the last. Whoever writes the list again puts
    each back; written without them, what a person had noted there was gone and nobody was told."""
    lines = (section or "").splitlines()
    _read, at, unread = _read_criteria_at(section or "")
    if lines and lines[0].startswith("## "):
        lines[0] = ""                   # the section's own heading
    starts = [ns[0] for ns in at] + [len(lines)]
    out, begin = [], 0
    for n, start in enumerate(starts):
        block = lines[begin:start]
        out.append("\n".join(block).strip() if any(line.strip() in unread for line in block
                                                   if line.strip()) else "")
        begin = at[n][-1] + 1 if n < len(at) else start
    return out


def _read_criteria_at(text: str) -> tuple[list[str], list[list[int]], list[str]]:
    """`(criteria, the line numbers each was read from, unread)` for one criteria section — and ONE
    SCENARIO IS ONE CRITERION (#150).

    Two readings of Gherkin were both wrong. A `Scenario:` with its steps on plain lines parsed as
    NO criteria, so the gate refused a card the queue called ready. The same scenario written one
    `- ` per step parsed as THREE, and the reviewer, which maps each criterion to evidence, was
    asked whether `Given a statement that has been reconciled` had been met. A scenario is one
    promise: its text here is the whole scenario, one line per step, and that is what reaches the
    agent's brief and the reviewer.

    GHERKIN IS A SHAPE THIS READS, NOT ONE IT REQUIRES. Plenty of good criteria are not behaviour —
    a migration, a refactor, "tests cover each rule" — and they stay `- ` bullets, read as
    `_list_items` reads them. What opens a scenario is a `Scenario:` line or a `Given`; a `When` or
    a `Then` with nothing open is an ordinary criterion that starts with that word. A scenario ends
    at the next scenario, the next plain bullet or the next unindented sentence, and a `Given` after
    a `When` or `Then` starts the next one when no `Scenario:` line names them apart. A `Scenario:`
    line on its own, with no bullet and no step, is a sentence and not a criterion, and so is the
    code fence a person wraps a scenario in.

    A TAIL WRAPPED WITHOUT AN INDENT IS STILL THE BULLET'S (#163) — `_continues_the_item`, the rule
    the scope lists read. It applies while a LIST ITEM is open: a `- ` line has been read and no
    blank line or block of its own since. A scenario written on plain lines opens no list item, so
    it still ends at the next unindented sentence, as the paragraph above says. And with no
    scenario open, a tail that happens to begin with `And`, `E` or `When` is a tail: those are
    ordinary words there, by this function's own rule.

    `unread` IS WHAT THE SECTION HELD AND THIS DID NOT USE, in the order written, without the
    fences and rules that are layout. The gate's refusal quotes it: an author told "nothing under
    it reads as a criterion" is looking at a sentence they believe is one."""
    items: list[list[str]] = []
    counted: list[bool] = []
    at: list[list[int]] = []        # the line numbers each item was read from
    fell: list[int] = []            # the line numbers nothing took
    lines = text.splitlines()
    state = ""      # "" | bullet | scenario | given (steps, no When/Then yet) | acted
    stepped: bool | None = None     # whether this scenario's steps are `- ` bullets
    item_open = False               # a `- ` line read, and no blank or block of its own since
    for n, line in enumerate(lines):
        kind, said, bulleted = _keyword(line)
        tail = (line[:1].isspace() or item_open) and _continues_the_item(line)
        # A `- ` STEP UNDER PLAIN STEPS IS NOT THIS SCENARIO'S. Indented steps followed by `- When
        # the export fails, …` is a scenario and then a plain criterion that starts with "When".
        # The other way round is one scenario: a plain line indented under `- Given …` is inside
        # that bullet, which is exactly how `AcceptanceCriterion.bullet()` writes one.
        in_scenario = (state in ("scenario", "given", "acted")
                       and (not bulleted or stepped is not False))
        if kind == "blank":
            state = "" if state == "bullet" else state   # a scenario survives a blank line
            item_open = False                            # …a list item does not
            continue
        if kind == "scenario":
            items.append([said])
            counted.append(bulleted)
            at.append([n])
            state, stepped = "scenario", None
            item_open = bulleted    # on a plain line it is no list item, whatever was above
        elif kind == "given" and not (in_scenario and state in ("scenario", "given")):
            items.append([said])
            counted.append(True)
            at.append([n])
            state, stepped = "given", bulleted
            item_open = bulleted
        elif kind in ("given", "step", "table") and in_scenario:
            items[-1].append(said)
            counted[-1] = counted[-1] or kind != "table"
            at[-1].append(n)
            stepped = bulleted if stepped is None and kind != "table" else stepped
            state = "acted" if state == "given" and kind == "step" else state
            # a table row is a block of its own: the scenario takes it, and the item ends there
            item_open = bulleted or (item_open and _continues_the_item(line))
        elif kind == "prose" and state and tail:
            items[-1][-1] = f"{items[-1][-1]} {said}"
            at[-1].append(n)
        elif kind == "step" and state == "bullet" and not bulleted and tail:
            # NOTHING IS OPEN, SO `And` IS A WORD. A wrapped tail is as likely to begin with `E` or
            # `When` as with anything else, and it fell out of the bullet for that alone.
            items[-1][-1] = f"{items[-1][-1]} {said}"
            at[-1].append(n)
        elif bulleted and is_a_heading(said, colon=False):
            # A HEADING THAT GROUPS THE CRITERIA UNDER IT IS NOT ONE OF THEM: it is layout, and
            # read as a criterion it is counted, filed and asked of the reviewer
            state = ""
            item_open = False
            fell += [n]
        elif bulleted:
            items.append([said])
            counted.append(True)
            at.append([n])
            state = "bullet"
            item_open = True
        else:
            state = ""
            item_open = False
            fell.append(n)
    unread = sorted(fell + [n for ns, keep in zip(at, counted, strict=True) if not keep
                            for n in ns])
    return (["\n".join(read) for read, keep in zip(items, counted, strict=True) if keep],
            [ns for ns, keep in zip(at, counted, strict=True) if keep],
            [lines[n].strip() for n in unread if not _IS_LAYOUT.match(lines[n].strip())])


#: A line of a criteria section that is layout and not something a person wrote to be read: the
#: fence they wrapped a scenario in, a rule between two groups.
_IS_LAYOUT = re.compile(r"(```|~~~)|([-*_])(\s*\2){2,}\s*$")


def criteria(body: str) -> list[str]:
    """The acceptance criteria a ticket body carries — THE platform's one opinion about it.

    The spec gate reads this through `parse_ticket_body`; triage, the queue and the product role's
    refine read it here. They used to search the body for substrings instead (`given `,
    `acceptance criteria`, `- [ ]`), so a card could be called ready by the queue and refused at
    pickup by the gate — the platform disagreeing with itself about one body of text (#150)."""
    _fm, md = _split_front_matter(body or "")
    return _criteria_items(_split_sections(md).get("acceptance criteria", ""))


def unread_criteria_lines(body: str) -> list[str]:
    """What sits under the criteria heading and was NOT read as a criterion, in the order written.

    `[]` for a body with no criteria heading, and for one whose every line was used. It exists for
    the refusal (#163): the parser always knew which lines it did not use, and the author of a
    refused card is looking straight at them."""
    _fm, md = _split_front_matter(body or "")
    return _read_criteria(_split_sections(md).get("acceptance criteria", ""))[1]


def criteria_heading(body: str) -> str | None:
    """The criteria heading AS WRITTEN, or None when the body has none.

    What a refusal needs to tell *no criteria heading* from *a criteria heading with nothing under
    it that reads as a criterion* — two different fixes, and the refusal used to prescribe the first
    for both, telling a person to rename a heading to the name it already had."""
    _fm, md = _split_front_matter(body or "")
    return next((written for written, norm, _text in _sections(md)
                 if _CANONICAL.get(norm) == "acceptance criteria"), None)


OUT_OF_SCOPE = "out of scope"


def named_as(heading: str) -> str:
    """The section a heading as written names ("Fora de escopo" is `OUT_OF_SCOPE`), or `""`."""
    return _CANONICAL.get(_normalise(heading or "")) or ""


def unnamed_text(body: str) -> list[tuple[str, str]]:
    """`(heading as written, text)` for everything a person wrote on a card that the Ticket's
    fields do not carry, in the order written (#60).

    THE BRIEF RENDERS FIELDS, AND A SECTION NO ALIAS NAMES IS NO FIELD. The factory's own card
    template writes `## What was asked`, `## Related` and `## In the words of who asked`; none of
    them reached the job, and neither did a sentence under `## Scope` that is not a bullet. What
    is carried: every section the parser has no name for, a repeat of a section it does name (only
    the first fills the field), the lines of a scope section that no bullet holds, and a build
    section that holds more than bullets, whole. NOT carried:
    what already reaches the brief — a named section's own text, the parent block of a split child
    (`Ticket.from_parent`) — so nothing is said twice."""
    _fm, md = _split_front_matter(body or "")
    carried = _normalise(FROM_THE_PARENT)
    out: list[tuple[str, str]] = []
    # THE TEXT ABOVE THE FIRST HEADING, as a split child's parent block carries it (#624, review
    # of #788): a hand-written issue often opens with a paragraph before `## Objective`. No field
    # takes it (the objective falls back to the title), so it is carried, under an empty heading.
    preamble = "\n".join(_lines_before_the_first_heading(md)).strip()
    if preamble:
        out.append(("", preamble))
    seen: set[str] = set()
    for written, norm, text in _sections(md):
        key = _CANONICAL.get(norm)
        if norm.startswith(carried):
            continue
        if key is None or key in seen:
            if text:
                out.append((written, text))
        elif key in ("in scope", "out of scope"):
            prose = "\n".join(_read_list(text)[1]).strip()
            if prose:
                out.append((written, prose))
        elif key == "how to build it" and any(x.strip() for x in _read_list(text)[1]):
            # BUILD STEPS WRITTEN AS PROSE, NUMBERS OR CODE ARE CARRIED WHOLE, bullets included:
            # their order and a code block's lines are what they say, and the field holds bullets
            out.append((written, text))
        if key is not None:
            seen.add(key)
    return out


def form_fields(body: str) -> dict[str, object]:
    """The card as the panel's form holds it — its sections, its criteria, its scope lists.

    Parsed HERE so the page never reads a body a second way (#150). Whether the form can hold a
    card's WHOLE body is the page's question and it answers it by writing these back and comparing:
    a card with front matter, a preamble, a heading the form has no field for or a checklist in its
    scope comes back different, and the page then offers the text as written instead of a form that
    would drop part of it on save. SO EACH CRITERION COMES WITH ITS BOX, unlike every reader's
    (`_keyword`): the form is a writer, and without it every card the platform files came back
    different."""
    _fm, md = _split_front_matter(body or "")
    sections = _split_sections(md)
    return {
        "objective": sections.get("objective", ""),
        "context": sections.get("context", ""),
        "criteria": [f"{c.box} {c.text}" if c.box else c.text
                     for c in written_criteria(sections.get("acceptance criteria", ""))],
        "in_scope": _list_items(sections.get("in scope", "")),
        "out_of_scope": _list_items(sections.get("out of scope", "")),
    }


def _same(text: str) -> str:
    """A section's text as an edit compares it: blank lines and trailing spaces are layout."""
    return "\n".join(line.rstrip() for line in (text or "").strip().splitlines() if line.strip())


def changed_sections(before: str, after: str) -> list[str]:
    """What an edit changed in a card's body, one name per part, in the order the card reads.

    THE NOTE AN EDIT LEAVES HAS TO SAY WHAT MOVED (#150). It said "edited the title and description"
    on every save — and the panel's form sends both on every save, so a card whose one criterion
    changed was recorded as rewritten top to bottom, and whoever read the thread could not tell what
    was different without diffing the card by hand.

    A section is compared by what it MEANS: `## Critérios de aceite` rewritten as `## Acceptance
    criteria` with the same items is not a change, and neither is a blank line. The names returned
    are the canonical keys (`objective`, `acceptance criteria`, …) for the sections the parser
    knows, the heading AS WRITTEN for one it does not, and `front matter` / `preamble` for the YAML
    fence and the text above the first heading. `[]` means the body says what it already said."""
    fm_before, md_before = _split_front_matter(before or "")
    fm_after, md_after = _split_front_matter(after or "")
    changed: list[str] = []
    if fm_before != fm_after:
        changed.append("front matter")

    def preamble(md: str) -> str:
        lines: list[str] = []
        for line in md.splitlines():
            if line.startswith("## "):
                break
            lines.append(line)
        return "\n".join(lines)

    if _same(preamble(md_before)) != _same(preamble(md_after)):
        changed.append("preamble")

    def by_meaning(md: str) -> dict[str, tuple[str, str]]:
        found: dict[str, tuple[str, str]] = {}
        for written, norm, text in _sections(md):
            key = _CANONICAL.get(norm, "")
            found.setdefault(key or norm, (written if not key else key, text))
        return found

    old, new = by_meaning(md_before), by_meaning(md_after)
    known = [key for key in _ALIASES if key in old or key in new]
    others = [key for key in [*new, *old] if key not in _ALIASES]
    for key in dict.fromkeys([*known, *others]):
        name = (new.get(key) or old.get(key))[0]
        if _same(old.get(key, ("", ""))[1]) != _same(new.get(key, ("", ""))[1]) or (
                (key in old) != (key in new)):
            changed.append(name)
    return changed


def _depends_on(fm: dict, card_id: str) -> list[str]:
    """`depends_on` as the fence wrote it, read by its shape (#792).

    A bare string is ONE ref: `depends_on: '#7'` read through `list(...)` became `['#', '7']`.
    A list reads as it always did. Any other shape (`depends_on: 7`, a mapping) is read as no
    dependency, with a warning naming the card and the value, never raised: `list(7)` raised
    inside the parser and made the whole card unreadable, from `scan_todo` to the breakdown.
    An absent key, `depends_on:` and an empty string or list are no dependency, in silence; a
    falsy value of another shape (`0`, `false`, `{}`) is warned about like any other shape.
    The value is bounded in the log, like `_split_front_matter`'s first line."""
    deps = fm.get("depends_on")
    if deps is None:
        return []
    if isinstance(deps, str):
        # `depends_on: none` is a person's "it waits for nothing" (#1025), never a card named none
        return [deps] if deps and deps.strip().lower() != _NOTHING else []
    if isinstance(deps, list):
        # `none` IS NEVER A CARD CALLED NONE, in a list as in the bare word
        return [d for d in deps if str(d).strip().lower() != _NOTHING]
    log.warning("the card %s writes depends_on as %s, neither one ref nor a list of refs: "
                "reading it as no dependency — write one ref (depends_on: \"#7\") or a list "
                "(depends_on: [\"#7\", \"#8\"])", card_id, repr(deps)[:120])
    return []


@lru_cache(maxsize=2048)
def _refs_waited_for(fence: str, card_id: str) -> tuple[str, ...] | None:
    """The card refs a fence's `depends_on` names; None for a fence that does not read."""
    from beeverforge.contracts.refs import canonical_ref, is_card_ref, project_keys

    fm = _keys_of(fence)[0]
    if fm is None:
        return None
    keys = project_keys([card_id]) if card_id else frozenset()
    refs: list[str] = []
    for entry in _depends_on(fm, card_id or "card"):
        named = card_named(entry, keys)
        ref = canonical_ref(named) if named else (
            canonical_ref(entry) if is_card_ref(entry, keys) else "")
        if ref and ref not in refs:
            refs.append(ref)
    return tuple(refs)


def depends_on_fields(body: str, card_id: str = "") -> dict:
    """The card refs a body's `depends_on` names, for a read that lists cards (#510).

    THE SAME FRONT MATTER `parse_ticket_body` READS, at the cost of the fence alone. A whole board
    is asked this at every read, so a fence that does not hold the word is not parsed, and one that
    does is parsed once for its text (as `repository_named`). An entry that names no card (a
    sentence) is not a dependency and is left out; a cross-repository ref (`acme/api#4`) is kept
    whole, and a bare `#7` loses its decoration through `canonical_ref` so it matches the card's
    own `ref` on the board."""
    text = (body or "").replace("\r\n", "\n").replace("\r", "\n")
    parts = text.split("---", 2) if text.startswith("---") else []
    if len(parts) != 3 or "depends_on" not in parts[1]:
        return {"depends_on": []}
    refs = _refs_waited_for(parts[1], card_id)
    if refs is None:
        _split_front_matter(text, card_id)          # says it
    return {"depends_on": list(refs or ())}


def _waits_for(fm: dict, card_id: str) -> list[str]:
    """`_depends_on`, each entry that names a card and explains it (`#52 — the list`) as that card:
    the explanation is the writer's, and every reader of the list matches it against references. An
    entry that names no card stays as written (`runtime/waits.py::unread_of`)."""
    keys = project_keys([card_id])
    return [card_named(d, keys) or str(d) for d in _depends_on(fm, card_id)]


def _waits_unread(fm: dict) -> list[str]:
    """What the card waits for in words that name no card, as the fence keeps it apart."""
    said = fm.get(WAITS_UNREAD)
    return [" ".join(str(x).split()) for x in (said if isinstance(said, list) else [said])
            if str(x or "").strip()]


def _waits_for_no_card(fm: dict, md: str) -> list[str]:
    """`_waits_unread`, and the title of the part the card says it waits on that had no card when it
    was filed (`contracts/waiting.py`): A WAIT WRITTEN IN THE BODY IS A WAIT. Only the queue's
    proposal read it, so a card waiting on a title was called ready by every other reader. Left out
    once a person decided what the card waits for, which is the last word on it."""
    from beeverforge.contracts.ticket import PRODUCT_OWNER, TECH_LEAD

    words, title = _waits_unread(fm), title_in(md)
    decided = _waits_decided(fm)
    if title and title not in words and (
            decided is None or decided.by in (TECH_LEAD, PRODUCT_OWNER)):
        words.append(title)
    return words


#: The word a person writes for "this card waits for no other card" (`depends_on: none`).
_NOTHING = "none"


def _waits_decided(fm: dict):
    """WHETHER WHAT THE CARD WAITS FOR WAS DECIDED (#1025): a `WaitsDecision` — who, when, from
    which sentence — or None when nobody did.

    THREE STATES ON THE CARD: no `depends_on` key is "not decided"; `depends_on: []` (or `none`) is
    "decided: nothing", a lasting answer no later read undoes; a ref or a list is "decided: these".
    A key left blank (`depends_on:`) or written in a shape that is not a ref is no answer, unless
    the fence also says who decided (`depends_on_decided_by`)."""
    from beeverforge.contracts.ticket import (
        DECIDED_AT,
        DECIDED_BECAUSE,
        DECIDED_BY,
        WaitsDecision,
    )

    if _waits_unread(fm) and not str(fm.get(DECIDED_BY) or "").strip():
        return None  # the cards beside those words hold, and nobody decided the whole of it
    deps = fm.get("depends_on")
    if deps is not None and not isinstance(deps, (list, str)):
        return None  # a shape that is no ref and no list is NO ANSWER, whoever is named beside it
    answered = isinstance(deps, list) or (isinstance(deps, str) and bool(deps.strip()))
    if not answered and not str(fm.get(DECIDED_BY) or "").strip():
        return None
    return WaitsDecision(by=str(fm.get(DECIDED_BY) or "").strip(),
                         at=str(fm.get(DECIDED_AT) or "").strip(),
                         because=str(fm.get(DECIDED_BECAUSE) or "").strip())


def _with_their_checks(items: list[str], fm: dict) -> list[AcceptanceCriterion]:
    """The criteria, each with the check its writer named (`proves_with:` in the fence, one entry
    per criterion in order; an entry that is empty or missing names none) and what it relies on
    (`needs:`, one list per criterion in order — ready-before-the-lane §2)."""
    named = fm.get("proves_with")
    named = [str(n).strip() for n in named] if isinstance(named, list) else []
    needs = _needs_of(fm, len(items))
    return [AcceptanceCriterion(text=t, verified_by=(named[i] if i < len(named) else "") or None,
                                needs=needs[i])
            for i, t in enumerate(items)]


def _criteria_and_build_steps(items: list[str], fm: dict) -> tuple[list[AcceptanceCriterion],
                                                                    list[str]]:
    """`(the criteria, the build steps)` of a criteria section: a line that says HOW the
    change is built is no criterion (`criteria.is_a_build_step`) and is handed to the builder.

    THE NAMED PROOFS STAY WITH THEIR CRITERIA. `proves_with:` and `needs:` are one entry per
    criterion, in order: written for the list as the writer wrote it (one entry per line) or, by
    the start check, for the criteria the card carries (one per criterion left). Each is read as the
    length says."""
    from beeverforge.contracts.criteria import is_a_build_step

    keep = [i for i, t in enumerate(items) if not is_a_build_step(t)]
    lifted = [t for t in items if is_a_build_step(t)]
    if not lifted:
        return _with_their_checks(items, fm), []

    def spread(entries: object, filler: object) -> list:
        """`entries` one-per-kept-criterion, laid out one-per-item (as the writer's list is)."""
        said = list(entries) if isinstance(entries, list) else []
        if len(said) == len(keep) and len(said) != len(items):
            out: list = [filler] * len(items)
            for slot, entry in zip(keep, said, strict=True):
                out[slot] = entry
            return out
        return said

    aligned = {**fm, "proves_with": spread(fm.get("proves_with"), ""),
               "needs": spread(fm.get("needs"), None)}
    if not isinstance(fm.get("proves_with"), list):
        aligned.pop("proves_with")
    if not isinstance(fm.get("needs"), list):
        aligned.pop("needs")
    everyone = _with_their_checks(items, aligned)
    return [everyone[i] for i in keep], lifted


def _needs_of(fm: dict, count: int) -> list[list[str] | None]:
    """What each criterion relies on, as its writer declared it: `needs:` in the fence is one list
    per criterion, in order. A criterion the fence has no entry for, or one whose entry is not a
    list, declared nothing (None) — the contract then does not hold it complete; an empty list is
    the writer's word that it relies on nothing outside the card. A fence with no `needs:` key is
    a card written without the contract: every criterion None, as it always read."""
    said = fm.get("needs")
    if not isinstance(said, list):
        return [None] * count
    out: list[list[str] | None] = []
    for i in range(count):
        entry = said[i] if i < len(said) else None
        if isinstance(entry, str) and entry.strip():
            entry = [entry]
        out.append([str(x).strip() for x in entry if str(x).strip()]
                   if isinstance(entry, list) else None)
    return out


def _delivers(fm: dict) -> str | None:
    """`delivers:` in the front matter (T7) — `code`, `documents` or `both` — or None for a card
    that does not say, or says something else (which the run then decides, as for one that says
    nothing)."""
    from beeverforge.contracts.ticket import DELIVERIES

    said = str(fm.get("delivers") or "").strip().lower()
    return said if said in DELIVERIES else None


def card_label(id: str, repo: str = "") -> str:
    """How the log names a card: its ref, and whose it is when that is known."""
    return f"{id} of {repo}" if id and repo else id


def parse_ticket_body(*, id: str, title: str, body: str, repo: str) -> Ticket:
    fm, md = _split_front_matter(body, card_label(id, repo))
    from beeverforge.areas import record_in

    areas, areas_source = record_in(fm)
    s = _split_sections(md)
    carried = _normalise(FROM_THE_PARENT)
    criteria_read, lifted = _criteria_and_build_steps(_criteria_items(
        s.get("acceptance criteria", "")), fm)
    return Ticket(
        id=id,
        title=title,
        objective=(s.get("objective") or title).strip(),
        context=s.get("context") or None,
        from_parent=next((text for _w, norm, text in _sections(md)
                          if norm.startswith(carried) and text), None),
        in_scope=_list_items(s.get("in scope", "")),
        out_of_scope=_list_items(s.get("out of scope", "")),
        acceptance_criteria=criteria_read,
        how_to_build=[*_list_items(s.get("how to build it", "")), *lifted],
        depends_on=_waits_for(fm, id),
        waits_unread=_waits_for_no_card(fm, md),
        waits_decided=_waits_decided(fm),
        relevant_docs=list(fm.get("relevant_docs", []) or []),
        deliverable=str(fm.get("deliverable") or "").strip().lower() or None,
        delivers=_delivers(fm),
        manual_verify=fm.get("manual_verify") is True,
        manual_verify_accepted_by=str(fm.get("manual_verify_accepted_by") or "").strip() or None,
        manual_verify_accepted_at=str(fm.get("manual_verify_accepted_at") or "").strip() or None,
        earlier_text=str(fm.get(EARLIER_TEXT) or "").strip() or None,
        areas=areas,
        areas_source=areas_source,
        repo=repo,
        base_branch=fm.get("base_branch"),
        belongs_to=str(fm.get("belongs_to") or "").strip() or None,
        deliverable_path=str(fm.get("deliverable_path") or "").strip() or None,
        requester=_requester(fm, md),
        requester_forge=_requester_forge(fm, md),
        raw=body,
    )


#: The prose labels older factory-written cards carry, normalised like the section headings are:
#: `**Pedido por:** <@U1>`, `**Reportado por:** <@U1>`, and ADR-0047's `Awaiting the acceptance of
#: <@U1>`. Read only when the front matter says nothing — the key is the record, the prose the past.
_REQUESTER_LABELS = ("pedido por", "reportado por", "requested by", "reported by",
                     "awaiting the acceptance of")


def _requester(fm: dict, md: str) -> str | None:
    """`requester:` in the front matter, else the first prose label a factory body wrote — and
    None, never a string, when what was written is the factory's own word for nobody."""
    from beeverforge.contracts.ticket import NOBODY

    named = fm.get("requester")
    if isinstance(named, str) and named.strip():
        return named.strip() if named.strip().lower() not in NOBODY else None
    for line in md.splitlines():
        text = line.strip().replace("**", "")
        low = _normalise(text.split(":", 1)[0]) if ":" in text else _normalise(text)
        for label in _REQUESTER_LABELS:
            if low.startswith(label):
                value = text.split(":", 1)[1] if ":" in text else text[len(label):]
                # "U04ABC (octocat)" — the tracker identity rides in the parenthesis, read by
                # `_requester_forge`; the chat identity is what stands before it
                value = value.strip().rstrip(".").split(" (")[0].strip()
                # "Awaiting the acceptance of <@U1> (ADR-0047). Until then …" — the sentence
                # continues after the name, so the name is the first token there
                if label == "awaiting the acceptance of":
                    value = value.split()[0] if value.split() else ""
                return value if value and value.lower() not in NOBODY else None
    return None


def _requester_forge(fm: dict, md: str) -> str | None:
    """`requester_forge:` in the front matter, else the parenthesis on the `Pedido por` /
    `Reportado por` line (`**Pedido por:** U04ABC (octocat)`) — the body's own copy of the key,
    written because a fence does not survive a person editing the card in a vendor's rich editor
    (ADR-0048, refutation 11). None when nothing names one."""
    from beeverforge.contracts.ticket import NOBODY

    named = fm.get("requester_forge")
    if isinstance(named, str) and named.strip():
        return named.strip() if named.strip().lower() not in NOBODY else None
    for line in md.splitlines():
        text = line.strip().replace("**", "")
        low = _normalise(text.split(":", 1)[0]) if ":" in text else ""
        if low and any(low.startswith(label) for label in _REQUESTER_LABELS[:4]):
            value = text.split(":", 1)[1].strip().rstrip(".")
            if " (" in value and value.endswith(")"):
                inner = value.rsplit(" (", 1)[1][:-1].strip()
                return inner if inner and inner.lower() not in NOBODY else None
            return None
    return None


def requester_fields(body: str) -> dict:
    """Who asked for a card, from its text alone, for a read that lists cards (#904).

    `requester` and `requester_forge` are read by the two readers `parse_ticket_body` uses, so a
    listing and the pipeline cannot disagree about a card: the front matter first, then the
    labelled line an older card carries. `requester_read` says whether there was text to read them
    from.

    ONLY THE FENCE AND THE LINES ARE READ. A board read already holds every card's body
    (`TicketSummary.body`), and `parse_ticket_body` would also split each card's sections and
    criteria, which a listing never shows.

    THREE ANSWERS, NOT TWO. `None` is "the text names nobody", the factory's own word for nobody
    included (`contracts.ticket.NOBODY`), and never `""`, which a reader takes for a person.
    `requester_read: False` is "there was no text": the tracker returned none, or the card has
    none, which the port does not tell apart. Then who asked cannot be told, and a reader may fall
    back on the card's creator, as `contracts.ticket.requester_of` does.

    THE CARD'S OWN TEXT, AND NOTHING MORE. Anybody who can write the card can change what these
    say, so a decision about who may do what holds them no higher than the body they came from."""
    text = body or ""
    if not text.strip():
        return {"requester": None, "requester_forge": None, "requester_read": False}
    fm, md = _split_front_matter(text)
    return {"requester": _requester(fm, md), "requester_forge": _requester_forge(fm, md),
            "requester_read": True}


def requirement_field(body: str) -> dict:
    """The requirement a card says it carries out, from its own text (#1179).

    `_cited_requirement` is the one reader of a card's citation (`product.module`): its `## Source`
    section, or a defect's heading. A card that cites none is `null`, never zero or `""`. A text
    that cannot be parsed is `null` too, with a warning, and the board read stands: one card's
    malformed text must not take the whole board down.

    THE CARD'S OWN TEXT, AND NOTHING MORE. Anybody who can write the card can change it, so a rule
    about what a card may do holds it no higher than the card's body.
    """
    from beeverforge.product.module import _cited_requirement

    try:
        return {"requirement": _cited_requirement(body or "")}
    except Exception as exc:  # noqa: BLE001 — one unparsed card is null, not a failed board read
        log.warning("a card's requirement could not be read from its text (%s) — the field is "
                    "null and the read stands", str(exc)[:160])
        return {"requirement": None}
