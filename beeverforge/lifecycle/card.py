"""The card's one door: `transition` (ADR-0055 D1).

    transition(project, card, event, *, by, why, facts)  ->  Transition

THE ONLY WAY A CARD CHANGES STATE — for the events a slice has moved through it. In order:

  1. the card's record is read, and THE SAME EVENT ARRIVING AGAIN (a retried request, a double
     click) is answered from its own row: nothing is decided twice, and a retry is never refused
     for a transition that in fact succeeded (D5, the event id first);
  2. the card is read where it is (`Ports.seen`) and `allowed` is asked: a refused transition
     changes nothing and says why, in the project's language (D2). A change somebody made in the
     vendor's own interface (`by=OBSERVED`, D8) is judged against where the record last placed
     the card instead, since the tracker already shows the change, and what follows it writes
     nothing to the card (`table.consequences`). The requester's loop past the pull request
     (`table.READ_FROM_THE_RECORD`, #448 slice 6) is judged where the RECORD says a held card is
     when its column cannot — merged, or at a stage (`_merged_or_staged`);
  3. `act`, when the caller has one, runs — the engine's half of a person's decision (a signal to
     a parked job, a merge gate's answer, a terminate). Its refusal is the caller's to return, and
     nothing is recorded or applied;
  4. the transition is recorded at the card's next sequence number, ONLY IF NO OTHER TRANSITION
     TOOK IT; a writer that lost the race reads the card again and decides again, against what the
     winner made true (D5, the sequence number second);
  5. what the table says follows is applied through the ports, each outcome recorded, and what
     failed is the hourly sweep's to converge (`executor.converge`).

A STORE THAT CANNOT KEEP THE RECORD DOES NOT STOP A PERSON'S DECISION. The record is refused for
it by name (`record.keyed_sink`), and the transition is applied unrecorded and says so
(`Transition.recorded`). A deployment with no metrics store at all has no ledger and no record of
anything, and refusing every close there would be a worse failure than the record it cannot keep.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace

from beeverforge.lifecycle import executor, record
from beeverforge.lifecycle.table import (
    MOVES_NOTHING,
    OBSERVED,
    READ_FROM_THE_RECORD,
    CardEvent,
    State,
    after,
    allowed,
    consequences,
    name_of,
)

#: The states a card is in once it is no longer open — what an observed reopen is judged from. A
#: `delivered` card is closed on every row since #413 (the local row's Done closes it as well).
_NOT_OPEN = frozenset({State.CLOSED, State.REMOVED, State.DELIVERED})

#: The states a card is in when the forge closed it before the workflow saw its pull request merge.
_CLOSED_BEFORE_THE_MERGE_WAS_SEEN = frozenset({State.CLOSED, State.DELIVERED})

log = logging.getLogger("beeverforge.lifecycle.card")

#: How many times a writer that lost the race for a card's next number reads and decides again.
_RACES = 3


@dataclass(frozen=True)
class Transition:
    """What the door did with one event. `refused` is the sentence when nothing changed; `answer`
    is the caller's `act`'s own refusal, returned untouched when the engine said no."""

    card: str
    event: CardEvent
    event_id: str = ""
    seq: int = 0
    before: State | None = None
    after: State | None = None
    effects: tuple[tuple[str, str], ...] = ()
    refused: str = ""
    #: `refused` because the door could not READ the card or its board (`Seen.unread`): a
    #: failure the caller reports as one, never a refusal by the card's state (#908)
    unread: bool = False
    answer: object = None
    recorded: bool = False
    replayed: bool = False
    facts: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.refused and self.answer is None

    def outcome(self, kind: str) -> str:
        """The outcome of the first effect whose name starts with `kind` (`close`, `tell`, …)."""
        return next((o for n, o in self.effects if n.split(":")[0] == kind), "")

    @property
    def failed(self) -> list[str]:
        return [f"{n}: {o}" for n, o in self.effects if o.startswith(executor.FAILED)]


def _event_id(project_name: str, card: str, event: CardEvent, seq: int) -> str:
    """The id of a decision about `card` at its `seq`-th transition — two clicks on one button
    before either landed carry the same one, and are one transition."""
    digest = hashlib.sha256(f"{project_name}|{card}|{event.value}|{seq}".encode()).hexdigest()
    return f"{event.value}-{digest[:20]}"


_UNRECORDED_SAID: set[str] = set()


def _sink(ports):
    try:
        return ports.sink()
    except record.Unrecordable as exc:
        if ports.name not in _UNRECORDED_SAID:
            _UNRECORDED_SAID.add(ports.name)
            log.warning("BEEVERFORGE_CARD_RECORD_REFUSED project=%s — %s; a card's transitions "
                        "are applied unrecorded here, and the sweep has nothing to converge",
                        ports.name, exc)
        return None


#: Where a delivery that carries its proof is taken from, besides where the factory holds a card.
_WHERE_A_PROOF_DELIVERS = frozenset({State.BACKLOG, State.TODO})


def _proven(facts: Mapping[str, object] | None) -> bool:
    """Whether `facts` carry a later green run's proof that it contains the card's merge:
    `deploy = {status: "success", run_sha, merge_sha}` as `later_deploy.Proof.facts` writes it."""
    deploy = (facts or {}).get("deploy")
    return (isinstance(deploy, Mapping) and str(deploy.get("status") or "") == "success"
            and bool(str(deploy.get("run_sha") or "").strip())
            and bool(str(deploy.get("merge_sha") or "").strip()))


def transition(project, card: str, event: CardEvent, *, by: str, why: str = "",
               facts: Mapping[str, object] | None = None, event_id: str = "",
               act: Callable[[], object] | None = None, tracker=None, board=None,
               columns: dict[str, str] | None = None, ports=None,
               publish: bool = True) -> Transition:
    """Move `card` through `event`, decided by `by` because `why`. See the module for the order.
    Never raises: a refusal is a `Transition` with `refused`, and a port that failed is an outcome
    the sweep converges."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle.ports import Ports, Seen
    from beeverforge.product.voice import card_note, card_raced, card_refused

    card = canonical_ref(card)
    event = CardEvent(event)
    observed = by == OBSERVED
    ports = ports or Ports(project, tracker=tracker, board=board, columns=columns)
    language = getattr(project, "language", None)
    sink = _sink(ports)
    first_id = event_id
    acted = False
    races, asked = 0, card
    while races < _RACES:
        history = record.History()
        if sink is not None:
            try:
                history = record.read(sink, ports.name, card)
            except Exception as exc:  # noqa: BLE001 — an unread history is not an empty one
                log.error("BEEVERFORGE_CARD_RECORD_UNREAD project=%s card=%s — %s; this "
                          "transition is applied unrecorded", ports.name, card, exc)
                sink = None
        this_id = event_id or _event_id(ports.name, card, event, history.next_seq)
        first_id = first_id or this_id
        again = history.by_event_id(first_id)
        if again is not None:
            return Transition(card=card, event=event, event_id=again.event_id, seq=again.seq,
                              before=_state(again.before), after=_state(again.after),
                              effects=tuple((n, again.outcome(i))
                                            for i, n in enumerate(again.effects)),
                              recorded=True, replayed=True, facts=dict(again.facts))
        seen = ports.seen(card)
        if seen.ref and seen.ref != card and card == asked:
            # A KEY TYPED IN LOWERCASE IS THE SAME CARD (#108): the board files `dar-2` as
            # `DAR-2`, and its record is `DAR-2`'s — read again under that one spelling, which
            # this is not a race for. Once only, for the ref the caller asked about
            card = seen.ref
            first_id = event_id
            continue
        if seen.unread and event is CardEvent.FILED and (facts or {}).get("just_filed"):
            # A CARD WRITTEN A MOMENT AGO IS OPEN AND ON NO COLUMN, whatever a tracker that does
            # not answer would say: recorded all the same, so that a placement the forge refuses
            # now is one the hourly round makes again (#951)
            seen = Seen(state=None)
        if seen.cannot_tell:
            return Transition(card=card, event=event, refused=seen.cannot_tell,
                              unread=seen.unread)
        if observed:
            # WHAT THE PLATFORM LAST KNEW, NOT WHAT THE TRACKER SHOWS NOW (D8): the tracker already
            # shows the change, so asked of it a close would be refused as the close of a closed
            # card. The record's latest MOVE says where the card was — never a promise, which moves
            # nothing (#414); with no move recorded, the sweep's own reading of what was promised
            # about it (`facts["before"]`)
            latest = history.latest_move
            seen = replace(seen, state=_state(latest.after) if latest is not None else
                           _state(str((facts or {}).get("before") or "")))
            seen = replace(seen, open=seen.state not in _NOT_OPEN)
        elif event in READ_FROM_THE_RECORD:
            seen = replace(seen, state=_merged_or_staged(seen.state, history))
        refusal = allowed(seen.state, event, open_card=seen.open)
        late = (refusal is not None and event is CardEvent.MERGED
                and seen.state in _CLOSED_BEFORE_THE_MERGE_WAS_SEEN
                and "stages_follow" in (facts or {}) and bool((facts or {}).get("pr_url")))
        if late:
            # THE FORGE CLOSED THE ISSUE BEFORE THE WORKFLOW SAW THE MERGE (#609): a pull request
            # merged by hand closes the card it says it fixes. The job's telling — the one hand of
            # `merged` keyed by its pull request — is still recorded, once, and what the forge
            # already wrote to the card is not written again. The box's and the settle's `merged`
            # are not this and stay refused
            refusal = None
        if (refusal is not None and event is CardEvent.DELIVERED and not observed
                and not seen.open and seen.state is State.DELIVERED
                and not _delivery_written(history)):
            # THE FORGE CLOSED THE CARD AT THE MERGE, BEFORE IT WAS DELIVERED HERE (#1468): the
            # pull request's closing word closes the issue, and nothing moved the card on its
            # board or announced it. A card closed as finished is not yet one that was settled
            refusal = None
        if (refusal is not None and event is CardEvent.REORDERED
                and seen.state is State.RUNNING and (facts or {}).get("settled")):
            # A CARD A WORK COLUMN HOLDS WITH NO JOB BEHIND IT (`card_state.settle`, which sets
            # `settled` only on a state the engine found stranded): its real state is the backlog.
            # Any other move out of In progress or In review stays refused, because a job holds
            # that card and a drag would leave it running with nothing telling it
            refusal = None
        if (refusal is not None and event is CardEvent.DELIVERED
                and seen.state in _WHERE_A_PROOF_DELIVERS and _proven(facts)):
            # A DELIVERY THAT CARRIES ITS PROOF (seen on a deployment): a card merged before the
            # record existed, moved off its park as "not started", sits in the Backlog — and a
            # later green run of its pipeline contains its merge. The proof (`later_deploy.Proof`:
            # the run, its commit, the merge it contains) is the fact the table's HELD stands in
            # for; nothing without it is delivered from there — a person's move never carries one
            refusal = None
        if refusal is not None and acted and seen.state is after(event, {**(facts or {}),
                                                                        "before": ""}):
            # THE ENGINE ACTED, AND THE JOB'S OWN ENDING GOT THERE FIRST: a person's skip signals
            # the job, whose settle can record before this row does (#413). The card is already
            # where this decision leaves it — the decision stands, and nothing is applied twice.
            return Transition(card=card, event=event, before=seen.state, after=seen.state)
        if refusal is not None:
            if acted:
                log.error("BEEVERFORGE_CARD_ACTED_UNRECORDED project=%s card=%s event=%s — the "
                          "engine acted, and a transition recorded meanwhile makes this one "
                          "refused", ports.name, card, event.value)
            return Transition(card=card, event=event, before=seen.state, refused=card_refused(
                event.value, state=(seen.state.value if seen.state else ""), ref=card,
                language=language, column=seen.column))
        if event is CardEvent.PROMOTED and not observed:
            # A CARD OF A REPOSITORY NO JOB OF THIS BOARD CAN WORK IS NOT QUEUED (#665, #1288):
            # one its product does not declare, or any other than the project's own on a board
            # that keeps every card in one place
            from beeverforge.runtime import card_repo

            held = card_repo.not_run_here(project, getattr(seen, "belongs_to", ""))
            if held is not None:
                return Transition(card=card, event=event, before=seen.state,
                                  unread=held.kind == card_repo.UNREAD,
                                  refused=card_repo.said(project, held, ref=card, door="queue",
                                                         language=language))
        if act is not None and not acted:
            answer = act()
            if answer is not None:
                return Transition(card=card, event=event, before=seen.state, answer=answer)
            acted = True
        known = dict(facts or {})
        # where the card was, for the rows whose consequences turn on it (`question_answered`)
        known["before"] = seen.state.value if seen.state else ""
        if observed:
            known["observed"] = True
        if late:
            known["late"] = True
        if event is not CardEvent.SIZED:
            known.setdefault("title", seen.title)
            known.setdefault("opened_by", seen.opened_by)
            # WHERE THE REQUESTER ASKED, READ BEFORE ANYTHING IS APPLIED: the card's delivery
            # loop says it, and a cancellation closes that loop — a telling applied after it, or
            # by the sweep an hour later, would find nobody's conversation and say it to the room
            known.setdefault("conversation", ports.asked_in(card))
            if "note" not in known:  # the caller's own words win, and only then is one composed
                known["note"] = card_note(event.value, who=by, why=why, language=language)
        effects = consequences(event, known)
        lands = after(event, known)
        row = record.Row(card=card, seq=history.next_seq, event_id=this_id, event=event.value,
                         by=by, why=why, before=seen.state.value if seen.state else "",
                         after=lands.value if lands else "",
                         effects=tuple(name_of(e) for e in effects), facts=known)
        recorded = False
        if sink is not None:
            try:
                if not record.write(sink, ports.name, row):
                    races += 1
                    continue          # another transition took this number: read, decide again
                recorded = True
            except Exception as exc:  # noqa: BLE001 — the decision stands; only its record failed
                log.error("BEEVERFORGE_CARD_RECORD_UNWRITTEN project=%s card=%s event=%s — %s; "
                          "applied unrecorded", ports.name, card, event.value, exc)
                sink = None
        done = executor.apply(ports, row, effects, sink=sink if recorded else None)
        if recorded or done:
            # A WRITE OF THE RUNNING TURN'S, when there is one (#1016): the card moved, or its
            # record was written, whoever asked
            from beeverforge.product import stop

            stop.wrote()
        if publish:     # one action made of several moves publishes once, at its last
            _publish_the_board(ports)
        # WHAT THE CARD WAS BLOCKED ON IS SETTLED WHEN IT MOVES ON (K4): its open needs-action
        # conversations, at the door, the moment the move is applied — never on a poll
        _settle_what_it_blocked(project, card, event, by=by, facts=known, language=language)
        return Transition(card=card, event=event, event_id=this_id, seq=row.seq,
                          before=seen.state, after=lands, effects=tuple(done),
                          recorded=recorded, facts=known)
    return Transition(card=card, event=event, refused=card_raced(ref=card, language=language))


def would_refuse(project, card: str, event: CardEvent, *, tracker=None) -> Transition | None:
    """What the door would refuse `event` on `card` with, as the board holds the card now: None
    when it would take it. IT READS AND NOTHING ELSE. For a caller whose event is written later by
    somebody else and who must not start what could not be recorded (`ProductModule.grant_pass`:
    the job records). Not for an event judged from the card's record (`READ_FROM_THE_RECORD`,
    `OBSERVED`), which this does not read."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.product.voice import card_refused

    card = canonical_ref(card)
    seen = Ports(project, tracker=tracker).seen(card)
    card = seen.ref or card
    if seen.cannot_tell:
        return Transition(card=card, event=event, refused=seen.cannot_tell, unread=seen.unread)
    if allowed(seen.state, event, open_card=seen.open) is None:
        return None
    return Transition(card=card, event=event, before=seen.state, refused=card_refused(
        event.value, state=(seen.state.value if seen.state else ""), ref=card,
        language=getattr(project, "language", None), column=seen.column))


def _delivery_written(history: record.History) -> bool:
    """Whether the platform already wrote `history`'s card as finished: its last move is a
    delivery, or a close somebody made through the platform. A close SEEN on the vendor's screen
    wrote nothing to the board (`table.consequences`)."""
    latest = history.latest_move
    return latest is not None and (latest.event == CardEvent.DELIVERED
                                   or (latest.event == CardEvent.CLOSED and latest.by != OBSERVED))


def record_refused(project, card: str, event: CardEvent, reason: str, *, by: str,
                   event_id: str) -> bool:
    """A move the door refused, with its reason, on the card's record (#1468). It moves nothing
    (`MOVES_NOTHING`). Never raises: False when it could not be written, which is logged."""
    from beeverforge.contracts.refs import canonical_ref

    card, name = canonical_ref(card), str(getattr(project, "name", "") or "")
    try:
        sink = record.keyed_sink()
        for _ in range(_RACES):
            history = record.read(sink, name, card)
            if history.by_event_id(event_id) is not None:
                return True
            if record.write(sink, name, record.Row(
                    card=card, seq=history.next_seq, event_id=event_id,
                    event=CardEvent.MOVE_REFUSED.value, by=by, why=reason,
                    facts={"event": CardEvent(event).value, "reason": reason})):
                return True
    except Exception as exc:  # noqa: BLE001 — the settle stands; the log carries the reason
        log.warning("BEEVERFORGE_CARD_REFUSAL_UNRECORDED project=%s card=%s — %s", name, card, exc)
    return False


def _settle_what_it_blocked(project, card: str, event: CardEvent, *, by: str, facts,
                            language) -> None:
    """The card's open needs-action conversations, settled when `event` moved it on
    (`action_sessions.after_the_card_moved`). Never raises: the move stands."""
    try:
        from beeverforge.product import action_sessions

        if action_sessions.moved_on(event, facts, by=by):
            action_sessions.after_the_card_moved(project, card, event, by=by, facts=facts,
                                                 language=language)
    except Exception as exc:  # noqa: BLE001 — the transition is applied; the log says the rest
        log.warning("BEEVERFORGE_NEEDS_ACTION_NOT_SETTLED card=%s event=%s (%s)", card,
                    event.value, str(exc)[:160])


def _publish_the_board(ports) -> None:
    """THE BOARD AFTER AN ACTION (#640): the card moved, so the board is read once and published
    through the sink if its hash changed — whatever the cadence. The ports that own a project's
    board say how (`Ports.publish_board`); a fake without it publishes nothing. The read is
    SCHEDULED, not run here: the transition has already made its own state changes and returns them
    before a tracker round trip is made, so the door's order is the one it had. Never raises."""
    publish = getattr(ports, "publish_board", None)
    if not callable(publish):
        return
    try:
        from beeverforge.observability import board_publication

        board_publication.schedule(str(ports.name), publish)
    except Exception as exc:  # telemetry never fails the action it describes
        log.warning("BEEVERFORGE_BOARD_PUBLICATION project=%s — %s: %s", ports.name,
                    type(exc).__name__, str(exc)[:160])


def _state(value: str) -> State | None:
    try:
        return State(value) if value else None
    except ValueError:
        return None


#: The states a column cannot tell apart from a merged or staged card (`table.BY_COLUMN`), and the
#: two the record can say instead.
_A_COLUMN_CANNOT_TELL = frozenset({State.RUNNING, State.WAITING_ON_A_PERSON})
_ONLY_THE_RECORD_SAYS = frozenset({State.MERGED, State.STAGED})


def _merged_or_staged(state: State | None, history: record.History) -> State | None:
    """WHERE THE RECORD SAYS A HELD CARD IS, when its column cannot (#448 slice 6, ADR-0055 D2
    amended 2026-10-05). A merged card sits In review like one under review, and a production gate
    in Needs Action like any park; so for the requester's loop past the pull request
    (`READ_FROM_THE_RECORD`) a column reading `running` or `waiting_on_a_person` is refined by the
    card's latest MOVE when that move left it merged or staged. With no record — a store that
    cannot keep one, or a card nothing recorded — the column stands."""
    latest = history.latest_move
    if state not in _A_COLUMN_CANNOT_TELL or latest is None:
        return state
    said = _state(latest.after)
    return said if said in _ONLY_THE_RECORD_SAYS else state


#: The endings that leave a card in the backlog with its promise still open (D10).
_STOPPED_THERE = frozenset({CardEvent.DISCARDED.value, CardEvent.SKIPPED.value,
                            CardEvent.STOPPED.value})


def a_job_began(project, card: str) -> bool:
    """Whether a job has begun on `card` since the card was last placed. THE BOARD SAYS IT LATER:
    a card just picked up stands in the queue's column until its job writes its first mark. Raises
    when the record cannot be read: not known is not "nothing has begun"."""
    from beeverforge.contracts.refs import canonical_ref

    rows = record.read(record.keyed_sink(), getattr(project, "name", "") or "",
                       canonical_ref(card)).rows
    last = next((r for r in reversed(rows)
                 if r.event == CardEvent.PICKED_UP or r.event not in MOVES_NOTHING), None)
    return last is not None and last.event == CardEvent.PICKED_UP


def back_in_the_backlog(project, card: str) -> bool:
    """Whether `card` is in the backlog because a person ended the work on it — its record's latest
    MOVE is a discard, a skip or a stop — rather than because it was filed there and nobody has
    started it. A promise after it moves nothing (#414): a stopped card a requirement reused is
    still one whose work stopped. False when the record cannot say: "the work stopped" is a claim,
    and a card nobody can account for is not said to have one."""
    from beeverforge.contracts.refs import canonical_ref

    try:
        latest = record.read(record.keyed_sink(), getattr(project, "name", "") or "",
                             canonical_ref(card)).latest_move
    except Exception:  # noqa: BLE001 — see the docstring: unknown is not "stopped"
        log.info("could not read #%s's record to tell why it is in the backlog", card,
                 exc_info=True)
        return False
    return latest is not None and latest.event in _STOPPED_THERE
