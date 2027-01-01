"""Another pass on a change that waits on the person who asked for it (#448, slice 1).

THE REQUESTER'S "NOT YET" HAD NO DOOR. Measured live on card #1000007, 2026-09-30: the requester
tried the preview and said in the conversation what was still wrong; the product role named the
loose criterion it had written, found the cause and rewrote the two criteria — then said *"I can't
edit the card or its acceptance criteria myself; that has to go back through #1000007 as a
request for changes."* The requester could not do that either. The merge gate's `adjust` was a
floor row an operator alone could press (`actions/base.py`, FLOOR and admin), `correct_card`
refused every card the factory had taken up, and the third pass was refused by a constant.

WHAT THIS MODULE IS: the product side's two words with the job at its merge gate — what the gate
says (`gate_of`) and the answer `adjust` (`send_back`), and the `merge` a requester's acceptance
gives when the look is all that holds it (`answer_gate`, #448 slice 3) — through the one seam
every surface's answer crosses (`view.answer_merge_gate`), on the process's standing loop with the
client the release path keeps (`release._client`, #201: one client per process, not one per
answer). And the LAST gate (#448 slice 4): a change already merged and waiting before the product's
users is sent back from there too (`pass_gate_of`), as a new change of the card (`Gate.merged`,
`send_back(merged=True)`). And
the pure half of drafting the pass from the conversation (`draft_prompt`, `floor`), for the
module to run.

NOTHING HERE DECIDES WHO MAY, OR WHAT THE PERSON IS TOLD. Who may send a card back is the module's
(`ProductModule.send_back`, #384's rule for the card's own controls), and every sentence is the
voice's (`voice.adjust_said`), in the project's language. A reason here is a WORD a sentence is
chosen by, never a sentence.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from beeverforge.contracts.project import ADJUST_PASSES_CEILING
from beeverforge.product.authoring import WriteResult

log = logging.getLogger("beeverforge.product.adjust")

# ── what the gate says ───────────────────────────────────────────────────────────────────────────

#: No job waits on a person for this card: it merged, was closed, never opened a pull request, the
#: factory is landing it on its own, or no job ever ran.
NOT_WAITING = "not_waiting"
#: A pass is rewriting the pull request right now — the answer would land on a diff nobody read.
WORKING = "working"
#: The job waits on a person and cannot hear an answer from here (a run older than the gate).
DEAF = "deaf"
#: Every pass the project allows for one change was spent: a person decides now (#448).
SPENT = "spent"
#: The engine could not be asked — nothing was sent, and nothing changed.
UNREACHABLE = "unreachable"
#: The answer could not be sealed: the deployment's gate key is refused by its credential store
#: (#742). The job may well be waiting — this is not `NOT_WAITING`, and nothing was sent.
KEY_REFUSED = "key_refused"
#: Every reason `Gate.why` and `send_back` may answer. A closed set, so the voice holds a sentence
#: for each and a test walks them (`tests/test_the_requester_asks_for_another_pass.py`).
WHY = frozenset({NOT_WAITING, WORKING, DEAF, SPENT, UNREACHABLE, KEY_REFUSED})


@dataclass(frozen=True)
class Gate:
    """What the job on one card says about its merge gate, as the engine answered it."""

    #: the card the engine was asked about — so a correction admitted "at the gate" is admitted
    #: for THIS card's gate, never another's (`ProductModule.correct_card`)
    card: str = ""
    #: why no pass can be asked for now, one of `WHY` — "" when one can
    why: str = ""
    pr_url: str = ""
    #: the project's budget as the job was started with, and what is left of it — None for a job
    #: whose binary predates the numbers (#448); it is sent the answer, and its own branch decides
    passes: int | None = None
    left: int | None = None
    #: the corrections the factory made on its own, apart from `passes` — None when the job does
    #: not count them apart
    factory: int | None = None
    #: THE LOOK IS THE ONLY THING HOLDING THIS MERGE (#448 slice 3): the job's own word
    #: (`auto_but_for_the_look` on its merge wait), so the requester's acceptance of the head they
    #: tried may answer this gate with `merge` (`product/accept.py`). False for a job that does
    #: not say, which a person merges.
    look_only: bool = False
    #: a product admin may grant one more pass here: a merge gate, below the ceiling. Never a
    #: stop, and never the last gate
    grantable: bool = False
    #: THE CHANGE IS ALREADY MERGED (#448 slice 4): the job waits at the LAST gate, before the
    #: product's users, and another pass is a NEW change of the card from the base — never a pass
    #: on the pull request, which is closed. Said differently to the person (`voice`), and
    #: delivered as the last gate's own answer (`send_back(merged=True)`).
    merged: bool = False

    @property
    def open(self) -> bool:
        """A person is being asked and another pass may be sent."""
        return not self.why


def read(gate: dict | None, *, card: str, deaf: str = "") -> Gate:
    """The merge-wait a job publishes, read as a `Gate` — PURE, so every reason is testable
    without an engine. `deaf` is `view.gate_cannot_hear`'s sentence, asked by the caller that
    holds the engine's module.

    AUTO IS NOT WAITING ON A PERSON: on that path the factory is landing the change on its own
    (`awaiting_merge`'s own docstring), and a "not yet" there has no gate to stand at."""
    if not gate or gate.get("auto"):
        return Gate(card=card, why=NOT_WAITING)
    if gate.get("working"):
        return Gate(card=card, why=WORKING, pr_url=str(gate.get("pr_url") or ""))
    passes, left = _count(gate.get("adjust_passes")), _count(gate.get("adjusts_left"))
    said = dict(card=card, pr_url=str(gate.get("pr_url") or ""), passes=passes, left=left,
                factory=_count(gate.get("factory_passes")),
                look_only=gate.get("auto_but_for_the_look") is True,
                grantable="auto" in gate and (passes or 0) < ADJUST_PASSES_CEILING)
    if deaf:
        return Gate(why=DEAF, **said)
    if left == 0:
        return Gate(why=SPENT, **said)
    return Gate(**said)


def read_release(gate: dict | None, *, card: str) -> Gate:
    """What a job publishes at its LAST gate (`JobWorkflow.release_wait`), read as a `Gate` —
    PURE, like `read`, with its refusals (#448 slice 4): no gate is `NOT_WAITING`, a run that
    cannot hear a "not yet" is `DEAF`, and the project's passes spent is `SPENT`. The budget is
    the merge gate's: one per card, counted across its changes."""
    if not gate:
        return Gate(card=card, why=NOT_WAITING)
    passes, left = _count(gate.get("adjust_passes")), _count(gate.get("adjusts_left"))
    said = dict(card=card, passes=passes, left=left, merged=True,
                factory=_count(gate.get("factory_passes")))
    if gate.get("hears") is not True:
        return Gate(why=DEAF, **said)
    if left == 0:
        return Gate(why=SPENT, **said)
    return Gate(**said)


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def no_such_workflow(exc: BaseException) -> bool:
    """Whether the engine said "no such workflow" — no job ever ran for the card. Read from the
    text for `catalog._looks_missing`'s reason: the SDK raises one `RPCError` for both."""
    blob = f"{type(exc).__name__} {exc}".lower()
    return "not found" in blob or "notfound" in blob


def gate_of(project, card: str) -> Gate:
    """What the job on `card` says about its merge gate — NEVER RAISES: an engine that could not be
    asked is `UNREACHABLE`, and a card no job ever ran for is `NOT_WAITING`."""
    return _gate(project, card, last=False)


def pass_gate_of(project, card: str) -> Gate:
    """THE GATE A PERSON CAN SEND A CARD BACK FROM (#448 slice 4): its merge gate, and — when no
    pull request waits on anybody — the LAST gate, where the change is merged and waits before
    the product's users (`Gate.merged`). NEVER RAISES, as `gate_of`.

    A SIBLING, NOT `gate_of` WIDENED: another pass is the one act both gates take. The requester's
    "that's it" (`accept`) is recorded against what they tried in a pull request's preview, and
    at the last gate there is no pull request to record it on — so it keeps asking `gate_of`."""
    return _gate(project, card, last=True)


def _gate(project, card: str, *, last: bool) -> Gate:
    from beeverforge.contracts.refs import canonical_ref

    name, card = str(getattr(project, "name", "") or ""), canonical_ref(card)

    async def _run() -> Gate:
        from beeverforge.product.release import _client
        from beeverforge.runtime.temporal import view as tv

        client = await _client()
        gate = await tv.merge_gate(client, name, card)
        if not gate and last:
            released = await tv.release_gate(client, name, card)
            # A STOP ON AN OPEN PULL REQUEST that takes words for the builder is a gate too
            gate = None if released else await tv.park_gate(client, name, card)
            if not gate:
                return read_release(released, card=card)
        deaf = tv.gate_cannot_hear(gate) if gate and not gate.get("working") else ""
        return read(gate, card=card, deaf=deaf)

    try:
        from beeverforge.runtime.temporal.standing import from_a_thread

        return from_a_thread(_run)
    except Exception as exc:  # noqa: BLE001 — a person's turn must never see a traceback
        if no_such_workflow(exc):
            # SAID, WITH WHAT WAS MATCHED (#668): this reading turns an engine error into "no job
            # ever ran", and a person is then told nothing waits on them
            log.info("BEEVERFORGE_ADJUST_GATE_NO_JOB project=%s card=#%s — the engine said %r, "
                     "read as no job ever having run for the card", name, card, str(exc)[:200])
            return Gate(card=card, why=NOT_WAITING)
        log.error("BEEVERFORGE_ADJUST_GATE_UNREADABLE project=%s card=#%s (%s) — the merge gate "
                  "could not be read, so no pass was offered or sent", name, card, str(exc)[:200])
        return Gate(card=card, why=UNREACHABLE)


def send_back(project, card: str, *, instruction: str, by: str, merged: bool = False) -> str:
    """Deliver `adjust` with `instruction` to the job on `card` — `""` when it was delivered, else
    the reason it was not (one of `WHY`). NEVER RAISES.

    THROUGH THE SEAM EVERY SURFACE'S ANSWER CROSSES (`view.answer_merge_gate`): it queries the gate
    before signalling, so a stale answer is refused rather than swallowed, it refuses a pass the
    job would refuse (`AdjustsSpent`), and it seals the answer as the panel's (`gate_seal`) — the
    worker refuses an unsealed one.

    `merged` (#448 slice 4): the job waits at its LAST gate (`Gate.merged`), and the pass is a new
    change of the card — delivered as that gate's "not yet" (`view.another_change`), through the
    same three refusals and sealed the same way."""
    if merged:
        return _not_yet(project, card, instruction=instruction, by=by)
    return answer_gate(project, card, answer="adjust", instruction=instruction, by=by)


def _not_yet(project, card: str, *, instruction: str, by: str) -> str:
    """`send_back` at the last gate — `""` when the job was told, else one of `WHY`. Never
    raises."""
    from beeverforge.contracts.refs import canonical_ref

    name, card = str(getattr(project, "name", "") or ""), canonical_ref(card)

    async def _run() -> str:
        from beeverforge import gate_seal
        from beeverforge.product.release import _client
        from beeverforge.runtime.temporal import view as tv

        client = await _client()
        try:
            await tv.another_change(client, name, card, instruction=instruction, by=by)
        except gate_seal.KeyRefused as exc:  # before RuntimeError: it is not "not waiting"
            log.error("BEEVERFORGE_NOT_YET_NOT_SEALED project=%s card=#%s by=%s (%s)", name,
                      card, by, exc)
            return KEY_REFUSED
        except tv.AdjustsSpent:
            return SPENT
        except tv.GateDeaf:
            return DEAF
        except RuntimeError:        # the engine answered: the job is not at its last gate
            return NOT_WAITING
        return ""

    try:
        from beeverforge.runtime.temporal.standing import from_a_thread

        return from_a_thread(_run)
    except Exception as exc:  # noqa: BLE001 — a person's yes must never see a traceback
        if no_such_workflow(exc):
            return NOT_WAITING
        log.error("BEEVERFORGE_NOT_YET_NOT_DELIVERED project=%s card=#%s by=%s (%s) — a person "
                  "sent a merged change back and the job was not told", name, card, by,
                  str(exc)[:200])
        return UNREACHABLE


def answer_gate(project, card: str, *, answer: str, instruction: str = "", by: str) -> str:
    """Deliver one of the merge gate's answers to the job on `card` — `""` when it was delivered,
    else the reason it was not (one of `WHY`). NEVER RAISES. `send_back`'s seam, for every answer
    the product side gives: `adjust` (#448 slice 1) and the `merge` a requester's acceptance gives
    when the look is all that holds it (slice 3, `product/accept.py`)."""
    from beeverforge.contracts.refs import canonical_ref

    name, card = str(getattr(project, "name", "") or ""), canonical_ref(card)
    said = answer

    async def _run() -> str:
        from beeverforge import gate_seal
        from beeverforge.product.release import _client
        from beeverforge.runtime.temporal import view as tv

        client = await _client()
        try:
            await tv.answer_merge_gate(client, name, card, answer=said,
                                       instruction=instruction, by=by)
        except gate_seal.KeyRefused as exc:  # before RuntimeError: it is not "not waiting"
            log.error("BEEVERFORGE_ADJUST_NOT_SEALED project=%s card=#%s answer=%s by=%s (%s)",
                      name, card, said, by, exc)
            return KEY_REFUSED
        except tv.AdjustsSpent:
            return SPENT
        except tv.GateDeaf:
            return DEAF
        except RuntimeError:        # the engine answered: the job is not at its merge gate
            return NOT_WAITING
        return ""

    try:
        from beeverforge.runtime.temporal.standing import from_a_thread

        return from_a_thread(_run)
    except Exception as exc:  # noqa: BLE001 — a person's yes must never see a traceback
        if no_such_workflow(exc):
            return NOT_WAITING
        log.error("BEEVERFORGE_ADJUST_NOT_DELIVERED project=%s card=#%s answer=%s by=%s (%s) — a "
                  "person answered the merge gate and the job was not told", name, card, said, by,
                  str(exc)[:200])
        return UNREACHABLE


# ── the pass, drafted from the conversation (ADR-0054 D1: never from the message alone) ─────────


def grant_pass(project, card: str, *, reason: str, by: str) -> Granted:
    """Grant ONE more pass to the job waiting on `card` with none left (`view.grant_pass`), through
    `answer_gate`'s loop and with its reasons. NEVER RAISES: `why` says why none was granted, or
    that the job did not say (`UNCONFIRMED`). `UNREACHABLE` is only ever a grant that was not
    sent: past the signal `view.grant_pass` answers for itself."""
    from beeverforge.contracts.refs import canonical_ref

    name, card = str(getattr(project, "name", "") or ""), canonical_ref(card)

    async def _run() -> Granted:
        from beeverforge import gate_seal
        from beeverforge.product.release import _client
        from beeverforge.runtime.temporal import view as tv

        client = await _client()
        try:
            gate = await tv.grant_pass(client, name, card, reason=reason, by=by)
        except gate_seal.KeyRefused as exc:  # before RuntimeError: it is not "not waiting"
            log.error("BEEVERFORGE_GRANT_NOT_SEALED project=%s card=#%s by=%s (%s)", name, card,
                      by, exc)
            return Granted(ok=False, why=KEY_REFUSED)
        except tv.NoGrant as exc:
            return Granted(ok=False, why=exc.why, passes=exc.total, ceiling=exc.ceiling)
        return Granted(ok=True, ref=f"#{card}", passes=_count(gate.get("adjust_passes")),
                       granted=_count(gate.get("granted_passes")))

    try:
        from beeverforge.runtime.temporal.standing import from_a_thread

        return from_a_thread(_run)
    except Exception as exc:  # noqa: BLE001 — a person's act must never see a traceback
        if no_such_workflow(exc):
            return Granted(ok=False, why=NOT_WAITING)
        log.error("BEEVERFORGE_GRANT_NOT_DELIVERED project=%s card=#%s by=%s (%s)", name, card,
                  by, str(exc)[:200])
        return Granted(ok=False, why=UNREACHABLE)


@dataclass
class Granted(WriteResult):
    """A grant of one more pass, or why there was none (`why`, and the numbers it is said with)."""

    why: str = ""
    passes: int | None = None
    ceiling: int = ADJUST_PASSES_CEILING
    granted: int | None = None


@dataclass
class Sent(WriteResult):
    """A pass that was sent: which one of how many, and whether the card's bar moved with it.

    THE FACTS, NOT THE SENTENCE, on a `WriteResult` whose `detail` on success keeps the one meaning
    the confirmation path gives it — what did NOT happen (`confirm._unfinished`): a correction whose
    note could not be left. The headline is composed from these by whoever answers the person
    (`headline`), so the conversation and the card say the same thing."""

    pass_number: int | None = None
    passes: int | None = None
    corrected: bool = False
    #: the pass is a NEW change of a card whose last one merged (#448 slice 4)
    merged: bool = False


def headline(sent: Sent, *, instruction: str, language: str | None = None) -> str:
    """What the person reads once the pass is on its way, in their language
    (`voice.adjust_sent`)."""
    from beeverforge.product.voice import adjust_sent

    # READ WITH DEFAULTS: a module that is not this tree's (an add-on's, a double) answers a plain
    # `WriteResult`, and the person is then told the pass went, without its count
    return adjust_sent(ref=getattr(sent, "ref", ""), instruction=instruction,
                       number=getattr(sent, "pass_number", None),
                       passes=getattr(sent, "passes", None),
                       corrected=bool(getattr(sent, "corrected", False)), language=language,
                       merged=bool(getattr(sent, "merged", False)))
