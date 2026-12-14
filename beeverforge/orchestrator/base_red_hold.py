"""One project-level hold for a red base, instead of one park per card (#1145, part c of #1123).

When cards fail on tests that are red on `main` too (`base_red`), the cause is one: the project's
base. It is recorded ONCE, as a hold on the project that names the test IDs. No card is parked for
it — cards go on with their own results — and the hold goes when a later `box prove` of a newer
base measures those tests green. A test that is still red stays on the hold; the rest leave it.

THE RECORD IS ONE FILE PER PROJECT, beside the proof record (`<project>.base-red-hold`, JSON with a
`version`). It is a file no earlier version opens, so an older orchestrator ignores it rather than
misreads it; a project with no file has no hold; a damaged or unknown-version file is read as
absent, never as "the base is red" or "the base is green".

NOTHING HERE RAISES INTO A CARD'S RUN. A hold that cannot be written is logged, and the card goes
on exactly as it would without one. A prove that cannot measure leaves the hold as it is.

Platform actions relied on, each failing to "no change": write the hold file (atomic replace under
a file lock), read it, read the proof record's red set (`box_prove.Proof.red_gates`), read a
project's job journal (cards parked before this existed).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger("beeverforge.base_red_hold")

VERSION = 1
#: How long a card waits for the file's lock: a write is a few bytes, so this is generous.
_LOCK_SECONDS = 10.0
#: The most earlier-parked cards the hold text lists.
_MAX_EARLIER = 20
_MAX_TESTS = 200


@dataclass(frozen=True)
class Hold:
    """The project's hold: the base it was seen on and the tests red there."""

    base: str
    tests: tuple[str, ...]
    #: the cards that failed on these tests and were NOT parked for it
    cards: tuple[str, ...] = ()
    #: cards parked for these failures before the hold existed — listed once, resumable
    earlier: tuple[str, ...] = ()
    raised_at: str = ""
    updated_at: str = field(default="")

    def text(self) -> str:
        said = f"main is red in the box: {', '.join(self.tests)}"
        if self.earlier:
            said += (f". Parked for these before this hold existed (resume them): "
                     f"{', '.join(self.earlier)}")
        return said


def path_of(project: str, root: Path | None = None) -> Path:
    from beeverforge import box_prove

    return (root or box_prove._proof_dir()) / f"{project}.base-red-hold"


def _document(hold: Hold) -> dict[str, object]:
    return {"version": VERSION, "base": hold.base, "tests": list(hold.tests),
            "cards": list(hold.cards), "earlier": list(hold.earlier),
            "raised_at": hold.raised_at, "updated_at": hold.updated_at}


def _strings(value: object) -> tuple[str, ...] | None:
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(value)
    return None


def load(project: str, *, root: Path | None = None) -> Hold | None:
    """The project's hold, or None: no record, an unreadable or damaged one, or a version this
    code does not know."""
    path = path_of(project, root)
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("the base-red hold of %s at %s is unreadable (%s) — read as none",
                    project, path, str(exc)[:120])
        return None
    if not isinstance(data, dict) or data.get("version") != VERSION:
        return None
    tests, cards, earlier = (_strings(data.get(k)) for k in ("tests", "cards", "earlier"))
    base = data.get("base")
    if not tests or cards is None or earlier is None or not isinstance(base, str):
        return None
    return Hold(base=base, tests=tests, cards=cards, earlier=earlier,
                raised_at=str(data.get("raised_at") or ""),
                updated_at=str(data.get("updated_at") or ""))


def _write(path: Path, hold: Hold) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        partial.write_text(json.dumps(_document(hold), indent=2, sort_keys=True))
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)


def _now() -> str:
    from beeverforge.observability.events import now_iso

    return now_iso()


def parked_before(journal_dir: Path | None, tests: Iterable[str]) -> tuple[str, ...]:
    """The cards whose journal ends parked (`on_hold`) with a failing-gates note that names one of
    `tests` — the cards this hold would have kept from parking. Unreadable journals are skipped."""
    wanted = [t for t in tests if t]
    if journal_dir is None or not wanted:
        return ()
    found: list[str] = []
    try:
        files = sorted(journal_dir.glob("*-events.jsonl"))
    except OSError as exc:
        log.warning("could not list the journal %s (%s)", journal_dir, str(exc)[:120])
        return ()
    for f in files:
        try:
            events = [json.loads(line) for line in f.read_text().splitlines() if line.strip()]
        except (OSError, ValueError):
            continue
        states = [e for e in events if isinstance(e, dict) and e.get("kind") == "state"]
        if not states or states[-1].get("message") != "on_hold":
            continue
        tails = " ".join(
            str(g.get("output_tail", ""))
            for e in events if isinstance(e, dict) and isinstance(e.get("data"), dict)
            for g in (e["data"].get("gates") or []) if isinstance(g, dict))
        if any(t in tails for t in wanted):
            found.append("#" + f.name.removesuffix("-events.jsonl").lstrip("#"))
        if len(found) >= _MAX_EARLIER:
            break
    return tuple(found)


def raise_hold(project: str, *, base: str, tests: Iterable[str], card: str,
               journal_dir: Path | None = None,
               root: Path | None = None) -> tuple[Hold, bool] | None:
    """Put `tests` (red on `base`) on the project's ONE hold, noting `card` as having met them.

    Returns the hold and whether THIS call raised it (False: it was already up, whatever it added),
    or None when it could not be written — logged, and the card is not parked for it. A second card
    on the same tests changes only the cards it lists."""
    from beeverforge.util.filelock import FileLock

    ids = tuple(sorted({t for t in tests if t}))[:_MAX_TESTS]
    if not ids:
        return None
    path = path_of(project, root)
    lock = FileLock(path.with_name(path.name + ".lock"))
    try:
        with lock.held(timeout=_LOCK_SECONDS):
            before = load(project, root=root)
            now = _now()
            if before is None:
                hold = Hold(base=base, tests=ids, cards=(card,),
                            earlier=parked_before(journal_dir, ids),
                            raised_at=now, updated_at=now)
            else:
                known = before.earlier + tuple(
                    c for c in parked_before(journal_dir, set(ids) - set(before.tests))
                    if c not in before.earlier)
                hold = Hold(
                    base=base if not set(ids) <= set(before.tests) else before.base,
                    tests=tuple(sorted(set(before.tests) | set(ids)))[:_MAX_TESTS],
                    cards=before.cards if card in before.cards else before.cards + (card,),
                    earlier=known[:_MAX_EARLIER], raised_at=before.raised_at, updated_at=now)
            if before is None or hold != before:
                _write(path, hold)
            return hold, before is None
    except Exception as exc:  # the card goes on: a hold is visibility, never a gate on the card
        log.warning("could not write the base-red hold of %s (%s) — the card is not parked for "
                    "it", project, str(exc)[:160])
        return None


def _later(proof_at: str, hold_at: str) -> bool:
    """Whether the proof was recorded at or after the hold was last written; true when either time
    cannot be read — a measurement is not thrown away for a clock."""
    try:
        return datetime.fromisoformat(proof_at) >= datetime.fromisoformat(hold_at)
    except (TypeError, ValueError):
        return True


def reconcile(project: str, proof: object, *, root: Path | None = None) -> Hold | None:
    """After a `box prove` of the base: take off the hold the tests that proof measured green; the
    hold goes when none is left. Returns what stands (None: no hold, or it went).

    ONLY A COMPLETE MEASUREMENT CHANGES IT: a proof that failed to name its red tests, timed out,
    or ran a box with no gates stores no red set (`red_gates` is None), and then the hold stays
    exactly as it was. A hold for a base that has since moved is judged by this proof, whatever
    its age — a test leaves it because it was seen green, never because time passed."""
    from beeverforge.util.filelock import FileLock

    path = path_of(project, root)
    try:
        if not path.exists():
            return None
        red = getattr(proof, "red_gates", None)
        if not isinstance(red, dict):
            return load(project, root=root)
        still_red = {t for ids in red.values() for t in ids}
        with FileLock(path.with_name(path.name + ".lock")).held(timeout=_LOCK_SECONDS):
            hold = load(project, root=root)
            if hold is None:
                return None
            if not _later(str(getattr(proof, "at", "")), hold.updated_at):
                return hold  # measured before the hold last moved: it says nothing of it
            left = tuple(t for t in hold.tests if t in still_red)
            if left == hold.tests:
                return hold
            if not left:
                with contextlib.suppress(FileNotFoundError):
                    path.unlink()
                return None
            kept = Hold(base=str(getattr(proof, "red_commit", "") or hold.base), tests=left,
                        cards=hold.cards, earlier=hold.earlier, raised_at=hold.raised_at,
                        updated_at=_now())
            _write(path, kept)
            return kept
    except Exception as exc:  # the hold stays up: unknown is never green
        log.warning("could not re-check the base-red hold of %s (%s) — it stays up",
                    project, str(exc)[:160])
        return load(project, root=root)
