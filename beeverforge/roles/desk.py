"""THE DESK: what the platform fixes before the model runs, and what the tools of one turn share
(#1276, ADR-0061).

WHO IS SPEAKING IS NOT A PARAMETER. The project, the person, the conversation and the message are
given here by the platform, and no tool takes any of them: a role cannot act for somebody else
because there is nowhere to say so.

WHAT A PERSON SAID IS READ FROM THE RECORD: the message being answered, as the platform recorded it
on arrival (`answering`), never a quote the role hands over. Whether it orders an act, or answers
what was kept for their yes, is the role's to understand, and the door performs it (`door.py`).

WHAT WAS SHOWN IS WHAT WENT OUT. What a turn puts in front of a person (`show`) is staged when the
reply that carries it is given to them (`shown`), not when the role prepared it: a turn that was
cut, or one that shows and performs in the same breath, has shown nothing.

WHAT WAS DONE IS A RECORD, one file per message: every call, its arguments, how it ended. A write is
put down before it is made, so a turn that is run again can tell what it finished from what it only
began (`earlier`).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import unicodedata
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.adapters.agent.base import private_home
from beeverforge.memory import sealed
from beeverforge.paths import journal_stem
from beeverforge.roles import at_rest, places
from beeverforge.roles.tool import Act, Refused

log = logging.getLogger("beeverforge.roles")

#: How much of what a READING tool answered is kept in the record of calls. What a write answered is
#: kept whole: it is what the platform says was done.
KEPT_OF_A_READ = 2000


@dataclass(frozen=True)
class Said:
    """One message of the person's, and when it was said."""

    text: str
    at: datetime | None = None


@dataclass(frozen=True)
class Call:
    """One call of a tool, as it was recorded. `ended` False: it was begun, and nothing says how it
    finished."""

    tool: str
    given: dict
    attempt: str
    at: str = ""
    ended: bool = False
    refused: bool = False
    broke: bool = False
    text: str = ""
    seconds: float = 0.0
    acts: tuple[Act, ...] = ()
    writes: bool = False


#: What an entry says of why, or of where it was read, and not of what it is: left out of what tells
#: one act from another, so that the same act laid again with another reason is one.
_NOT_WHAT_IT_IS = frozenset({"why", "reason", "proposed", "as_read", "touches", "touched", "body",
                             "instead_of", "knowing", "outbox", "follows", "follows_refs"})


def _its_place(entry) -> str:
    """What tells one act from another of its kind on the same thing: the whole of it but its
    reason, with no list of fields to join. A PROPOSAL IS ITS TITLE, as `Desk.laid` holds: written
    again before it was answered, it stands in its last form."""
    entry = dict(entry or {})
    if entry.get("act") == "proposal":
        return " ".join(str(entry.get("title") or "").casefold().split())
    return json.dumps({k: v for k, v in entry.items() if k not in _NOT_WHAT_IT_IS},
                      sort_keys=True, ensure_ascii=False, default=str)


class Desk:
    """One message being answered by a session: who, where, and the records its tools read and
    write."""

    def __init__(self, project, *, person: str, conversation: str, turn: str, home: Path,
                 shelf: Path, via: str = "panel", message: Said | None = None,
                 now: Callable[[], datetime] | None = None) -> None:
        self.project = project
        self.person = person
        self.conversation = conversation
        #: the message this turn answers, by its id: the same on every attempt of it
        self.turn = turn
        self.via = via
        #: what the person just wrote, for a record that has not surfaced it yet; None when it is
        #: the factory that speaks
        self.message = message
        self.home = Path(home)
        #: the home itself, where `home` is the folder a turn has it open in (`at_rest.answering`)
        self.beside = self.home
        #: the harness's temporary files and what people sent, while the home is open in memory
        self.scratch: Path | None = None
        self.shown: Path | None = None
        #: the marker the turn laid in the home, which a deletion of the conversation takes
        self.taken: Path | None = None
        self.gone = False
        #: whether the conversation had its key when the turn opened
        self.keyed = False
        self.shelf = Path(shelf)
        self.attempt = uuid.uuid4().hex
        #: the files sent with the message being answered, each `{id, name}` (`session.py`)
        self.sent: list[dict] = []
        #: which copy of the documents and the code the session reads, in one line (`session.py`)
        self.ground = ""
        #: the language of the message being answered (`language.of_the_turn`), where a turn set it
        self.language: str | None = None
        self._now = now or (lambda: datetime.now(UTC))
        self._module = None
        self._begun: dict[str, dict] = {}
        self.home.mkdir(parents=True, exist_ok=True)
        self.kept = Shelf(self.shelf, project)

    # ── the product underneath ────────────────────────────�

    def module(self, *, fresh: bool = False):
        """The product module the tools write through. `fresh` for an act: one reads the corpus and
        the board as they are, never as an earlier call of this turn saw them."""
        if self._module is None or fresh:
            from beeverforge.product.module import ProductModule

            self._module = ProductModule(self.project, via=self.via)
            self._module.in_a_conversation = True
        return self._module

    def may_agree(self) -> bool:
        """Whether this person's yes is enough to change what the product promises, or to spend on
        it: the platform's own rule (`product.module.may_act`, ADR-0057), asked and not repeated."""
        from beeverforge.product.module import may_act

        return may_act(self.project, self.person, via=self.via)

    def who_may(self) -> str:
        """Who can, named for the person who cannot."""
        product = getattr(self.project, "product", None)
        return ", ".join(getattr(product, "admins", None) or []) or "nobody yet"

    # ── what the person said ───────────────────────────�

    def quoted(self, words: str) -> bool:
        """Whether `words` are, as written, in the message being answered: what a person said, as
        against what the role worded. Plain letters, one space between words."""
        import unicodedata

        def flat(text: str) -> str:
            plain = unicodedata.normalize("NFKD", str(text or "").casefold())
            return " ".join("".join(c for c in plain if not unicodedata.combining(c)).split())

        return bool(flat(words)) and flat(words) in flat(self.message_text())

    def answering(self) -> Said:
        """THE MESSAGE BEING ANSWERED: the turn's own, the same on every attempt of it. From the
        record, by its id, when the desk was not handed it; the person's latest when the record does
        not carry the id."""
        if self.message is not None and self.message.text.strip():
            return Said(self.message.text.strip(), self.message.at)
        from beeverforge.memory import transcript

        try:
            rows = transcript.rows_of(self.project, self.conversation)
        except Exception as exc:
            log.warning("BEEVERFORGE_ROLE_RECORD_UNREAD project=%s: %s",
                        getattr(self.project, "name", "?"), str(exc)[:200])
            raise Refused("The record of this conversation could not be read just now, so it "
                          "cannot be confirmed that they said it. Nothing was written. Say so, "
                          "and try again with their next message.") from exc
        mine = [row for row in rows if str(row.get("role", "")) == "person"
                and str((row.get("extra") or {}).get("actor", "")) == self.person
                and str((row.get("extra") or {}).get("text", "")).strip()]
        named = [row for row in mine if str((row.get("extra") or {}).get("message_id", ""))
                 == self.turn]
        found = (named or mine[-1:])
        if not found:
            raise Refused("This person has written no message here to answer. Nothing was written.")
        row = found[-1]
        return Said(str(row["extra"]["text"]).strip(), moment(str(row.get("ts", ""))))

    def message_text(self) -> str:
        """What the message being answered says, without the mention of the role it may begin with
        (`addressing.without_the_roles_address`); "" when there is none or it cannot be read: which
        orders nothing and answers nothing, so an act that rests on it is shown."""
        from beeverforge.product.addressing import without_the_roles_address

        try:
            return without_the_roles_address(self.answering().text, self.project)
        except Refused:
            return ""

    # ── what was proposed, and what they have seen ─────────────�

    def propose(self, *, lay: bool = True, **terms) -> int:
        """Keep `terms` on the product's shelf under a number, and lay them under this turn's
        reply; without `lay`, in front of nobody yet."""
        number = self.kept.propose(by=self.person, conversation=self.conversation, turn=self.turn,
                                   at=self._stamp(), **terms)
        if lay:
            self.lay(number)
        return number

    def proposals(self) -> dict[int, dict]:
        """Every proposal of the product by its number, each with what became of it."""
        return self.kept.proposals()

    def lay(self, number: int) -> None:
        """Put a proposal's text under the reply this turn will give."""
        if int(number) not in self.laid():
            _append(self.home / "laid.jsonl", {"proposal": int(number), "turn": self.turn})

    def laid(self) -> list[int]:
        """The proposals whose text is under this turn's reply, every attempt of it, in order. ONE
        OF EACH: a proposal the role wrote again before it answered (the same title) stands in its
        last form only - the person reads it once, and a yes is never to a form they were not
        shown."""
        numbers = [int(row["proposal"]) for row in _rows(self.home / "laid.jsonl")
                   if row.get("turn") == self.turn and row.get("proposal")]
        kept = self.proposals()
        last: dict[str, int] = {}
        for number in numbers:
            title = " ".join(str((kept.get(number) or {}).get("title") or "").casefold().split())
            last[title or f"#{number}"] = number
        return [n for n in dict.fromkeys(numbers) if n in last.values()]

    # WHAT A YES WILL DO: THE TURN'S BATCH (`door.py`). Every act of this turn that is not done at
    # once is a row here: the entry a yes performs, exactly as the classic staging record holds it,
    # and the platform's own sentence that says it. When the reply goes out they are staged once,
    # as one proposal under this person's key, and the token of that staging is kept with the
    # moment: a plain yes performs it only as the next thing this person says.

    def show(self, act: str, on: str, entry: dict, text: str, *, alone: bool = False) -> None:
        """Lay `entry` under this turn's reply, with `text`, the platform's sentence for it.
        `alone`: it takes something away that their message did not order, so it is shown by
        itself."""
        _append(self.home / "batch.jsonl", {"put": uuid.uuid4().hex, "turn": self.turn,
                                            "act": act, "on": on, "entry": entry, "text": text,
                                            "alone": bool(alone)})

    def staged(self, token: str, at: datetime | None = None, *, kept_since: bool = False) -> None:
        """The batch went out under the reply, staged as `token`, at `at`, for this person. KEPT
        WITH THE MOMENT OF THE MESSAGE IT ANSWERED: what they say after BOTH is what may answer
        it, whichever clock stamped which."""
        try:
            answering = None if kept_since else self.answering().at
        except Refused:
            answering = None        # the factory spoke: no message of theirs is behind this reply
        _append(self.home / "shown.jsonl", {
            "token": token, "person": self.person, "turn": self.turn,
            "at": (at or self._now()).isoformat(),
            "answering": answering.isoformat() if answering is not None else ""})

    def asks(self, question: str) -> None:
        """A question the role kept (`questions`)."""
        if question not in self.asked():
            _append(self.home / "asked.jsonl", {"turn": self.turn, "question": question})

    def asked(self) -> list[str]:
        """The questions of this turn the platform prints, every attempt of it."""
        return [str(row["question"]) for row in _rows(self.home / "asked.jsonl")
                if row.get("turn") == self.turn and row.get("question")]

    def deleted(self) -> bool:
        """Whether the conversation was deleted while this turn ran."""
        return self.gone or (self.taken is not None and not self.taken.exists())

    def files(self, rows: list[dict]) -> None:
        """What this turn filed into the product's documents (`engine.FiledDoc`), for the reply."""
        for row in rows:
            self._record(self.beside / "filed.jsonl", {**row, "turn": self.turn})

    def filed(self) -> list[dict]:
        return [{k: v for k, v in row.items() if k != "turn"}
                for row in _rows(self.beside / "filed.jsonl", sealing=self._sealing())
                if row.get("turn") == self.turn]

    # ── what the tools did ─────────────────────────────

    @property
    def _calls(self) -> Path:
        # BESIDE, AND SEALED LINE BY LINE: a turn run again after its worker died must find what
        # was already written, so this is on the disk and not in the memory the home is open in
        return self.beside / "turns" / f"{journal_stem(self.turn)}.jsonl"

    def _sealing(self) -> tuple:
        return self.project, at_rest.key_of(self.conversation)

    def begins(self, tool: str, given: dict, *, writes: bool) -> str:
        """A call is about to be made. A write is on the disk before it is."""
        mark = uuid.uuid4().hex
        row = {"call": mark, "attempt": self.attempt, "tool": tool, "given": given,
               "at": self._stamp(), "writes": writes}
        self._begun[mark] = row
        if writes:
            self._keep(row)
        return mark

    def ended(self, mark: str, *, text: str, acts: tuple[Act, ...] = (), refused: bool = False,
              broke: bool = False, seconds: float = 0.0, whole: bool = True) -> None:
        """How it ended. `whole` keeps every word it answered (a write); a reading keeps the start
        and the size."""
        kept = text if whole or len(text) <= KEPT_OF_A_READ else (
            f"{text[:KEPT_OF_A_READ]}\n[... {len(text)} characters in all]")
        self._keep({**self._begun.pop(mark, {"call": mark}), "ended": True, "refused": refused,
                    "broke": broke, "seconds": round(seconds, 3), "text": kept,
                    "acts": [vars(act) for act in acts]})

    def calls(self) -> list[Call]:
        """Every call made for this message, every attempt of it, in the order they began."""
        merged: dict[str, dict] = {}
        for row in _rows(self._calls, sealing=self._sealing()):
            mark = str(row.get("call") or "")
            if mark:
                merged[mark] = {**merged.get(mark, {}), **row}
        return [Call(tool=str(row.get("tool") or ""), given=dict(row.get("given") or {}),
                     attempt=str(row.get("attempt") or ""), at=str(row.get("at") or ""),
                     ended=bool(row.get("ended")), refused=bool(row.get("refused")),
                     broke=bool(row.get("broke")), text=str(row.get("text") or ""),
                     seconds=float(row.get("seconds") or 0.0),
                     acts=tuple(Act(**act) for act in row.get("acts") or ()),
                     writes=bool(row.get("writes")))
                for row in merged.values()]

    def earlier(self, tool: str, given: dict) -> Call | None:
        """The last call that an EARLIER attempt of this turn made on the same thing. A write_cards
        of other titles than the ones an earlier attempt wrote is not the same call, but it is
        looked at first: what was written is named."""
        key = self.key(tool, given)
        others = [call for call in self.calls() if call.attempt != self.attempt]
        same = [call for call in others if self.key(call.tool, call.given) == key]
        if same:
            return same[-1]
        if tool == "write_cards":
            wrote = [call for call in others if call.tool == tool and call.ended
                     and not call.refused and not call.broke and any(a.written for a in call.acts)]
            if wrote:
                return replace(wrote[-1], text=(
                    "An earlier try of this same answer wrote cards with other titles than the "
                    "ones you give now. Look at the board before you write more: call this again "
                    "only for a card that is not on it. What that try wrote:\n\n" + wrote[-1].text))
        return None

    @staticmethod
    def key(tool: str, given: dict) -> str:
        """What makes two calls the same: the tool and WHAT IT ACTS ON (the card, the requirement,
        the proposal, the titles of the cards), whatever the prose, so a turn run again whose
        wording changed does not do it twice. Compared as the record holds it, credentials
        scrubbed, so one a person pasted cannot make a call look new."""
        from beeverforge.product.model import scrub_credentials

        given = _each_text(given, scrub_credentials) if isinstance(given, dict) else given
        words = json.dumps([tool, _acts_on(tool, given if isinstance(given, dict) else {})],
                           sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(words.encode("utf-8")).hexdigest()

    def acts(self) -> list[Act]:
        """Everything this message had done, every attempt of it: what the platform says beside the
        reply."""
        return [*(act for call in self.calls() if call.ended for act in call.acts),
                *self._handed_over()]

    def refusals(self) -> list[Act]:
        """Each act of this message that a tool refused or that broke, with the tool's own words,
        unless the same tool did it afterwards: what the person is told beside the reply, from the
        record and nothing else."""
        calls = [c for c in self.calls() if c.ended and c.writes]
        out: list[Act] = []
        for n, call in enumerate(calls):
            if not (call.refused or call.broke) or any(
                    later.tool == call.tool and not later.refused and not later.broke
                    for later in calls[n + 1:]):
                continue
            why = " ".join(call.text.split())[:240]
            if why not in {a.why for a in out}:
                out.append(Act("refused", "", False, call.text, why=why))
        return out

    def _handed_over(self) -> list[Act]:
        """WHAT IS SAID OF A HAND-OVER IS MADE FROM ITS ROW'S STATE and nothing else: begun is
        done; due is kept and not done yet; let go is not done, with why; one that waits for a yes
        is said by what is put in front of them."""
        from beeverforge.roles import handed_cards, outbox

        out = []
        try:
            held = outbox.rows(self.project)
        except Exception:  # noqa: BLE001 — a desk with no shelf has sent nothing to the outbox
            log.debug("no outbox to read", exc_info=True)
            return out
        for row in held:
            if row.get("kind") != outbox.HANDED or row.get("turn") != self.turn:
                continue
            on = handed_cards._on(row["order"]) if (
                row["order"].get("card") or row["order"].get("requirement")) else ""
            state = row.get("state")
            if state in (outbox.BEGUN, outbox.ENDED):
                out.append(Act("handed", on, True, "The Tech Lead was handed it."))
            elif state == outbox.LET_GO:
                out.append(Act("handed_let_go", on, True, "It was not handed over."))
        return out

    def _keep(self, row: dict) -> None:
        """One row of the record of calls, with no credential in it: a person can paste one, and a
        file can hold one."""
        from beeverforge.product.model import scrub_credentials

        self._record(self._calls, _each_text(row, scrub_credentials))

    def _record(self, path: Path, row: dict) -> None:
        """One line of what is kept in the home itself, sealed. Nothing for a conversation deleted
        while its turn ran: its folder is not made again, and no key is made for it."""
        if self.deleted():
            return
        try:
            if path.parent != self.beside:
                path.parent.mkdir(exist_ok=True)     # never the home: a deleted one stays gone
            _append(path, row, sealing=self._sealing(), make=not self.keyed)
        except (FileNotFoundError, sealed.Unopenable):
            if not self.deleted():      # it went between the look and the write
                raise

    # ── the rest ──────────────────────────────────�

    def _stamp(self) -> str:
        return self._now().isoformat()

#: The terms of a proposal that are words: until somebody says yes they are still the
#: conversation, and rest sealed with its key (ADR-0070). Numbers, digests, who agreed and what it
#: became stay readable.
_WORDED = ("title", "why", "must_be_true", "out_of_scope", "decided_by_you", "cards",
           "for_the_tech_lead")
#: …and what one of them reads as once that key is gone.
_GONE = {"title": "", "why": "", "for_the_tech_lead": ""}


class Shelf:
    """THE PROPOSALS OF ONE PRODUCT, whoever's conversation each was made in, and what became of
    each. Beside the desk and not in it: the yes to a proposal may come from a button, in another
    process, where no message is being answered (`door_acts.py`)."""

    def __init__(self, where: Path, project=None) -> None:
        # a proposal holds what a person said: this user's alone, and so is all under it (#16)
        self.where = private_home(Path(where))
        #: whose keys seal it
        self.project = project

    @property
    def _rows(self) -> Path:
        return self.where / "proposals.jsonl"

    def propose(self, **terms) -> int:
        """Keep `terms` under a number. A proposal never changes: other terms are another number,
        so a yes to one is never read as a yes to the next."""
        with self._alone():
            number = max(self.proposals(), default=0) + 1
            _append(self._rows, {"proposal": number, **self._sealed(terms)})
        return number

    def proposals(self) -> dict[int, dict]:
        kept: dict[int, dict] = {}
        for row in _rows(self._rows):
            number = int(row.get("proposal") or 0)
            if number:
                kept[number] = {**kept.get(number, {}), **self._opened(row)}
        return kept

    def as_written(self, number: int) -> str:
        """The text proposal `number` was written as (`authoring.text_digest`), the one its yes goes
        on to agree to; "" for one written before that was kept."""
        return str((self.proposals().get(number) or {}).get("as_written") or "")

    def settle(self, number: int, **what) -> None:
        """Say what became of a proposal (the requirement it became, who agreed)."""
        with self._alone():
            _append(self._rows, {"proposal": int(number), **what})

    def _sealed(self, terms: dict) -> dict:
        """`terms` as the file keeps them."""
        conversation = str(terms.get("conversation") or "")
        if self.project is None or not conversation or not sealed.sealing_on():
            return terms
        key = at_rest.key_of(conversation)
        return {**terms, **{n: sealed.seal(
            self.project, key, json.dumps(terms[n], ensure_ascii=False, default=str),
            place=f"proposal-terms.{n}") for n in _WORDED if terms.get(n)}}

    def _opened(self, row: dict) -> dict:
        """A row as it was proposed. Words whose key is gone are empty, and the row keeps its
        number. RAISES `sealed.NoInstallationKey`: that is not a proposal with nothing in it."""
        held = [n for n in _WORDED if isinstance(row.get(n), str) and sealed.is_sealed(row[n])]
        if self.project is None or not held:
            return row
        opener = sealed.Opener(self.project, at_rest.key_of(str(row.get("conversation") or "")))
        out = dict(row)
        for n in held:
            try:
                out[n] = json.loads(opener.text(row[n], place=f"proposal-terms.{n}"))
            except sealed.Unopenable:
                out[n] = _GONE.get(n, [])
        return out

    def _lines(self) -> list[tuple[str, dict]]:
        """Each line of the file with the row it holds; one a crash cut holds none."""
        out = []
        for line in self._rows.read_text(encoding="utf-8", errors="replace").split("\n"):
            try:
                row = json.loads(line)
            except ValueError:
                row = {}
            out.append((line, row if isinstance(row, dict) else {}))
        return out

    def words_at_rest(self) -> list[tuple[int, str, bool]]:
        """Every proposal that holds words: its number, its conversation, and whether any of them
        rests readable. A line a crash cut may hold some and says of no proposal: it is 0's.
        Writes nothing."""
        found: dict[int, tuple[str, bool]] = {}
        for line, row in self._lines() if self._rows.is_file() else ():
            if line.strip() and not row:
                found[0] = ("", True)
                continue
            words = [row[n] for n in _WORDED if row.get(n)]
            if words:
                number = int(row.get("proposal") or 0)
                bare = any(not (isinstance(v, str) and sealed.is_sealed(v)) for v in words)
                found[number] = (str(row.get("conversation") or ""),
                                 bare or found.get(number, ("", False))[1])
        return [(number, conversation, bare)
                for number, (conversation, bare) in sorted(found.items())]

    def seal_proposal(self, number: int) -> None:
        """A proposal written readable, sealed. RAISES, leaving it as it is, when it cannot be.
        With 0, the lines a crash cut are dropped: nothing reads them, and they may hold words."""
        from beeverforge.util.filelock import replace_atomically

        with self._alone():
            out = []
            for line, row in self._lines():
                if not number and line.strip() and not row:
                    continue
                bare = int(row.get("proposal") or 0) == number and any(
                    row.get(n) and not (isinstance(row[n], str) and sealed.is_sealed(row[n]))
                    for n in _WORDED)
                if bare:
                    terms = {n: v for n, v in row.items()
                             if not (isinstance(v, str) and sealed.is_sealed(v))}
                    made = {**row, **self._sealed(terms)}
                    if any(made.get(n) and not sealed.is_sealed(str(made[n])) for n in _WORDED):
                        raise sealed.SealError("no conversation to seal it with, or sealing is off")
                    if self._opened(made) != self._opened(row):
                        raise sealed.SealError("a sealed proposal did not read back")
                    line = json.dumps(made, ensure_ascii=False, default=str)
                out.append(line)
            replace_atomically(self._rows, "\n".join(out))

    @contextlib.contextmanager
    def _alone(self) -> Iterator[None]:
        """One writer of the product's proposals at a time, whichever process it is in: two
        conversations that propose together get two numbers."""
        with places.lock_of(self.where / "proposals.lock").held(
                timeout=places.RECORD_LOCK_SECONDS):
            yield


# ── what a call acts on ───────────────────────────────────────────────────────────────────────

def _number(value: object) -> str:
    return str(value or "").strip().lstrip("#")


def _acts_on(tool: str, given: dict) -> object:
    """The part of a call's arguments that says what it is done to; every argument for a tool this
    does not know."""
    if tool == "hand_to_the_tech_lead":
        return [_plain(" ".join(str(given.get("what_they_said", "")).split())),
                _number(given.get("requirement_number")), _number(given.get("card")),
                bool(given.get("fault"))]
    if tool == "write_cards":
        titles = sorted(_plain(" ".join(str(c.get("title", "")).split()))
                        for c in given.get("cards") or [] if isinstance(c, dict))
        return [titles, _number(given.get("requirement_number")), bool(given.get("fault"))]
    if tool in ("record_requirement", "show_proposal"):
        return [_number(given.get("proposal")), _number(given.get("requirement_number"))]
    if tool == "record_decision":
        return _number(given.get("requirement_number"))
    if tool == "file_documents":
        return [sorted(_plain(str(f.get("name", "")).strip()) for f in given.get("files") or []
                       if isinstance(f, dict)), _number(given.get("card"))]
    if tool == "order_cards":
        return [_number(c) for c in given.get("cards") or []]
    if tool == "reopen_delivery":
        return _number(given.get("what"))
    if tool == "answer_open_question":
        return str(given.get("id") or "").strip()
    if tool == "change_card":
        # WHAT IS WRITTEN, NOT ONLY ON WHICH CARD: a retry that changes what a card waits for after
        # an attempt that changed its text is another write, and was answered "already done"
        waits = given.get("waits_for")
        waits = waits if isinstance(waits, list) else [waits] if waits else None
        return [_number(given.get("number")),
                sorted(k for k in ("title", "objective", "criteria", "out_of_scope")
                       if given.get(k) not in (None, "")),
                None if waits is None else sorted(_number(w).upper() for w in waits
                                                  if _number(w))]
    if tool == "withdraw_requirement":
        return [_number(given.get("number")), str(given.get("replaced") or "").strip().lower()]
    if tool in ("close_card", "send_card_on", "run_tests"):
        return _number(given.get("number"))
    if tool == "start_work":
        return sorted(_number(c) for c in given.get("cards") or [])
    if tool in ("propose_requirement", "remember"):
        return ""
    return given


# ── words ─────────────────────────────────────�

def _plain(text: str) -> str:
    """`text` with no case and no accents."""
    spread = unicodedata.normalize("NFKD", str(text or "").casefold())
    return "".join(c for c in spread if not unicodedata.combining(c))


def moment(at: str) -> datetime | None:
    """The moment `at` names, in UTC; None when it names none. No zone is UTC, as every stamp here
    and in the transcript is."""
    try:
        when = datetime.fromisoformat(str(at or "").strip())
    except ValueError:
        return None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def _each_text(value, change: Callable[[str], str]):
    """`value` with `change` made to every text in it, whatever holds it."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, dict):
        return {name: _each_text(one, change) for name, one in value.items()}
    if isinstance(value, list | tuple):
        return [_each_text(one, change) for one in value]
    return value


# ── files ─────────────────────────────────────�

def _append(path: Path, row: dict, *, sealing: tuple | None = None, make: bool = True) -> None:
    """One row on a line of its own, on the disk before this returns. A line a crash cut is closed
    first, so it costs itself and not the next one."""
    text = json.dumps(row, ensure_ascii=False, default=str)
    if sealing is not None:
        text = sealed.seal(*sealing, text, place="turn-record", make=make)
    line = text.encode("utf-8") + b"\n"
    with path.open("ab+") as out:
        if out.tell():
            out.seek(-1, os.SEEK_END)
            if out.read(1) != b"\n":
                line = b"\n" + line
        out.write(line)
        out.flush()
        os.fsync(out.fileno())


def bare_lines(path: Path) -> int:
    """The lines of a record of calls that rest readable."""
    if not path.is_file():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8", errors="replace").split("\n")
               if line.strip() and not sealed.is_sealed(line))


def seal_lines(path: Path, *, sealing: tuple) -> None:
    """A record written with its lines readable, written again sealed line by line, whole or not
    at all. Only under the home's turn lock. RAISES when a line does not read back."""
    from beeverforge.util.filelock import replace_atomically

    opener = sealed.Opener(*sealing)
    out = []
    for line in path.read_text(encoding="utf-8").split("\n"):
        if line.strip() and not sealed.is_sealed(line):
            plain = line.removeprefix(sealed.ESCAPE)
            line = sealed.seal(*sealing, plain, place="turn-record")
            if opener.text(line, place="turn-record") != plain:
                raise sealed.SealError("a sealed line did not read back")
        out.append(line)
    replace_atomically(path, "\n".join(out))


def _rows(path: Path, *, sealing: tuple | None = None) -> list[dict]:
    """Every row that reads, in order. One that does not (a line a crash cut) is said and left."""
    if not path.exists():
        return []
    found, unread = [], 0
    opener = sealed.Opener(*sealing) if sealing is not None else None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            if opener is not None:      # a plain line, from before, reads as it is
                line = opener.text(line, place="turn-record")
            row = json.loads(line)
        except (ValueError, sealed.Unopenable):
            unread += 1
            continue
        if isinstance(row, dict):
            found.append(row)
    if unread:
        log.warning("BEEVERFORGE_ROLE_ROWS_UNREAD %s: %d line(s) do not read and were left out",
                    path.name, unread)
    return found
