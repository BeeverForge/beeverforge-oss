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
from dataclasses import dataclass, field, replace
from pathlib import Path

log = logging.getLogger("beeverforge.base_red_hold")

VERSION = 1
#: How long a card waits for the file's lock: a write is a few bytes, so this is generous.
_LOCK_SECONDS = 10.0
#: The most earlier-parked cards the hold text lists.
_MAX_EARLIER = 20
_MAX_TESTS = 200


@dataclass(frozen=True)
class Red:
    """One test red on the base: in which gate, and the commit it was last seen red on."""

    gate: str
    test: str
    base: str
    #: when it was first seen red, for whoever reads of it. "" on a record from before the field.
    since: str = ""


@dataclass(frozen=True)
class Hold:
    """The project's hold: every test red on the base, each with the gate and commit it was seen
    on. There is NO clock in it: whether a test leaves is decided by what a prove measured of which
    commit, never by when anything was written."""

    reds: tuple[Red, ...]
    #: the cards that failed on these tests and were NOT parked for it
    cards: tuple[str, ...] = ()
    #: cards parked for these failures before the hold existed — listed once, resumable
    earlier: tuple[str, ...] = ()
    raised_at: str = ""
    #: the tests THIS call put on it, decided under the file's lock so that two cards at the same
    #: moment do not both tell of them. Never written.
    new: tuple[str, ...] = field(default=(), compare=False)

    @property
    def tests(self) -> tuple[str, ...]:
        return tuple(sorted({r.test for r in self.reds}))

    def since(self, tests: Iterable[str]) -> str:
        """Since when `tests` have been seen red: the first of them."""
        asked = set(tests)
        seen = [r.since or self.raised_at for r in self.reds if r.test in asked]
        return min(seen, default=self.raised_at)

    def text(self) -> str:
        said = f"main is red in the box: {', '.join(self.tests)}"
        if len(self.reds) >= _MAX_TESTS:
            said += f" (a hold lists at most {_MAX_TESTS}; there may be more)"
        if self.earlier:
            said += (f". Parked for these before this hold existed (resume them): "
                     f"{', '.join(self.earlier)}")
        if len(self.earlier) >= _MAX_EARLIER:
            said += f" (at most {_MAX_EARLIER} are listed; there may be more)"
        return said


def key_of(project: object, ref: str) -> str:
    """THE NAME A HOLD IS KEPT UNDER: the project's for a card of its own repository, and the
    project's with the repository's for a card of another one of the product, whose main line is
    another line (a card of one never clears, or names, what is red on the other's)."""
    name = str(getattr(project, "name", "") or "")
    try:
        from beeverforge.registry import ProjectRegistry
        from beeverforge.runtime.card_repo import _is_default_repo, _ref_repo

        # THE REGISTRY'S PROJECT, NEVER A BOX'S VIEW OF IT: in the box the project's default
        # repository is the card's own, and the hold would be written under the project's name
        # while the job looks for it under the repository's
        try:
            project = ProjectRegistry().get(name)
        except Exception as exc:  # noqa: BLE001 — not registered here: the one given
            log.info("the project %s is not in the registry here (%s)", name, str(exc)[:80])
        repo, _ = _ref_repo(project, ref)
        if not name or not repo or _is_default_repo(project, repo):
            return name
    except Exception as exc:  # noqa: BLE001 — a repository nobody can name is the project's own
        log.warning("BEEVERFORGE_HOLD_KEY the repository of %s could not be named (%s)", ref,
                    str(exc)[:120])
        return name
    return f"{name}@{repo.replace('/', '_')}"


def path_of(project: str, root: Path | None = None) -> Path:
    from beeverforge import box_prove

    return (root or box_prove._proof_dir()) / f"{project}.base-red-hold"


def _lock(path: Path):
    """The one lock of a hold's file: under the shared kind the KEY is the lock, so every writer
    names the same one."""
    from beeverforge.locks import lock_for

    return lock_for(path.with_name(path.name + ".lock"), key=f"base-red-hold:{path}")


def _document(hold: Hold) -> dict[str, object]:
    return {"version": VERSION, "raised_at": hold.raised_at, "cards": list(hold.cards),
            "earlier": list(hold.earlier),
            "reds": [{"gate": r.gate, "test": r.test, "base": r.base,
                      **({"since": r.since} if r.since else {})} for r in hold.reds]}


def _strings(value: object) -> tuple[str, ...] | None:
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(value)
    return None


def _reds(value: object) -> tuple[Red, ...] | None:
    if not isinstance(value, list):
        return None
    got = []
    for item in value:
        if not isinstance(item, dict):
            return None
        gate, test, base = item.get("gate"), item.get("test"), item.get("base")
        if not (isinstance(gate, str) and isinstance(test, str) and isinstance(base, str)
                and test):
            return None
        got.append(Red(gate, test, base, str(item.get("since") or "")))
    return tuple(got)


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
    reds, cards, earlier = _reds(data.get("reds")), _strings(data.get("cards")), _strings(
        data.get("earlier"))
    if not reds or cards is None or earlier is None:
        return None
    return Hold(reds=reds, cards=cards, earlier=earlier, raised_at=str(data.get("raised_at") or ""))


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


def _named_in(line: str, test: str) -> bool:
    """Whether a journal line names `test`: whole, or — for a line the park note cut at its limit
    (`machine._GATE_LINE_CHARS`) — as far as the cut left it."""
    from beeverforge.orchestrator.machine import _GATE_LINE_CHARS

    if test in line:
        return True
    if len(line) < _GATE_LINE_CHARS and not line.rstrip().endswith("…"):
        return False
    token = line.strip().removeprefix("$").strip()
    for word in ("FAILED ", "ERROR "):
        token = token.removeprefix(word)
    token = token.split(" - ")[0].strip().removesuffix("…")
    return bool(token) and test.startswith(token)


def parked_before(journal_dir: Path | None, tests: Iterable[str]) -> tuple[str, ...]:
    """The cards whose journal ends parked (`on_hold`) with a failing-gates note that names one of
    `tests` — the cards this hold would have kept from parking. Unreadable journals are skipped.

    A test id longer than the park note's line limit may be cut in what a journal kept: the card is
    then matched on the part that is left, and it is LISTED either way — a card is never dropped for
    the length of a test's name."""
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
        events = [e for e in events if isinstance(e, dict)]
        states = [e for e in events if e.get("kind") == "state"]
        if not states or states[-1].get("message") != "on_hold":
            continue
        lines: list[str] = []
        for e in events:
            data = e.get("data") if isinstance(e.get("data"), dict) else {}
            for g in data.get("gates") or []:
                if isinstance(g, dict):
                    lines += str(g.get("output_tail", "")).splitlines()
            lines += str(data.get("reason", "")).splitlines()
        if any(_named_in(ln, t) for ln in lines for t in wanted):
            found.append("#" + f.name.removesuffix("-events.jsonl").lstrip("#"))
        if len(found) >= _MAX_EARLIER:
            break
    return tuple(found)


def raise_hold(project: str, *, base: str, seen: Iterable[tuple[str, str]], card: str,
               journal_dir: Path | None = None,
               root: Path | None = None) -> tuple[Hold, bool] | None:
    """Put `seen` — `(gate key, test id)` pairs red on `base` — on the project's ONE hold, noting
    `card` as having met them.

    Returns the hold and whether THIS call raised it (False: it was already up, whatever it added),
    or None when it could not be written — logged, and the card is not parked for it. THE FILE IS
    WRITTEN ONLY WHEN ITS CONTENT CHANGES: a card already listed, or one that adds no test, leaves
    it as it is. A test already on the hold keeps the commit it was first seen on."""
    pairs = sorted({(g, t) for g, t in seen if t})[:_MAX_TESTS]
    if not pairs:
        return None
    path = path_of(project, root)
    try:
        with _lock(path).held(timeout=_LOCK_SECONDS):
            before, now = load(project, root=root), _now()
            if before is None:
                hold = Hold(reds=tuple(Red(g, t, base, now) for g, t in pairs), cards=(card,),
                            earlier=parked_before(journal_dir, [t for _, t in pairs]),
                            raised_at=now)
            else:
                have = {(r.gate, r.test) for r in before.reds}
                added = tuple(Red(g, t, base, now) for g, t in pairs if (g, t) not in have)
                known = before.earlier + tuple(
                    c for c in parked_before(journal_dir, [r.test for r in added])
                    if c not in before.earlier)
                hold = Hold(
                    reds=(before.reds + added)[:_MAX_TESTS],
                    cards=before.cards if card in before.cards else before.cards + (card,),
                    earlier=known[:_MAX_EARLIER], raised_at=before.raised_at)
            if hold != before:
                _write(path, hold)
            known_tests = before.tests if before is not None else ()
            return (replace(hold, new=tuple(t for t in hold.tests if t not in known_tests)),
                    before is None)
    except Exception as exc:  # the card goes on: a hold is visibility, never a gate on the card
        log.warning("could not write the base-red hold of %s (%s) — the card is not parked for "
                    "it", project, str(exc)[:160])
        return None


def measured(project: str, *, at: str, gate: str, red: Iterable[str],
             root: Path | None = None) -> tuple[Hold | None, bool]:
    """What one gate, run just now on the commit `at` of the base, says of the hold: its tests that
    are green leave it, and the others stay, seen on `at`. Returns what stands, and whether the hold
    went with this call.

    UNLIKE A PROOF, AND ON PURPOSE, IT MAY CLEAR A TEST ON THE VERY COMMIT IT WAS SEEN RED ON: it is
    asked later, of that gate, and a withdrawn advisory or a service that is back turns a test green
    without a commit."""
    path, still = path_of(project, root), set(red)
    try:
        if not path.exists():
            return None, False
        with _lock(path).held(timeout=_LOCK_SECONDS):
            hold = load(project, root=root)
            if hold is None:
                return None, False
            kept = tuple(r if r.gate != gate else replace(r, base=at) for r in hold.reds
                         if r.gate != gate or r.test in still)
            if not kept:
                path.unlink(missing_ok=True)
                return None, True
            left = Hold(reds=kept, cards=hold.cards, earlier=hold.earlier,
                        raised_at=hold.raised_at)
            if left != hold:
                _write(path, left)
            return left, False
    except Exception as exc:  # the hold stays up: unknown is never green
        log.warning("could not write what was measured of the base on the hold of %s (%s)",
                    project, str(exc)[:160])
        return load(project, root=root), False


def reconcile(project: str, proof: object, *, root: Path | None = None) -> Hold | None:
    """After a `box prove` of the base: take off the hold the tests that proof measured green; the
    hold goes when none is left. Returns what stands (None: no hold, or it went).

    A TEST LEAVES ONLY WHEN THIS PROOF MEASURED ITS GATE, ON A COMMIT OTHER THAN THE ONE IT WAS
    SEEN RED ON, AND FOUND IT GREEN. So a proof of the very commit the cards met cannot clear it,
    a gate the proof did not measure (renamed, removed, not run) clears nothing, and nothing is
    decided by a clock — a card that joins the hold while the proof runs cannot make it be dropped.
    A test still red there stays, now seen on this commit.

    ONLY A COMPLETE MEASUREMENT CHANGES IT: a proof that failed to name its red tests, timed out,
    or ran a box with no gates stores no red set (`red_gates` is None), and then the hold stays
    exactly as it was. The proof is the one just run, never the file's: an earlier red set kept
    there by a run that measured nothing is not this run's."""
    path = path_of(project, root)
    try:
        if not path.exists():
            return None
        measured = getattr(proof, "red_gates", None)
        at = str(getattr(proof, "red_commit", "") or "")
        if not isinstance(measured, dict) or not at:
            return load(project, root=root)
        with _lock(path).held(timeout=_LOCK_SECONDS):
            hold = load(project, root=root)
            if hold is None:
                return None
            kept: list[Red] = []
            for r in hold.reds:
                if r.base == at or r.gate not in measured:
                    kept.append(r)  # this proof says nothing of it
                elif r.test in measured[r.gate]:
                    kept.append(replace(r, base=at))  # still red, and seen on the newer base
            if tuple(kept) == hold.reds:
                return hold
            if not kept:
                with contextlib.suppress(FileNotFoundError):
                    path.unlink()
                return None
            left = Hold(reds=tuple(kept), cards=hold.cards, earlier=hold.earlier,
                        raised_at=hold.raised_at)
            _write(path, left)
            return left
    except Exception as exc:  # the hold stays up: unknown is never green
        log.warning("could not re-check the base-red hold of %s (%s) — it stays up",
                    project, str(exc)[:160])
        return load(project, root=root)
