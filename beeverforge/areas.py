"""The areas of a repository a card is expected to touch (#1162, part a).

Two cards that edit the same files collide at merge. Before the queue can tell, each card carries
the set of AREAS it will touch: names a project declares in its manifest (`areas:` — a name and a
list of path globs each), or, with no map, each top-level directory and `root` for a file at the
repository's root.

A CARD'S AREAS COME FROM THREE SOURCES, IN ORDER, AND THE FIRST THAT HAS ANY WINS:
  1. `areas:` in its front matter — a person's decision;
  2. the paths the pre-flight sizer named for it, matched against the map;
  3. the paths its objective and acceptance criteria name, matched against the map.
A card none of them gives an area is `unknown` — and is never parked for it.

Pure functions: nothing here reads a board, a repository or a manifest file. Holding a card for an
overlap is `runtime/overlap.py`, and its sentence is `runtime/lanes.py::said_overlaps` (#1304).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from typing import NamedTuple

from beeverforge.techlead.voice import say

log = logging.getLogger("beeverforge.areas")

__all__ = ["ROOT", "UNKNOWN", "Found", "Prediction", "area_fields", "area_of", "contract_paths",
           "has_its_own_areas", "keeping_a_directory", "named_paths", "of_card", "paths_in",
           "prediction_of", "read_map", "read_serial_paths", "record_in", "record_of", "resolve",
           "said_serial_refusal", "sentence", "serial_problem", "serial_touched", "with_record"]

ROOT = "root"
UNKNOWN = "unknown"

#: The front-matter keys. `areas` is the person's; the other two are what the platform recorded.
CARD_KEY = "areas"
FOUND_KEY = "areas_found"
SOURCE_KEY = "areas_source"
#: where the areas came from: the card's own `areas:`, the sizer's paths, the card's text, nothing
SOURCES = ("card", "sizer", "text", "unknown")


class Found(NamedTuple):
    areas: list[str]
    source: str


class Prediction(NamedTuple):
    """What a card is predicted to touch, as the hold compares it (#1304): `kind` is `areas` (area
    names — a person's `areas:`, or a declared map's widening of paths), `paths` (repository paths,
    a trailing `/` kept for a directory), `none` (every path it predicted is a declared derived
    file, so it compares with nothing at the start, #1303), `unknown` (no prediction: overlaps
    everything) or `unread` (the card could not be read). `cause` and `detail` say why a read
    failed or counted unknown."""
    kind: str
    values: tuple[str, ...] = ()
    cause: str = ""
    detail: str = ""


def _bad(name: object, why: str) -> str:
    return f"the area map is refused: {why} (entry {str(name)!r}), so cards run without areas."


def read_map(raw: object) -> tuple[dict[str, list[str]], str]:
    """`(map, "")` for a well-formed area map, or `({}, one sentence)` naming the first bad entry.

    Never raises: the caller keeps its cards running without areas and says the sentence."""
    if raw is None:
        return {}, ""
    if not isinstance(raw, Mapping):
        return {}, _bad("areas", "it must be a mapping of area name to a list of path globs")
    out: dict[str, list[str]] = {}
    for name, globs in raw.items():
        if not isinstance(name, str) or not name.strip():
            return {}, _bad(name, "an area needs a name")
        if name.strip() == UNKNOWN:
            return {}, _bad(name, f"`{UNKNOWN}` is the name of a card with no area")
        if not isinstance(globs, list) or not globs:
            return {}, _bad(name, "it must be a non-empty list of path globs")
        for glob in globs:
            if not isinstance(glob, str) or not glob.strip():
                return {}, _bad(name, "every glob must be a non-empty string")
            if glob.strip().startswith("/") or ".." in glob.strip().split("/"):
                return {}, _bad(name, f"the glob {glob!r} must be relative to the repository")
        out[name.strip()] = [g.strip() for g in globs]
    return out, ""


#: WHY A MANIFEST'S `serial_paths:` IS REFUSED (#1323), by cause, in each language — `{entry}` is
#: the entry refused, as the manifest wrote it. The cause and the entry travel together
#: (`Manifest.serial_paths_refused`, a hold's `cause` and `detail`), so each reader says them in
#: its own language: a Portuguese board said them around the loader's English sentence (review
#: F3).
SERIAL_REFUSED: dict[str, dict[str, str]] = {
    "not_a_list": {"en": "`serial_paths` is not a list of path globs",
                   "pt-BR": "`serial_paths` não é uma lista de caminhos"},
    "not_a_glob": {"en": "the entry {entry} is not a non-empty string",
                   "pt-BR": "a entrada {entry} não é um texto preenchido"},
    "not_relative": {"en": "the glob {entry} is not relative to the repository",
                     "pt-BR": "o padrão {entry} não é relativo ao repositório"},
    "unclosed": {"en": "the glob {entry} opens a bracket it never closes",
                 "pt-BR": "o padrão {entry} abre um colchete que nunca fecha"},
}


def said_serial_refusal(cause: str, entry: str, language: str | None) -> str:
    """Why a serial list was refused, in `language`: the cause and the entry it names."""
    return say(SERIAL_REFUSED, cause, language, entry=entry)


def serial_problem(refused: Sequence[str]) -> str:
    """The loader's one sentence for a refused list (`[cause, entry]`), "" for none — what the log
    says, in English as the log is."""
    if len(refused) != 2:
        return ""
    return (f"the serial paths are refused: {said_serial_refusal(refused[0], refused[1], 'en')}, "
            "so no card is started beside another.")


def read_serial_paths(raw: object) -> tuple[list[str], list[str]]:
    """`(globs, [])` for a well-formed list of serial paths (#1323), or `([], [cause, entry])`
    naming the first bad one — a cause of `SERIAL_REFUSED` and the entry as the manifest wrote it.
    Never raises. A refusal is not "no serial paths": the scan reads it as a list it cannot trust
    and starts no card beside another.

    A BRACKET IS READ AS FNMATCH READS IT (review F6): a `[` nothing closes is refused, since
    fnmatch takes it for the character and the set its writer meant is not there; a `]` alone is
    the character. Counting the two passed `a]b[`, whose `[` is open."""
    from beeverforge.orchestrator.validation import opens_a_set_it_never_closes

    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ["not_a_list", ""]
    out: list[str] = []
    for glob in raw:
        if not isinstance(glob, str) or not glob.strip():
            return [], ["not_a_glob", repr(glob)]
        g = glob.strip()
        if g.startswith("/") or ".." in g.split("/"):
            return [], ["not_relative", repr(glob)]
        if opens_a_set_it_never_closes(g):
            return [], ["unclosed", repr(glob)]
        out.append(g)
    return list(dict.fromkeys(out)), []


def _clean(path: str) -> str:
    path = str(path).strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path.strip("/")


def area_of(path: str, area_map: Mapping[str, Sequence[str]] | None) -> str:
    """The area of one repository path: the first declared area with a glob it matches, else its
    top-level directory, else `root` for a file at the repository's root. A path ending in `/` is
    a directory, so its top-level directory is its own name (`migrations/` → `migrations`), not
    `root`. Globs match as a component's path does (`orchestrator.validation._touches`)."""
    from beeverforge.orchestrator.validation import _touches

    directory = str(path).strip().replace("\\", "/").endswith("/")
    path = _clean(path)
    for name, globs in (area_map or {}).items():
        if any(_touches(path, g) for g in globs):
            return name
    head, sep, _ = path.partition("/")
    return head if sep or (directory and head) else ROOT


#: A file with one of these endings is a path even without a directory in front of it.
_FILE = r"[\w.-]+\.(?:py|md|ya?ml|json|toml|txt|cfg|ini|sh|ts|tsx|js|jsx|html|css|lock|sql|rs|go)"
_TICKED = re.compile(r"`([\w.*/-]+)`")
_BARE = re.compile(rf"(?<![\w/.:-])((?:[\w.-]+/)+(?:{_FILE}|\*\*?)|{_FILE}|(?:[\w.-]+/)+)(?![\w/])")
_URL = re.compile(r"\w+://\S+")


def _named_paths_in(text: str) -> list[str]:
    """What `paths_in` finds, before cleaning: a `backticked` token holding a `/` or ending in a
    known file type, and a bare path with a directory or a known file type. A URL is not a path."""
    text = _URL.sub(" ", text or "")
    found: list[str] = []
    for m in _TICKED.finditer(text):
        token = m.group(1)
        if "/" in token or re.fullmatch(_FILE, token):
            found.append(token)
    for m in _BARE.finditer(_TICKED.sub(" ", text)):
        found.append(m.group(1))
    return found


def paths_in(text: str) -> list[str]:
    """The repository paths a text names, in order, once each: a `backticked` token holding a `/`
    or ending in a known file type, and a bare path with a directory or a known file type. A URL
    is not a path."""
    return list(dict.fromkeys(p for p in map(_clean, _named_paths_in(text)) if p and p != "."))


def keeping_a_directory(path: object) -> str:
    """A path as a prediction holds it: relative, forward slashes, and a trailing `/` kept for a
    directory so the hold compares it with directories and not with files beneath it. Only a
    leading `./` is dropped, never a dot as `.lstrip("./")` did: `.github/x` keeps its dot."""
    text = str(path or "").strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    is_dir = text.endswith("/")
    text = text.strip("/")
    if not text or text == ".":
        return ""
    return text + ("/" if is_dir else "")


def _cleaned_paths(paths: Sequence[str] | None) -> list[str]:
    return list(dict.fromkeys(p for p in (keeping_a_directory(x) for x in paths or ())
                              if p and p != "."))


def named_paths(text: str) -> list[str]:
    """The paths a text names, as predictions keep them: `paths_in` with a directory's trailing `/`
    kept (#1304)."""
    return _cleaned_paths(_named_paths_in(text))


def contract_paths(card) -> list[str]:
    """The code-repository paths a card's contract names (#1304): the `code:` and bare path
    references of its criteria's `needs` (never `context:`, another repository), and its declared
    `deliverable_path`. Never raises."""
    from beeverforge.product.contract import read_reference

    out: list[str] = []
    try:
        place = str(getattr(card, "deliverable_path", None) or "").strip()
        if place:
            out.append(place)
        for criterion in getattr(card, "acceptance_criteria", None) or []:
            for written in getattr(criterion, "needs", None) or []:
                ref = read_reference(str(written))
                if ref.scheme in ("code", "path") and ref.target:
                    out.append(ref.target)
    except Exception as exc:  # noqa: BLE001 — a contract that cannot be read names no path
        log.info("the contract paths of card %s could not be read (%s)",
                 getattr(card, "id", "?"), str(exc)[:120])
    return _cleaned_paths(out)


def _text_of(card) -> str:
    return "\n".join([str(getattr(card, "objective", "") or ""),
                      *(str(getattr(c, "text", "") or "")
                        for c in getattr(card, "acceptance_criteria", None) or [])])


def has_its_own_areas(card) -> bool:
    """Whether a person wrote `areas:` in the card's front matter: the card is compared by those
    and not by what it predicts (#1304)."""
    return record_of(str(getattr(card, "raw", "") or ""))[1] == "card"


def _prediction_of(card, area_map: Mapping[str, Sequence[str]] | None, *,
                   sizer_paths: Sequence[str] | None,
                   changed: Sequence[str] | None,
                   changed_unread: tuple[str, str] | None,
                   derived: Sequence[str] = ()) -> Prediction:
    found, source = record_of(str(getattr(card, "raw", "") or ""))
    if source == "card":
        return Prediction("areas", tuple(found)) if found else Prediction("unknown")
    if area_map is None:
        # THE MANIFEST COULD NOT BE READ, which is NOT "no map": without the map no path can be
        # widened to the area a person declared, so the areas recorded on the card are all there
        # is — never a comparison finer than the declared map (review F3).
        if not found or UNKNOWN in found:
            return Prediction("unknown")
        return Prediction("areas", tuple(found))
    if changed_unread is not None:
        return Prediction("unknown", cause=str(changed_unread[0] or ""),
                          detail=str(changed_unread[1] or ""))
    paths = _cleaned_paths(sizer_paths)
    if not paths:
        paths = _cleaned_paths([*named_paths(_text_of(card)), *contract_paths(card)])
    if changed is not None:
        paths = list(dict.fromkeys([*paths, *_cleaned_paths(changed)]))
    had_paths = bool(paths)
    if derived:
        from beeverforge.runtime.hot_paths import is_derived

        paths = [p for p in paths if not is_derived(p, derived)]
        if had_paths and not paths:
            # A DERIVED FILE DOES NOT HOLD A CARD AT THE START (#1303), hot or not
            return Prediction("none")
    if not paths:
        return Prediction("unknown")
    if area_map:
        widened = list(dict.fromkeys(area_of(p, area_map) for p in paths))
        return Prediction("areas", tuple(widened)) if widened else Prediction("none")
    return Prediction("paths", tuple(paths))


def prediction_of(card, area_map: Mapping[str, Sequence[str]] | None, *,
                  sizer_paths: Sequence[str] | None = None,
                  changed: Sequence[str] | None = None,
                  changed_unread: tuple[str, str] | None = None,
                  derived: Sequence[str] = ()) -> Prediction:
    """What `card` is predicted to touch, as the hold compares it (#1304):
      * a person's `areas:` in the front matter → those area names, whatever the text says;
      * with `area_map` None — the manifest could not be read, which is not "no map" — the areas
        recorded on the card, else unknown, so the hold is never finer than a declared map;
      * else its predicted paths: the sizer's recorded paths when it has any, else those its text
        (objective and criteria) and its contract name; a running card's branch `changed` paths are
        added too, and a failed read (`changed_unread`) is unknown;
      * a declared `area_map` widens every path to its area (`area_of`);
      * a path the project declared as a derived file (#1303) is removed before the comparison —
        hot or not — and a card whose every path was derived compares with nothing (`none`);
      * no path and no area is unknown (overlaps everything).
    Never raises: a card it cannot read is unknown."""
    try:
        return _prediction_of(card, area_map, sizer_paths=sizer_paths, changed=changed,
                              changed_unread=changed_unread, derived=derived)
    except Exception as exc:  # noqa: BLE001 — a prediction that cannot be read is unknown
        return Prediction("unknown", cause="record", detail=str(exc)[:120])


def _areas_of(paths: Sequence[str], area_map: Mapping[str, Sequence[str]] | None) -> list[str]:
    return list(dict.fromkeys(area_of(p, area_map) for p in paths if _clean(p)))


def resolve(*, card_areas: Sequence[str], sizer_paths: Sequence[str], text: str,
            area_map: Mapping[str, Sequence[str]] | None) -> Found:
    """The areas of a card and where they came from, by the order in the module's docstring.

    The text is read through `named_paths`, which keeps a directory's trailing `/`: a top-level
    directory is its own area (`migrations/` → `migrations`), never `root`."""
    named = list(dict.fromkeys(str(a).strip() for a in card_areas if str(a).strip()))
    if named:
        return Found(named, "card")
    if (from_sizer := _areas_of(sizer_paths, area_map)):
        return Found(from_sizer, "sizer")
    if (from_text := _areas_of(named_paths(text), area_map)):
        return Found(from_text, "text")
    return Found([UNKNOWN], UNKNOWN)


_SAID: dict[str, dict[str, str]] = {
    "areas.found": {
        "en": "This card is expected to touch: {areas} ({where}).",
        "pt-BR": "Este cartão deve mexer em: {areas} ({where})."},
    "areas.unknown": {
        "en": "No area of the repository could be found for this card.",
        "pt-BR": "Não foi possível encontrar uma área do repositório para este cartão."},
    "areas.source.card": {"en": "named on the card", "pt-BR": "indicadas no cartão"},
    "areas.source.sizer": {"en": "from the paths the sizer named",
                           "pt-BR": "pelos caminhos que o dimensionador indicou"},
    "areas.source.text": {"en": "from the paths in its text",
                          "pt-BR": "pelos caminhos citados no texto"},
}


def sentence(found: Sequence[str], source: str, language: str | None) -> str:
    """The card's areas in ONE sentence, in the project's language (`en` or `pt-BR`)."""
    if list(found) in ([], [UNKNOWN]) or source not in SOURCES[:3]:
        return say(_SAID, "areas.unknown", language)
    return say(_SAID, "areas.found", language, areas=", ".join(found),
               where=say(_SAID, f"areas.source.{source}", language))


def of_card(card, area_map: Mapping[str, Sequence[str]] | None) -> list[str]:
    """The areas of a card as the scan holds it for an overlap (#1163): a person's `areas:` or the
    sizer's record when the card has one, else what its text names against `area_map` — the card
    this scan read may not carry the record this same scan has just written. With no map known
    (None) the record on the card is all there is."""
    found, source = record_of(str(getattr(card, "raw", "") or ""))
    if source in SOURCES[:2] or area_map is None:
        return found
    text = "\n".join([str(getattr(card, "objective", "") or ""),
                      *(c.text for c in getattr(card, "acceptance_criteria", []) or [])])
    return resolve(card_areas=[], sizer_paths=[], text=text, area_map=area_map).areas


def _globs_of(area: str, area_map: Mapping[str, Sequence[str]] | None) -> list[str]:
    """The path globs an area stands for: the map's, or — for a name the map does not declare — the
    top-level folder of that name, which is what `area_of` makes such an area. `root` (the files at
    the repository's root) and `unknown` stand for no glob."""
    declared = (area_map or {}).get(area)
    if declared:
        return [_clean(g) for g in declared]
    return [] if area in (ROOT, UNKNOWN) or not _clean(area) else [_clean(area)]


def serial_touched(card, area_map: Mapping[str, Sequence[str]] | None, serial: Sequence[str], *,
                   files: Sequence[str] = ()) -> list[str]:
    """The serial paths (#1323) `card` touches: those that some path falls under together with a
    path its text names, a glob of one of its areas, or a file of its pull request (`files`).

    A PATH OR A GLOB IS A SET OF PATHS, and it touches a serial path when the two sets meet,
    WHICHEVER OF THE TWO IS WIDER (review F1): an area `app/**` touches the serial path
    `app/composition.py` inside it, and a folder the text names, `migrations/`, touches
    `migrations/versions/**` under it. Matched one way only, a card whose area held the serial path
    started beside the card changing it. A file of a pull request is a file: it touches the serial
    paths it falls under.

    The areas read are a person's `areas:` and the sizer's record. Areas the scan recorded from the
    card's own text are a coarser copy of the paths that text names, which are read instead."""
    from beeverforge.orchestrator.validation import _touches, globs_overlap

    raw = str(getattr(card, "raw", "") or "")
    # THE WHOLE BODY, not only the objective and the criteria the areas read: a path the card names
    # anywhere is one it may touch, and a serial path held on a false guess only waits (#1323)
    text = "\n".join([str(getattr(card, "objective", "") or ""),
                      *(c.text for c in getattr(card, "acceptance_criteria", []) or []), raw])
    named = list(paths_in(text))
    found, source = record_of(raw)
    if source in SOURCES[:2]:
        for area in found:
            named.extend(_globs_of(area, area_map))
    changed = [p for p in (_clean(f) for f in files) if p]
    return [g for g in serial
            if any(_touches(f, g) for f in changed) or any(globs_overlap(p, g) for p in named if p)]


def _fence(body: str) -> tuple[dict, str]:
    """`(front matter, the text after the fence)` of a card body; a fence that does not read is
    body text, as every reader of a card takes it."""
    from beeverforge.adapters.tracker.parse import _split_front_matter

    fm, rest = _split_front_matter(body or "")
    return fm, rest


def record_of(body: str) -> tuple[list[str], str]:
    """The areas and source a card carries — `(["unknown"], "unknown")` for a card with none, as
    every card written before this change. A person's `areas:` is read first."""
    return record_in(_fence(body)[0])


def record_in(fm: Mapping) -> tuple[list[str], str]:
    """`record_of`, from a front matter already read."""
    named = fm.get(CARD_KEY)
    if isinstance(named, str):       # `areas: web` is a one-item list
        named = [named]
    if isinstance(named, list) and any(str(a).strip() for a in named):
        return [str(a).strip() for a in named if str(a).strip()], "card"
    recorded = fm.get(FOUND_KEY)
    source = str(fm.get(SOURCE_KEY) or "")
    if isinstance(recorded, list) and recorded and source in SOURCES:
        return [str(a) for a in recorded], source
    return [UNKNOWN], UNKNOWN


def area_fields(body: str, language: str | None = None) -> dict:
    """What a board card says of its areas: `areas`, `areas_source` and the one sentence
    `areas_said`, read from its body — what the board view draws and the scan recorded."""
    found, source = record_of(body)
    return {"areas": found, "areas_source": source, "areas_said": sentence(found, source, language)}


_FENCE = re.compile(r"\A---[ \t]*(\r?\n)(.*?)^---[ \t]*$", re.DOTALL | re.MULTILINE)


def _dropped(lines: list[str], key: str) -> tuple[list[str], int | None]:
    """`lines` without the top-level `key` entry (its line and what continues it), and where it
    stood — None when it was not there."""
    out: list[str] = []
    at: int | None = None
    skipping = False
    for line in lines:
        bare = line.rstrip("\r\n")
        if re.match(rf"{re.escape(key)}\s*:", bare):
            at, skipping = len(out), True
            continue
        if skipping and (bare[:1] in (" ", "\t") or bare.startswith("- ") or bare == "-"):
            continue
        skipping = False
        out.append(line)
    return out, at


def with_record(body: str, found: Found) -> str:
    """`body` with the platform's record of its areas in the fence — `areas_found` and
    `areas_source`, never the person's `areas:` — and every other byte of it as it was: the two
    keys are edited IN PLACE (or added at the end of the fence), the fence is not dumped again, so
    a person's comments, quoting and order stay.

    Raises `ValueError` when the fence cannot be read: a card whose front matter does not parse is
    body text to every reader, so a key written into it would not be read either."""
    from beeverforge.util import yaml_io

    text = body or ""
    entries = {FOUND_KEY: json.dumps(list(found.areas), ensure_ascii=False),
               SOURCE_KEY: json.dumps(found.source)}
    m = _FENCE.match(text) if text.startswith("---") else None
    if m is None:
        nl = "\r\n" if "\r\n" in text else "\n"
        fence = "---" + nl + nl.join(f"{k}: {v}" for k, v in entries.items()) + nl + "---"
        return _read_back(fence + (text if text.startswith(("\n", "\r\n")) else nl + text), found)
    nl, inner = m.group(1), m.group(2)
    try:
        loaded = yaml_io.load(inner) or {}
    except Exception as exc:
        raise ValueError(f"the front matter of the card does not parse ({exc})") from exc
    if not isinstance(loaded, dict):
        raise ValueError("the front matter of the card is not a mapping")
    lines = inner.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += nl
    for key, value in entries.items():
        lines, at = _dropped(lines, key)
        new = f"{key}: {value}{nl}"
        lines.insert(len(lines) if at is None else at, new)
    return _read_back(text[:m.start(2)] + "".join(lines) + text[m.end(2):], found)


def _read_back(out: str, found: Found) -> str:
    """`out`, once it is shown to read as the record: what is written is what every reader sees."""
    fm = _fence(out)[0]
    if fm.get(FOUND_KEY) != list(found.areas) or fm.get(SOURCE_KEY) != found.source:
        raise ValueError("the record written into the front matter does not read back")
    return out
