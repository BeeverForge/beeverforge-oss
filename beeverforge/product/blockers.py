"""Everything that holds a product's work, one item per cause, each with who acts on it now.

SEEN ON A DEPLOYMENT: a card stopped for three days held its project's only lane, twenty-six parts
of eight requirements were never cards, ninety cards waited on titles no card has, eleven notices
to the operators had no answer — and the product owner's list of what needed somebody said nothing
was there. Each was somewhere: the floor, a card, a requirement's row, the project's messages.

THE LIST IS READ, NEVER WRITTEN (`of`). Each source below derives its blockers from the facts that
already exist, every time it is asked: a cause that is gone is gone from the list, so nothing has to
be closed, and nothing in it can be stale. The one thing written is what no fact holds: an action
somebody outside has to do (`product/outside.py`).

ONE CAUSE IS ONE ITEM, with the cards it holds: sources that see the same cause answer the same
`key`, and are joined (`_joined`) — a parked card and the conversation that asks about it are one.

THREE GROUPS, by who acts now:

  you      a decision of whoever reads it, with an act they may take, or the conversation to answer;
  handled  the factory or the Tech Lead is on it: what it is doing, and when it tries again;
  others   somebody else has to act: who, and a text ready to send them.

A PERSON WITH PRODUCT ACCESS READS ALL OF IT; an act keeps its own permission. One the reader may
not take says who may (`acts[].may`, `who_may`), and an item whose every act is somebody else's is
not "you" (`_placed`).

WHAT COULD NOT BE READ IS NAMED (`Read.unread`): "nothing is blocked" is said only when it is empty
and so is the list (`Read.nothing`). `of` NEVER RAISES: one source that failed never hides another.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import cached_property

from beeverforge.contracts import stop as stops
from beeverforge.contracts.tech_lead import is_a_session
from beeverforge.runtime.temporal.vocabulary import ITS_TURN, the_lead_has_it
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.product.blockers")

YOU, HANDLED, OTHERS = "you", "handled", "others"
GROUPS = (YOU, HANDLED, OTHERS)

#: How much of a job's own words one item shows.
SHOWN = 300
#: The log line of a source that could not be read.
UNREAD = "BEEVERFORGE_BLOCKERS_UNREAD"


@dataclass(frozen=True)
class Blocker:
    """One cause that holds work."""

    key: str                                     # stable per cause
    group: str                                   # YOU | HANDLED | OTHERS
    what: str                                    # what is stopped, in business words
    why: str = ""                                # one sentence
    card: str = ""
    requirement: str = ""
    holds: tuple[str, ...] = ()                  # the cards that wait behind it
    lane: bool = False                           # it has the full lane's place: nothing else starts
    since: str = ""                              # ISO
    who: str = ""                                # who acts now
    next: str = ""                               # what happens next and when; "" when a person must
    #: `{act, params, label, confirm, asks, may, who_may}`: a row of the catalogue; `confirm` is
    #: said before it is done, `asks` is None or `{field, label}` for words of the person's, which
    #: go into `params[field]`, and `who_may` names who has the permission when `may` is False
    acts: tuple[dict, ...] = ()
    thread: str = ""                             # the conversation that asks about it, "" for none
    forward: str = ""                            # the text ready to send, for OTHERS
    id: str = ""                                 # the written item's own id (`product/outside.py`)
    source: str = ""                             # which reader found it
    stop: str = ""                               # a stopped job's code (`contracts/stop.py`)


@dataclass(frozen=True)
class Read:
    """What one read found, and the sources that could not be read (`SOURCES`' names)."""

    items: list[Blocker] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)
    #: how many jobs of the project stopped on each kind of stop (`contracts.stop.counted`)
    stops: dict[str, int] = field(default_factory=dict)

    @property
    def nothing(self) -> bool:
        """Nothing is blocked — known, not assumed."""
        return not self.items and not self.unread

    @property
    def counts(self) -> dict[str, int]:
        return {g: sum(i.group == g for i in self.items) for g in GROUPS}

    def as_data(self, language: str | None = None) -> dict:
        """The catalogue's answer."""
        return {"items": [asdict(i) for i in self.items], "unread": list(self.unread),
                "unread_said": [_words(language)["unread"][u] for u in self.unread],
                "counts": self.counts, "stops": dict(self.stops)}


class CouldNotRead(RuntimeError):
    """A fact a source needs could not be read. `what` is the source it is named by."""

    def __init__(self, what: str, why: object = ""):
        super().__init__(f"{what}: {why}")
        self.what = what


# ── the facts the sources share, each read once ────────────────────────────────────────────────

class Facts:
    """What one read is made of. Each fact is read when a source first asks for it; one that could
    not be read raises `CouldNotRead` by its own name, every time."""

    def __init__(self, project, *, jobs: list[dict] | None, language: str | None, by,
                 repositories: dict[str, str] | None = None):
        self.project, self.by, self.repositories = project, by, repositories or {}
        self.name = str(getattr(project, "name", "") or "")
        self.language = language or str(getattr(project, "language", "") or "en")
        self.words = _words(self.language)
        self._given = jobs
        self.unread: list[str] = []

    def could_not(self, what: str, why: object) -> None:
        if what not in self.unread:
            self.unread.append(what)
            log.warning("%s project=%s source=%s (%s)", UNREAD, self.name, what, str(why)[:200])

    @cached_property
    def jobs(self) -> list[dict]:
        """The project's live jobs; one at a merge that has happened is said as merged."""
        from beeverforge.runtime import card_state

        if self._given is None:
            raise CouldNotRead("jobs", "the engine's jobs could not be listed")
        return [r for r in card_state.read_now(self.project, self._given)
                if r.get("project") == self.name and r.get("status") == "running"
                and r.get("issue") not in (None, "")]

    @cached_property
    def _board(self):
        from beeverforge.product.board import read_board

        try:
            tickets, error = read_board(self.project, limit=0)
        except Exception as exc:  # noqa: BLE001 — named by the source that asked
            return None, str(exc)
        return (None, error) if error else (tickets, "")

    @property
    def tickets(self) -> list:
        found, error = self._board
        if found is None:
            raise CouldNotRead("board", error)
        return found

    @cached_property
    def tracker(self):
        from beeverforge.techlead.conversation import tracker_for

        return tracker_for(self.project)

    @cached_property
    def loops(self) -> list:
        """The ledger's rows; unreadable is never empty."""
        from beeverforge.memory import store

        try:
            return list(store.read(self.name, strict=True))
        except Exception as exc:  # noqa: BLE001 — named by the source that asked
            raise CouldNotRead("ledger", exc) from exc

    @cached_property
    def corpus(self):
        """The product's requirements, or None when they cannot be read, said in the log: what a
        requirement's status settles is then not applied, and the list shows what it always did."""
        from beeverforge.techlead import sight

        try:
            ctx = sight._product_context(self.project)
            if getattr(ctx, "available", False):
                return ctx.corpus
            if getattr(getattr(ctx, "link", None), "kind", "") != "off":
                log.warning("%s project=%s source=requirements (%s)", UNREAD, self.name,
                            str(getattr(ctx, "reason", ""))[:200])
        except Exception as exc:  # noqa: BLE001 — named, and the list is whole
            log.warning("%s project=%s source=requirements (%s)", UNREAD, self.name, str(exc)[:200])
        return None

    @cached_property
    def retired(self) -> dict:
        """`{requirement: Retired}` for the requirements out of force (`unfiled.retirement`): they
        ask nobody for their parts."""
        from beeverforge.product import unfiled

        return {} if self.corpus is None else unfiled.retired_of(self.corpus)

    @cached_property
    def known(self):
        """`unfiled_waits.known_to` over the requirements, None when they cannot be read."""
        from beeverforge.product.unfiled_waits import known_to

        return None if self.corpus is None else known_to(self.corpus)

    @cached_property
    def _whole_titles(self) -> set[str]:
        """The whole titles of the cards filed under a shortened one."""
        from beeverforge.contracts.waiting import as_titled, whole_title_in

        return {as_titled(w) for t in self.tickets if (w := whole_title_in(t.body or ""))}

    @cached_property
    def _titles(self) -> dict[str, str]:
        return {str(t.number): str(t.title or "").strip() for t in self.tickets}

    def named(self, card: str, title: str = "") -> str:
        """A card in business words: its title, and its number."""
        from beeverforge.contracts.refs import ref_label

        if not title:
            try:
                title = self._titles.get(card, "")
            except CouldNotRead as exc:
                self.could_not(exc.what, exc)
        return f"“{title}” ({ref_label(card)})" if title else ref_label(card)

    @cached_property
    def _behind(self) -> dict[str, list[str]]:
        """`{card: the cards that wait for it}`, each as the board names it."""
        from beeverforge.runtime import circles

        repo = circles.repo_of(self.project)
        shown = {circles.key(t.number, repo): str(t.number) for t in self.tickets}
        out: dict[str, list[str]] = {}
        for card, waits in circles.of_the_board(self.tickets, default_repo=repo).items():
            for waited in waits:
                out.setdefault(shown.get(waited, waited), []).append(shown.get(card, card))
        return out

    def over(self, card: str) -> bool:
        """Whether the board holds `card` closed. One it could not be asked about is not over."""
        try:
            return any(str(t.number) == card and t.state == "closed" for t in self.tickets)
        except CouldNotRead as exc:
            self.could_not(exc.what, exc)
            return False

    def a_card(self, title: str) -> bool:
        """Whether a card of the board carries `title`, or a title it is the beginning of: a
        breakdown's older record cut the long ones."""
        from beeverforge.contracts.waiting import as_titled

        wanted = as_titled(title)
        try:
            return bool(wanted) and (
                any(as_titled(t).startswith(wanted) for t in self._titles.values())
                or wanted in self._whole_titles)
        except CouldNotRead as exc:
            self.could_not(exc.what, exc)
            return False

    def behind(self, *cards: str) -> list[str]:
        """Every open card that waits for one of `cards`, directly or down a chain. `[]`, said as
        unread, when the board could not be read."""
        try:
            graph = self._behind
        except CouldNotRead as exc:
            self.could_not(exc.what, exc)
            return []
        found: list[str] = []
        todo = list(cards)
        for at in todo:
            for then in graph.get(at, ()):
                if then not in found and then not in cards:
                    found.append(then)
                    todo.append(then)
        return found

    @cached_property
    def answered(self) -> set[str]:
        """The cards whose stop a person answered and whose job the next round sends back to work
        (`RESUME_DUE`). Unread is said, and then the card is listed as it stands."""
        from beeverforge.contracts.refs import canonical_ref
        from beeverforge.memory.ledger import RESUME_DUE

        try:
            return {canonical_ref(x.subject) for x in self.open_loops(RESUME_DUE)}
        except CouldNotRead as exc:
            self.could_not(exc.what, exc)
            return set()

    @cached_property
    def lane(self) -> dict:
        from beeverforge.techlead import sight

        return sight.lane_of(self.project, self.jobs) or {}

    @cached_property
    def queue(self):
        """The queue as the pickup starts it (`sight.queue`), its cards out of the board read."""
        from beeverforge.techlead import sight

        _ = self.tickets        # a board that could not be read is said as the board
        found = sight.queue(self.project, from_the_board=True)
        if found.cards is None:
            raise CouldNotRead("queue", found.why)
        if found.why:
            self.could_not("queue", found.why)
        return found

    def open_loops(self, kind: str) -> list:
        from beeverforge.memory.ledger import waiting

        return waiting(self.loops, kind=kind)

    # ── who may ────────────────────────────────────────────────────────────────────────────────

    @property
    def operators(self) -> str:
        from beeverforge.identity.people import as_people

        names = as_people(getattr(self.project, "admins", None) or [])
        return ", ".join(names) or self.words["operators"]

    @property
    def approvers(self) -> str:
        from beeverforge.product.module import approvers_of

        return ", ".join(approvers_of(self.project)) or self.words["approvers"]

    @cached_property
    def admin(self) -> bool:
        """Whether the reader is a product admin."""
        from beeverforge.product.module import may_act

        return bool(getattr(self.by, "id", "")) and may_act(
            self.project, self.by.id, via=getattr(self.by, "via", "") or "api")

    @cached_property
    def identity(self) -> str:
        """The reader's name on the tracker, `""` when it is not known."""
        return _tracker_identity(self)

    @cached_property
    def operator(self) -> bool:
        """Whether the reader may run the floor."""
        from beeverforge.actions.base import FLOOR

        return (self.by is not None and self.by.has_role("operator")
                and self.by.may_enter(FLOOR))

    def act(self, name: str, *, label: str, confirm: str = "", asks: dict | None = None,
            **params) -> dict:
        """One act of a blocker. WHO MAY IS THE ROW'S OWN ANSWER, asked here only to say it: the
        row asks again when it runs."""
        floor = name not in _OF_THE_PRODUCT
        may = self.operator if floor else (
            self.admin or name in _ANYBODYS or (self.operator and name in _VOUCHED_FOR))
        return {"act": name, "params": {"project": self.name, **params},
                "label": self.words["act"][label],
                "confirm": self.words["confirm"][confirm] if confirm else "",
                "asks": ({"field": asks["field"], "label": self.words["ask"][asks["label"]]}
                         if asks else None),
                "may": bool(may),
                "who_may": "" if may else self.operators if floor else self.approvers}


#: The rows of the product's own page a blocker offers; any other is the floor's.
_OF_THE_PRODUCT = frozenset({
    "product_say", "product_resume_parked", "product_adjust", "product_break_down",
    "product_release",
    "product_correct_split", "product_outside_done", "product_outside_ask_again"})
#: …the ones an operator is vouched for on (`ProductModule.may_resume_parked`, `may_send_back`), and
#: the one anybody who reads the product may take: asking again decides nothing.
_VOUCHED_FOR = frozenset({"product_resume_parked", "product_adjust", "product_outside_done"})
_ANYBODYS = frozenset({"product_outside_ask_again"})


# ── the sources ────────────────────────────────────────────────────────────────────────────────

def _jobs(f: Facts) -> Iterable[Blocker]:
    """The jobs that wait: on a person, on a clock, or on nothing that can come — and the ones
    the factory or the Tech Lead is settling by itself (`action.acting`)."""
    from beeverforge.floor.ladder import need_kind, waits_on_a_person

    for row in f.jobs:
        if waits_on_a_person(row) or _acting(row):
            yield _a_job(f, row, need_kind(row))
        elif row.get("unread"):  # it may wait, and nobody could ask it (#145)
            f.could_not("jobs", f"#{row['issue']} did not answer")


#: What is said to be happening, by what the job says it does; any other is a service asked again.
_WHAT_IT_DOES = {"settling_the_review": "settling", "bringing_the_base_in": "base",
                 "running_it_again": "again", ITS_TURN: "turn"}
#: Who acts by itself, as a job says it, and the name each has in the list.
_BY_ITSELF = {"factory": "factory", "tech_lead": "tech_lead"}


def _acting(row: dict) -> dict:
    """Who acts now on a job that waits, as the job itself says (`{who, doing, since, next_at,
    until, tries}`) — `{}` for one that asks a person, and for a job older than the field."""
    action = row.get("action")
    acting = action.get("acting") if isinstance(action, dict) else None
    return acting if isinstance(acting, dict) and acting.get("who") else {}


def _a_job(f: Facts, row: dict, need: str) -> Blocker:
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product.voice import _pick
    from beeverforge.runtime import lanes
    from beeverforge.runtime.temporal.vocabulary import HELD
    from beeverforge.techlead import comments

    card = canonical_ref(str(row["issue"]))
    action = row.get("action") if isinstance(row.get("action"), dict) else {}
    note = _one_line(action.get("note"))
    # ONLY A JOB THE FACTORY GOES ON WITH BY ITSELF KEEPS ITS PLACE (ADR-0065)
    lane = bool(f.lane.get("full")) and lanes.place_of(row) == HELD
    behind = f.behind(card)
    waiting = [str(c) for c in lanes.behind(f.name, card)]
    named = f.named(card, str(row.get("title") or "").strip())
    words = f.words["job"]
    base = Blocker(key=f"card:{card}", group=YOU, what=words[need].format(card=named), why=note,
                   card=card, holds=tuple(dict.fromkeys([*behind, *waiting])), lane=lane,
                   since=str(action.get("parked_at") or row.get("start_time") or ""),
                   source="jobs", stop=stops.code_of(action.get("stop")))
    if need != "wedged" and card in f.answered:
        return replace(base, group=HANDLED, who=f.words["tech_lead"], next=f.words["answered"])
    acting = _acting(row)
    if acting:
        base = replace(base, since=str(acting.get("since") or "") or base.since)
        who = _BY_ITSELF.get(str(acting["who"]))
        if who:
            settling = acting.get("doing") in ("settling_the_review", "bringing_the_base_in")
            if the_lead_has_it(action):
                return replace(
                    base, group=HANDLED, who=f.words[who], what=words[
                        "looking_merge" if need == "merge" else "looking"].format(card=named),
                    next=words["looking_next"].format(at=_moment(str(acting.get("until") or ""))))
            # A USAGE LIMIT SAYS ITS OWN NAME; anything else tried again is a service that failed
            what = _WHAT_IT_DOES.get(str(acting.get("doing"))) or (
                need if need == "rate_limit" else "no_service")
            return replace(base, group=HANDLED, what=words[what].format(card=named),
                           who=f.words[who], next=words["turn_next"] if what == "turn" else
                           _the_next_try(f, acting, settling))
        if acting["who"] == "operators":
            return _the_operators(f, replace(base, why=" ".join(x for x in (
                note, words["tried"].format(n=int(acting.get("tries") or 0))) if x), acts=(
                f.act("product_resume_parked", label="resume",
                      asks={"field": "instruction", "label": "resume"}, number=card),)))
    if tried := _one_line(action.get("lead_tried")):
        # WHAT THE SESSION FOUND BEFORE THEM, for the person who has it now
        base = replace(base, why=" ".join(x for x in (
            base.why, words["lead_tried"].format(tried=tried)) if x))
    if need == "decision":
        decision = action["decision"] if isinstance(action["decision"], dict) else {}
        question = " ".join(str(decision.get("question") or note).split())
        options = [o for o in decision.get("options") or [] if isinstance(o, dict) and o.get("key")]
        return _placed(f, replace(base, why=question, acts=tuple(
            {**f.act("resume", label="choose", confirm="choose", issue=card, choice=str(o["key"])),
             "label": str(o.get("label") or o["key"])} for o in options)))
    if need == "merge":
        review = row["review"] if isinstance(row.get("review"), dict) else None
        theirs = _pick(comments._SAID, f.language)
        why = (words["review_unread"] if review is None else theirs["unread_change"]
               if review.get("stale") else
               comments._the_reviews_reason(review, theirs, f.language))
        sent = () if action.get("adjusts_left") == 0 else (f.act(
            "product_adjust", label="adjust", asks={"field": "instruction", "label": "adjust"},
            number=card),)
        why = f"{why[:1].upper()}{why[1:]}."
        if acting.get("doing") == "tried":
            why = f"{why} {words['settled_no_more']}"
        if tried:
            why = f"{why} {words['lead_tried'].format(tried=tried)}"
        item = replace(base, why=why, acts=(
            f.act("merge", label="merge", confirm="merge", issue=card), *sent))
        # A CHANGE THE REVIEW FOUND WHOLE ASKS ONE THING, the merge: it is whoever merges' to do
        return _placed(f, item, only=() if review is None or _unmet(review) else ("merge",))
    if need == "approval":
        return _placed(f, replace(base, why=words["approval_why"], acts=(
            f.act("product_release", label="release", confirm="release", issue=card, yes=True),)))
    if need == "rate_limit":
        when = str(action.get("wakes_at") or "")
        return replace(base, group=HANDLED, who=f.words["factory"],
                       next=f.words["tries_at"].format(at=_moment(when)) if when
                       else f.words["tries"])
    if need == "wedged":
        return _placed(f, replace(base, why=words["wedged_why"], acts=(
            f.act("stop", label="stop", confirm="stop", issue=card),)))
    if acting.get("doing") == "tried":
        base = replace(base, why=" ".join(x for x in (note, words["ran_again"]) if x))
    return _placed(f, replace(base, acts=(
        f.act("product_resume_parked", label="resume",
              asks={"field": "instruction", "label": "resume"}, number=card),
        f.act("skip", label="skip", confirm="skip", issue=card))))


def _the_next_try(f: Facts, acting: dict, settling: bool) -> str:
    """What happens next on a job nobody has to touch, and when it stops being so."""
    if settling:
        return f.words["job"]["back_to_merge"]
    at, until = str(acting.get("next_at") or ""), str(acting.get("until") or "")
    said = f.words["tries_at"].format(at=_moment(at)) if at else f.words["trying"]
    return f"{said} {f.words['until'].format(at=_moment(until))}" if until else said


def _one_line(text: object) -> str:
    """A job's own words as a list shows them: one line, cut, no credential in it."""
    from beeverforge.product.model import scrub_credentials

    said = " ".join(str(text or "").split())
    return scrub_credentials(said if len(said) <= SHOWN else said[:SHOWN].rstrip() + "…")


def _unmet(review) -> bool:
    """Whether the review found something not met, or could not prove it: a decision, not a press
    of a button."""
    from beeverforge.review import verdict as rv

    return bool(review.get("stale") or str(review.get("decision") or "").startswith("reject")
                or rv.criteria(review)["failed"] or rv.not_verified(review))


def _asked(f: Facts) -> Iterable[Blocker]:
    """The conversations in which the Tech Lead's question waits for a person."""
    from beeverforge.product import shared
    from beeverforge.product.action_sessions import as_asked
    from beeverforge.product.key import product_key

    try:
        listed = shared.listed(product_key(f.project))
    except Exception as exc:  # noqa: BLE001 — named, never "nobody is asked"
        raise CouldNotRead("asked", exc) from exc
    for item in listed:
        about = item.about
        if item.kind != shared.KIND_ACTION or about.get("settled_at"):
            continue
        cards = list(dict.fromkeys(
            str(c) for c in (about.get("card"), *(about.get("cards") or [])) if c))
        requirement = str(about.get("requirement") or "")
        asked = str(about.get("requester") or "") or f.approvers
        mine = shared.may_read(item, getattr(f.by, "id", ""), admin=f.admin, identity=f.identity)
        subject = f.named(cards[0]) if cards else f.words["requirement"].format(n=requirement)
        yield Blocker(
            key=f"card:{cards[0]}" if cards else f"asked:req:{requirement}",
            group=YOU if mine else OTHERS,
            what=f.words["asked"]["what"].format(subject=subject),
            # WHAT IS ASKED IS READ BY WHO IS ASKED, as the conversation is
            why=as_asked(about, f.words["asked"]["changed"]) if mine
            else f.words["asked"]["theirs"].format(who=asked),
            card=cards[0] if cards else "", requirement=requirement,
            holds=tuple(dict.fromkeys([*cards[1:], *(f.behind(*cards) if cards else ())])),
            since=str(about.get("asked_at") or item.created_at or ""),
            who=f.words["you"] if mine else asked, thread=item.key if mine else "",
            forward="" if mine else f.words["asked"]["forward"].format(subject=subject),
            source="asked")


def _by_hand(f: Facts) -> Iterable[Blocker]:
    """The cards held at the start because a criterion is verified by a person and nobody has
    accepted verifying it (`readiness.MANUAL_UNACCEPTED`). ONLY A PERSON ACCEPTS: the card's
    requester or a product admin, in the conversation (`ProductModule.prepare_manual_verify`) —
    never the platform, whatever the record says about the card's text. Read from the cards as they
    stand, so the item is gone when the acceptance is written and not before."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product import readiness
    from beeverforge.product.board import stages_for
    from beeverforge.product.triage import stage_of
    from beeverforge.techlead import sight

    tickets = f.tickets
    stages = stages_for(f.project, tickets)
    read = sight._from_the_board(f.project, tickets)
    words = f.words["by_hand"]
    for ticket in tickets:
        if ticket.state != "open" or stage_of(ticket.column, stages) not in ("backlog", "todo"):
            continue
        try:
            card = read(str(ticket.number))
            criteria = readiness.awaits_acceptance(card)
        except Exception as exc:  # noqa: BLE001 — a card that cannot be read is said, not skipped
            f.could_not("by_hand", f"{ticket.number}: {exc}")
            continue
        if not criteria:
            continue
        ref = canonical_ref(str(ticket.number))
        names = _requesters_of(f, ref, card)
        requester = names[0] if names else ""
        named = "; ".join(f"“{c}”" for c in criteria if c != "the card") or words["the_card"]
        reader = {str(getattr(f.by, "id", "") or "").casefold(), f.identity.casefold()} - {""}
        mine = f.admin or any(n.casefold() in reader for n in names)
        act = f.act("product_say", label="accept_by_hand", confirm="accept_by_hand",
                    message=words["message"].format(card=f.named(ref)))
        act = {**act, "may": bool(mine), "who_may": "" if mine else requester or f.approvers}
        yield _placed(f, Blocker(
            key=f"card:{ref}", group=YOU, card=ref,
            what=words["what"].format(subject=f.named(ref, str(ticket.title or "").strip())),
            why=words["why"].format(criteria=named, who=requester or f.approvers),
            holds=tuple(f.behind(ref)), acts=(act,), source="by_hand"))


def _requesters_of(f: Facts, ref: str, card) -> list[str]:
    """Who asked for the card, as each namespace names them — the board read carries the body only,
    and the tracker's own card knows the author. Read for a card that waits for an acceptance, and
    only then. What could not be read is said and leaves the card to the product's admins."""
    from beeverforge.contracts.ticket import tracker_requester_of

    found = []
    try:
        full = f.tracker.get_ticket(ref)
        found = [str(getattr(full, "requester", "") or ""), tracker_requester_of(full)]
    except Exception as exc:  # noqa: BLE001 — said: the admins can still accept it
        f.could_not("by_hand", f"{ref}: {exc}")
    found += [str(getattr(card, "requester", "") or "")]
    return [n for n in dict.fromkeys(x.strip() for x in found) if n]


def _on_the_card(f: Facts) -> Iterable[Blocker]:
    """The questions put to a card's requester on the card itself (`CARD_QUESTION`), which hold its
    work until they answer. One asked in a conversation too is that conversation's item."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.memory.ledger import CARD_QUESTION

    words = f.words["asked"]
    for loop in f.open_loops(CARD_QUESTION):
        card, asked = canonical_ref(loop.subject), str((loop.context or {}).get("requester") or "")
        subject = f.named(card)
        mine = bool(asked) and asked.casefold() in {
            str(getattr(f.by, "id", "") or "").casefold(), f.identity.casefold()}
        yield Blocker(
            key=f"card:{card}", group=YOU if mine else OTHERS,
            what=words["what"].format(subject=subject), card=card,
            why=words["on_the_card"].format(who=asked or f.approvers),
            holds=tuple(f.behind(card)), since=loop.ts,
            who=f.words["you"] if mine else asked or f.approvers,
            forward="" if mine else words["forward"].format(subject=subject),
            source="on_the_card")


def _tracker_identity(f: Facts) -> str:
    from beeverforge.product.requester import forge_identity_for

    try:
        return forge_identity_for(f.project, getattr(f.by, "id", "") or "") or ""
    except Exception as exc:  # noqa: BLE001 — the person is then known by their id alone
        log.info("the tracker's name of the reader could not be read (%s)", str(exc)[:120])
        return ""


def _unfiled(f: Facts) -> Iterable[Blocker]:
    """The parts of a requirement its breakdown did not make into cards, and that are none yet:
    its record stands until the next breakdown, and a part may have become a card by another way."""
    from beeverforge.memory import store
    from beeverforge.product import unfiled

    try:
        with store.unreadable_raises():
            left, sentences = unfiled.left_out(f.project), unfiled.open_fronts(f.project)
            since = {loop.subject: loop.ts for loop in f.loops
                     if loop.kind == "unfiled" and loop.waiting}
    except CouldNotRead:
        raise
    except Exception as exc:  # noqa: BLE001 — named, never "every part is a card"
        raise CouldNotRead("ledger", exc) from exc
    words = f.words["unfiled"]
    for number, parts in sorted(left.items()):
        # A REQUIREMENT OUT OF FORCE ASKS NOBODY FOR ITS PARTS: what replaced it carries the need,
        # and is listed under its own number when it has parts with no card
        if number in f.retired:
            continue
        # Q6: A REQUIREMENT THE CORPUS NEVER HEARD OF, AND HAS NOT FOR LONG ENOUGH THAT A READ
        # STILL CATCHING UP IS NOT WHY — a document gone from the requirements, its ledger loop
        # left open by nothing that will ever close it, is not asked for its parts again
        if (f.known is not None and not f.known.holds(number)
                and _long_unknown(since.get(str(number)))):
            continue
        titled = [(p, p.get("front") or _title_in(said))
                  for p, said in zip(parts, sentences.get(number, []), strict=False)]
        titled = [(p, title) for p, title in titled if not (title and f.a_card(title))]
        parts, titles = [p for p, _t in titled], list(dict.fromkeys(
            title for _p, title in titled if title))
        if not parts:
            continue
        # WHY IT WAS REFUSED IS ONE CAUSE, CUT: every check's finding on every part was twenty lines
        # nobody acts on, and the requirement's page has them whole, one click away
        cause = _one_line(parts[0].get("why")) if len(parts) == 1 else ""
        what, why = _missing(words, number, titles, len(parts))
        yield _placed(f, Blocker(
            key=f"unfiled:{number}", group=YOU, requirement=str(number), what=what,
            why=_with_what_is_known(f, number, words["because"].format(cause=cause)
                                    if cause else why),
            since=since.get(str(number), ""), acts=(_break_down(f, number),), source="unfiled"))


#: How long a loop whose requirement the corpus does not know may still be a read that has not
#: caught up, never a document that is simply gone (Q6): generous beside any refresh delay.
_UNKNOWN_REQUIREMENT_GRACE = timedelta(hours=1)


def _long_unknown(loop_ts: str) -> bool:
    """Whether a loop opened at `loop_ts` has been open long enough that the corpus not knowing
    its requirement is not explained by a read that has not caught up yet. A moment that cannot
    be read says no: never hide a loop on a date it could not weigh."""
    try:
        then = datetime.fromisoformat(str(loop_ts))
    except (TypeError, ValueError):
        return False
    then = then if then.tzinfo else then.replace(tzinfo=UTC)
    return datetime.now(UTC) - then > _UNKNOWN_REQUIREMENT_GRACE


def _title_in(sentence: str) -> str:
    """The title a breakdown's sentence names a part by, for a record from before the title was
    kept beside it; `""` for a sentence about the whole breakdown."""
    _, opened, rest = sentence.partition("“")
    title, closed, _ = rest.partition("”")
    return title.strip() if opened and closed else ""


#: How many of a requirement's newest decisions stand beside its parts.
_DECISIONS = 2


def _with_what_is_known(f: Facts, number: int, why: str) -> str:
    """`why`, and what this list does not know: whether the product does it already, and what was
    decided on the requirement, by its own record. THE REASON IS OF THE DAY THE CARDS WERE WRITTEN:
    alone, "nobody said where reception sees the note" was asked again, eight times in eight, of
    the person who had said that reception does not see it."""
    from beeverforge.product.corpus import decision_cells

    words, held = f.words["unfiled"], None if f.corpus is None else f.corpus.by_number(number)
    decided = "; ".join(
        f"{f'[{day}] ' if day else ''}“{_one_line(said)}”"
        for day, said, _who in decision_cells(getattr(held, "body", "") or "")[-_DECISIONS:]
        if said)
    why = why if not why or why.endswith((".", "!", "?", "…", "”")) else why + "."
    return " ".join(x for x in (why, words["not_known"], decided and words["decided"].format(
        decisions=decided)) if x)


#: How many of a requirement's missing parts are named; the rest are counted.
_NAMED = 3
#: What a part's title opens with, which the item says already.
_OF_REQUIREMENT = re.compile(r"^REQ-\d+\s*(?:AC\s*\d+\s*)?[:—-]\s*", re.IGNORECASE)


def _missing(words: dict, number: int, titles: list[str], n: int) -> tuple[str, str]:
    """`(what, which)` for `n` parts of a requirement that are no cards: the one there is by its
    name, several by the first names and how many more."""
    named = [_OF_REQUIREMENT.sub("", t) for t in titles]
    if n == 1:
        return (words["what_named"].format(title=named[0], req=number) if named else
                words["what_one"].format(req=number)), ""
    shown, more = "; ".join(t.rstrip(".") for t in named[:_NAMED]), n - len(named[:_NAMED])
    return words["what"].format(n=n, req=number), (
        "" if not named else words["which_more"].format(titles=shown, n=more) if more else
        words["which"].format(titles=shown))


def _parts(f: Facts) -> Iterable[Blocker]:
    """The parts that open cards wait for by their title and that are no card: one item per
    requirement, which is the breakdown's own when it said so too (`_unfiled`); and the titles more
    than one card carries, which a person tells apart."""
    from beeverforge.contracts.refs import canonical_ref, ref_label
    from beeverforge.contracts.waiting import title_in
    from beeverforge.product.unfiled_waits import parts_awaited

    words, missing = f.words["unfiled"], {}
    # THE REQUIREMENTS ARE ASKED ONLY WHEN A CARD WAITS ON A TITLE: reading them may clone
    waits_on_a_title = any(title_in(t.body or "") for t in f.tickets)
    for part in parts_awaited(f.tickets, known=f.known if waits_on_a_title else None):
        waiting = [canonical_ref(c) for c in part.waiting]
        if part.requirement is not None and part.requirement in f.retired:
            continue
        if not part.matches and part.requirement is not None:
            found = missing.setdefault(part.requirement, ([], [], {}))
            found[0].append(part.title)
            found[1].extend(waiting)
            found[2].update(dict(part.candidates))
        elif len(part.matches) != 1:
            # ONE MATCH IS THE CARD ITSELF: the wait is for a card, and that card is what is open
            said = "which_one" if part.matches else "no_card"
            yield _placed(f, Blocker(
                key=f"part:{part.title.casefold()}", group=YOU,
                what=words[said].format(title=part.title, cards=", ".join(part.matches)),
                why=f.words["queue"]["why"], holds=_with_behind(f, waiting),
                acts=_corrections(f, waiting), source="parts"))
    for number, (titles, waiting, candidates) in sorted(missing.items()):
        what, why = _missing(words, number, titles, len(titles))
        # NEVER GUESSED, BUT NOT LEFT BLIND: the cards of the requirement that could be the part
        if candidates:
            shown = "; ".join(f"{ref_label(ref)} “{title}”" if title else ref_label(ref)
                              for ref, title in list(candidates.items())[:_NAMED])
            why = " ".join(x for x in (why, words["could_be"].format(cards=shown)) if x)
        why = _with_what_is_known(f, number, why)
        yield _placed(f, Blocker(
            key=f"unfiled:{number}", group=YOU, requirement=str(number), what=what,
            why=why, holds=_with_behind(f, waiting),
            acts=(_break_down(f, number),), source="parts"))


def _break_down(f: Facts, number: int) -> dict:
    return f.act("product_break_down", label="break_down", confirm="break_down", number=number,
                 yes=True)


def _with_behind(f: Facts, cards: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys([*cards, *(f.behind(*cards) if cards else ())]))


def _corrections(f: Facts, cards: Iterable[str]) -> tuple[dict, ...]:
    """What each of these cards waits for, to be said by a person: one act per card."""
    from beeverforge.contracts.refs import ref_label

    acts = []
    for card in cards:
        act = f.act("product_correct_split", label="correct",
                    asks={"field": "depends_on", "label": "correct"}, number=card, yes=True)
        acts.append({**act, "label": act["label"].format(card=ref_label(card)),
                     "asks": {**act["asks"],
                              "label": act["asks"]["label"].format(card=ref_label(card))}})
    return tuple(acts)


def _queue(f: Facts) -> Iterable[Blocker]:
    """The cards of the queue whose wait only a person ends: for a card closed without being
    delivered, for one the tracker does not know, or for one another in a circle."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.runtime import circles, predecessors, waits

    found, words = f.queue, f.words["queue"]
    by_wait: dict[tuple[str, str], list[str]] = {}
    rings: dict[frozenset[str], tuple[str, ...]] = {}
    # A CARD IS MISSING ONLY WHEN THE TRACKER, ASKED BY NAME, DOES NOT KNOW IT: the board read may
    # be a window of it
    here = {circles.key(t.number, circles.repo_of(f.project)) for t in f.tickets}
    asked: dict[str, str] = {}
    for (ref, place), card in zip(found.places.items(), found.cards, strict=True):
        if place.circle:
            rings.setdefault(frozenset(canonical_ref(c) for c in place.circle), place.circle)
        for waited in place.undelivered:
            by_wait.setdefault((predecessors.WITHDRAWN, canonical_ref(waited)), []).append(ref)
        for waited in waits.waits_of(card):
            key = circles.key(waited, circles.repo_of(f.project))
            if key in here:
                continue
            if key not in asked:
                verdict, _card = predecessors.read(f.project, waited, tracker=f.tracker,
                                                   not_found=predecessors.not_found)
                asked[key] = verdict.kind
                if verdict.kind == predecessors.UNREAD:
                    f.could_not("queue", f"{waited}: {verdict.why}")
            if asked[key] in predecessors.A_PERSON_ENDS:
                by_wait.setdefault((asked[key], canonical_ref(waited)), []).append(ref)
    for (kind, waited), cards in by_wait.items():
        yield _placed(f, Blocker(
            key=f"wait:{waited}", group=YOU, card=waited,
            what=words[kind if len(cards) > 1 else f"{kind}_one"].format(
                card=f.named(waited), n=len(cards)),
            why=words["why"], holds=_with_behind(f, cards), acts=_corrections(f, cards),
            source="queue"))
    for members, ring in rings.items():
        cards = [c for c in dict.fromkeys(canonical_ref(c) for c in ring) if c in members]
        yield _placed(f, Blocker(
            key=f"circle:{'+'.join(sorted(members))}", group=YOU,
            what=words["circle"].format(n=len(members)),
            why=words["circle_why"].format(circle=circles.shown(ring)),
            holds=_with_behind(f, cards), acts=_corrections(f, cards), source="queue"))


#: How long after its merge a card with no verdict is taken as watched by nothing: the deploy watch
#: gives up after its own bound (45 minutes by default), and leaves its row when it does.
_WATCH_ENDS_BY = 2 * 3600


def _unwatched_by_now(history) -> bool:
    """Whether the merge is old enough that no deploy watch can still be running for it. A merge
    whose time cannot be read counts as old: the item is shown rather than hidden."""
    from datetime import UTC, datetime

    ts = str(getattr(history.latest_move, "ts", "") or "")
    try:
        at = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return True
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return (datetime.now(UTC) - at).total_seconds() > _WATCH_ENDS_BY


def _left(f: Facts) -> Iterable[Blocker]:
    """The cards whose job ended because nobody answered what it stopped on (ADR-0065): no job holds
    them and no clock moves them, so they are listed until somebody answers."""
    from beeverforge.lifecycle import record
    from beeverforge.runtime import unanswered

    try:
        histories = record.cards(record.keyed_sink(), f.name)
    except record.Unrecordable:
        return                  # a deployment that keeps no record has no card said so
    except Exception as exc:  # noqa: BLE001 — named, never "nobody is waited for"
        raise CouldNotRead("left", exc) from exc
    live = {str(r["issue"]) for r in f.jobs}
    for card, history in histories.items():
        said = unanswered.left(history)
        if not said or card in live or f.over(card):
            continue
        yield _placed(f, Blocker(
            key=f"card:{card}", group=OTHERS, card=card,
            what=f.words["left"]["what"].format(card=f.named(card)),
            why=f"{_one_line(said.get('why'))} {f.words['left']['why']}".strip(),
            holds=tuple(f.behind(card)), since=str(said.get("at") or ""),
            acts=(f.act("product_resume_parked", label="resume",
                        asks={"field": "instruction", "label": "resume"}, number=card),
                  f.act("skip", label="skip", confirm="skip", issue=card)), source="left"))


def _deploys(f: Facts) -> Iterable[Blocker]:
    """The merged changes whose deploy failed, or was never seen to end (`held_by_its_deploy`), and
    those whose watch died without a word (`merged_unconfirmed`)."""
    from beeverforge.lifecycle import reading, record

    try:
        histories = record.cards(record.keyed_sink(), f.name)
    except record.Unrecordable:
        return                  # a deployment that keeps no record watches no deploy by it
    except Exception as exc:  # noqa: BLE001 — named, never "every change is live"
        raise CouldNotRead("deploys", exc) from exc
    words = f.words["deploy"]
    for card, history in histories.items():
        if reading.merged_unconfirmed(history) and _unwatched_by_now(history):
            # A WATCH THAT DIED LEFT NO PARK: the record ends at the merge, and the card was in
            # nobody's sight. The hourly round reads it against the pipeline's later runs.
            yield _the_operators(f, Blocker(
                key=f"card:{card}", group=OTHERS, card=card, what=words[
                    "unconfirmed_what"].format(card=f.named(card)),
                why=words["unconfirmed_why"], holds=tuple(f.behind(card)),
                since=str(getattr(history.latest_move, "ts", "") or ""), next=words["next"],
                acts=(f.act("recheck", label="recheck", confirm="recheck", issue=card),),
                source="deploys"))
            continue
        if not reading.held_by_its_deploy(history):
            continue
        if reading.with_the_tech_lead(history) and is_a_session(f.project):
            yield Blocker(
                key=f"card:{card}", group=HANDLED, card=card,
                what=words["lead_what"].format(card=f.named(card)),
                why=_why_the_deploy_failed(f, words, history), holds=tuple(f.behind(card)),
                since=str(getattr(history.latest_move, "ts", "") or ""),
                who=f.words["tech_lead"], next=words["next"], source="deploys")
            continue
        yield _the_operators(f, Blocker(
            key=f"card:{card}", group=OTHERS, card=card, what=words["what"].format(
                card=f.named(card)), why=_why_the_deploy_failed(f, words, history),
            holds=tuple(f.behind(card)),
            since=str(getattr(history.latest_move, "ts", "") or ""), next=words["next"],
            acts=(f.act("recheck", label="recheck", confirm="recheck", issue=card),),
            source="deploys"))


def _why_the_deploy_failed(f: Facts, words: dict, history) -> str:
    """WHAT THE FACTORY READ OF THE FAILED DEPLOY, to every reader: the stage, the line of its log
    that says why (scrubbed when it was kept) and what a person has to do. The generic sentence
    only when the record holds nothing of it."""
    from beeverforge.lifecycle import reading
    from beeverforge.runtime import failure_evidence

    evidence = failure_evidence.of_deploy(reading.deploy_evidence(history))
    said = evidence.said(language=f.language)
    return words["why_read"].format(said=said, where=evidence.where).strip() if said \
        else words["why"]


def _notices(f: Facts) -> Iterable[Blocker]:
    """What the operators were told of and have not answered (`ops/notice.py`), but for the notices
    about a card that is over: nothing waits for their answer.

    IT HOLDS NO CARD: what holds one is its own stop, or its own wait, and each is an item. A
    notice about a card that ran stood first in the list, over the sixty cards behind that card."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.ops import notice

    try:
        raised = notice.unanswered(f.project)
    except Exception as exc:  # noqa: BLE001 — named, never "everything was answered"
        raise CouldNotRead("notices", exc) from exc
    words = f.words["notice"]
    for one in raised:
        card = canonical_ref(one["card"]) if one.get("card") else ""
        if card and f.over(card):
            continue
        seen = _one_line(one.get("seen"))
        seen = _now_of_what_it_names(f, one, words) + (seen or words["why"])
        yield _the_operators(f, Blocker(
            key=f"notice:{one['id']}", group=OTHERS, card=card,
            what=words["what_card"].format(card=f.named(card)) if card else words["what"],
            why=seen, since=str(one.get("at") or ""), source="notices", acts=tuple(
                f.act("notice_answer", label=answer, confirm=answer, id=one["id"], answer=answer)
                for answer in ("resolved", "not_ours"))))


def _now_of_what_it_names(f: Facts, one: dict, words: dict) -> str:
    """WHAT EVERY CARD A NOTICE NAMES IS NOW, before what it said — and, for a notice that kept
    what it rested on, what changed since it was raised. A notice repeated its card states as
    current for days after the cards moved: the state in its text is the one of the day it was
    raised, and the one the person is given is the board's. "" when it names no card the board
    holds, and when the board could not be read (the list says so itself)."""
    from beeverforge.ops import notice

    try:
        cards = [*notice.named_cards({"seen": one.get("seen")}), *(one.get("rests_on") or {})]
        now = notice.readings(f.tickets, cards)
    except CouldNotRead as exc:
        f.could_not(exc.what, exc)
        return ""
    if not now:
        return ""
    language = f.language
    from beeverforge.contracts.refs import ref_label

    states = "; ".join(
        words["is"].format(card=ref_label(c), state=notice.said_state(r, language=language))
        for c, r in now.items())
    said = [words["now"].format(states=states)]
    moved = notice.changes_since(one, now)
    if moved:
        said.append(words["changed"].format(changes="; ".join(
            words["was_now"].format(card=ref_label(c.card),
                                    was=notice.said_state(c.was, language=language),
                                    now=notice.said_state(c.now, language=language))
            for c in moved)))
    elif not one.get("rests_on"):
        said.append(words["old"])
    return " ".join(said) + " "


def _problems(f: Facts) -> Iterable[Blocker]:
    """The problem cards still open: what the platform promises and cannot deliver now
    (`ops/impediment.py`). Nobody closes one by hand: the next time it works, it closes itself."""
    from beeverforge.ops import impediment

    try:
        still = impediment.still_open(f.project, own_board=lambda: f.tickets)
    except CouldNotRead:
        raise
    except Exception as exc:  # noqa: BLE001 — named, never "nothing is wrong"
        raise CouldNotRead("problems", exc) from exc
    for cause, _ref in still:
        yield _cannot(f, cause, "problems")


def _repositories(f: Facts) -> Iterable[Blocker]:
    """The product's repositories that could not be read (`unreadable`), by the problem's cause."""
    for cause, why in f.repositories.items():
        yield _cannot(f, cause, "repositories", why)


def _cannot(f: Facts, cause: str, source: str, why: str = "") -> Blocker:
    from beeverforge.ops import impediment
    from beeverforge.runtime import failure_evidence

    words, said = f.words["problem"], impediment.said_of(cause, language=f.language)
    # WHAT GIT SAID IS SAID TO EVERY READER, scrubbed of credentials: the product's people ask the
    # roles why, and "the people who run the factory have to look" answered nothing. WHAT A PERSON
    # HAS TO DO comes with it when the words say whose it is.
    detail = failure_evidence.scrubbed(_one_line(why))[:300] if why else ""
    do = failure_evidence.what_to_do(failure_evidence.whose_of(why), language=f.language) \
        if why and failure_evidence.whose_of(why) != failure_evidence.PIPELINE else ""
    return _the_operators(f, Blocker(
        key=f"cannot:{cause}", group=OTHERS, what=words["what"].format(
            what=f"{said[:1].upper()}{said[1:]}"),
        why=" ".join(x for x in (words["why"], detail, do) if x), next=words["next"],
        source=source))


def _outside(f: Facts) -> Iterable[Blocker]:
    """What somebody outside has to do, as it was written down (`product/outside.py`)."""
    from beeverforge.product import outside

    words = f.words["outside"]
    for one in outside.waiting(f.project, f.loops):
        yield Blocker(
            key=f"outside:{one.id}", group=OTHERS, what=words["what"].format(what=one.what),
            why=" ".join(x for x in (
                words["where"].format(where=one.where) if one.where else "",
                words["asked"].format(n=one.asked, at=_moment(one.asked_at))) if x),
            card=one.card, requirement=one.requirement,
            holds=_with_behind(f, [one.card]) if one.card else (), since=one.since,
            who=one.who or words["who"], forward=one.forward(f.project, language=f.language),
            id=one.id, source="outside", acts=(
                f.act("product_outside_done", label="done", confirm="done", id=one.id),
                f.act("product_outside_ask_again", label="ask_again", confirm="ask_again",
                      id=one.id)))


#: WHAT IS READ, IN THE ORDER A CAUSE TAKES ITS WORDS FROM (`_joined`). The name of each is what
#: `Read.unread` names it by.
SOURCES: dict[str, Callable[[Facts], Iterable[Blocker]]] = {
    "jobs": _jobs,
    "by_hand": _by_hand,
    "asked": _asked,
    "on_the_card": _on_the_card,
    "unfiled": _unfiled,
    "parts": _parts,
    "queue": _queue,
    "left": _left,
    "deploys": _deploys,
    "outside": _outside,
    "problems": _problems,
    "repositories": _repositories,
    "notices": _notices,
}

#: WHAT EXPECTS SOMETHING OF SOMEBODY AND IS NO BLOCKER, EACH WITH WHY — beside what a source reads,
#: so a kind added to the ledger or to the messages is read here or declared here
#: (`tests/test_every_blocker_of_a_product_is_one_list.py` lists them all).
LOOPS_READ = {"unfiled": "unfiled", "card_question": "on_the_card", "resume_due": "jobs",
              "outside": "outside"}
LOOPS_NO_BLOCKER = {
    "remedy": "the Tech Lead's own attempt on a job: the job is listed while it waits",
    "finding": "what a review found, for the Tech Lead to acknowledge: no card waits for it",
    "question": "a reminder about a card that stands still: the card's own stop is listed",
    "delivery": "what the product owner role owes a person: the card it is about is what can stop",
    "acceptance": "the person is asked whether it worked, and the work went on without them",
    "decision": "asked in a conversation, which holds no card: the product owner role reminds them",
    "context": "what a survey of the code could not tell: nothing waits for it",
    "po_round": "opened and closed with its answer, in one step",
    "tl_request": "opened and closed with its answer, in one step",
    "tl_comment": "opened and closed with its answer, in one step",
}
MESSAGES_READ = {"asked": "notices"}
MESSAGES_NO_BLOCKER = {
    "said": "it asks nothing",
    "told": "it asks nothing",
    "answered": "it is the answer",
    "held": "words the product owner role waits for in a conversation, about what is not written",
}


# ── one list ───────────────────────────────────────────────────────────────────────────────────

def _placed(f: Facts, item: Blocker, *, only: tuple[str, ...] = ()) -> Blocker:
    """`item` in the group its reader finds it in: "you" when they may take an act that ends it
    (`only`: the acts that do, any of them when empty), else somebody else's, with who and a text
    to send them."""
    ends = [a for a in item.acts if not only or a["act"] in only]
    if item.thread or any(a["may"] for a in ends):
        return replace(item, group=YOU, who=f.words["you"])
    who = next((a["who_may"] for a in ends if a["who_may"]), "") or f.operators
    return replace(item, group=OTHERS, who=who, forward=item.forward or f.words["forward"].format(
        what=item.what, why=item.why, project=f.name))


def _the_operators(f: Facts, item: Blocker) -> Blocker:
    """`item` as the operators' to act on: theirs to read as "you", and for anybody else a text to
    send them. An act somebody else may take too stays offered."""
    if f.operator:
        return replace(item, group=YOU, who=f.words["you"])
    return replace(item, group=OTHERS, who=f.operators, forward=f.words["forward"].format(
        what=item.what, why=item.why, project=f.name))


def _joined(items: Iterable[Blocker]) -> list[Blocker]:
    """One item per cause: the first source's words, and what each later one adds to it."""
    out: dict[str, Blocker] = {}
    for item in items:
        kept = out.get(item.key)
        if kept is None:
            out[item.key] = item
            continue
        asked = bool(item.thread) and not kept.thread and kept.group != HANDLED
        out[item.key] = replace(
            kept, stop=kept.stop or item.stop,
            thread=kept.thread or item.thread, requirement=kept.requirement
            or item.requirement, holds=tuple(dict.fromkeys([*kept.holds, *item.holds])),
            lane=kept.lane or item.lane, since=min(filter(None, (kept.since, item.since)),
                                                   default=""),
            # A QUESTION PUT TO THE READER IS THE WAY OUT, whatever the job's own words say
            **({"group": YOU, "who": item.who, "why": item.why or kept.why, "forward": "",
                "next": ""} if asked else {}))
    return list(out.values())


def _with_what_is_outside(items: list[Blocker]) -> list[Blocker]:
    """A card that stopped for what somebody outside has to do is that action's, not an item of its
    own: sending it back before that is done stops it again. The action keeps what the stop holds,
    and the card's own acts after its own."""
    first = {i.card: i.key for i in items if i.source == "outside" and i.card}
    stopped = {first[i.card]: i for i in items if i.source == "jobs" and i.card in first
               and not i.thread and any(a["act"] == "product_resume_parked" for a in i.acts)}
    out = []
    for item in items:
        if item in stopped.values():
            continue
        stop = stopped.get(item.key)
        out.append(item if stop is None else replace(
            item, lane=stop.lane, acts=(*item.acts, *stop.acts), stop=item.stop or stop.stop,
            since=min(filter(None, (item.since, stop.since)), default=""),
            holds=tuple(dict.fromkeys([*item.holds, *stop.holds]))))
    return out


def _rank(item: Blocker) -> tuple:
    return (not item.lane, -len(item.holds), item.since or "9999", item.key)


def of(project, *, jobs: list[dict] | None, language: str | None = None, by=None,
       repositories: dict[str, str] | None = None) -> Read:
    """Every blocker of `project`, as `by` (an `actions.Actor`) reads it. `jobs` are the engine's
    live jobs (`view.list_jobs`), None when they could not be listed; `repositories` the ones of
    the product that could not be read, `{the problem's cause: why}` (`unreadable`). NEVER
    RAISES."""
    f = Facts(project, jobs=jobs, language=language, by=by, repositories=repositories)
    found: list[Blocker] = []
    for name, source in SOURCES.items():
        try:
            found += list(source(f))
        except CouldNotRead as exc:
            f.could_not(exc.what, exc)
        except Exception as exc:  # noqa: BLE001 — one source never hides another
            log.warning("%s project=%s source=%s", UNREAD, f.name, name, exc_info=True)
            f.could_not(name, exc)
    return Read(items=sorted(_with_what_is_outside(_joined(found)), key=_rank),
                unread=list(f.unread), stops={} if jobs is None else stops.counted(
                    r for r in jobs if r.get("project") == f.name))


def now(project, *, language: str | None = None, by=None,
        repositories: dict[str, str] | None = None) -> Read:
    """`of`, with the engine's jobs read here, and the repositories when the caller has not just
    read them. NEVER RAISES."""
    from beeverforge.product import parked

    return of(project, jobs=_with_their_reviews(project, parked._jobs()), language=language, by=by,
              repositories=unreadable(project) if repositories is None else repositories)


#: How long a repository that answered is not asked again, in seconds. One that did not answer is
#: asked every time, so the item goes the moment it does.
_ANSWERED_FOR = 600.0
_ANSWERED: BoundedDict[str, float] = BoundedDict(256)


def unreadable(project) -> dict[str, str]:
    """`{the problem's cause: why}` for the product's repositories that cannot be read now: its
    context, and the code of each source it declares. NEVER RAISES: what stopped the asking is the
    context's own why."""
    from beeverforge.ops.impediment import PRODUCT_CORPUS_UNREADABLE, PRODUCT_NO_CODE

    name = str(getattr(project, "name", "") or "")
    if time.monotonic() - _ANSWERED.get(name, -_ANSWERED_FOR) < _ANSWERED_FOR:
        return {}
    out: dict[str, str] = {}
    try:
        from beeverforge.techlead import sight

        ctx = sight._product_context(project)
        if getattr(ctx.link, "kind", "") == "off":
            return {}
        if not ctx.available:
            out[PRODUCT_CORPUS_UNREADABLE] = ctx.reason
        code = _the_code_does_not_answer(project, ctx)
        if code:
            out[PRODUCT_NO_CODE] = code
    except Exception as exc:  # noqa: BLE001 — a product nobody could ask about is not readable
        log.warning("%s project=%s source=repositories (%s)", UNREAD, name, str(exc)[:160])
        out.setdefault(PRODUCT_CORPUS_UNREADABLE, str(exc))
    if not out:
        _ANSWERED[name] = time.monotonic()
    return out


def _the_code_does_not_answer(project, ctx) -> str:
    """Which of the product's code repositories do not answer, with what git said of each."""
    from beeverforge.adapters.forge.registry import clone_url_for, repo_of
    from beeverforge.contracts.project import before_its_code
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.product.sources import declared
    from beeverforge.runtime.repo_cache import does_not_answer

    if before_its_code(project):
        return ""
    token = forge_token_for(project) or deployment_forge_token(project) or None
    repos = {r.casefold(): r for r in [
        str(repo_of(project) or ""),
        *(spelled for _c, spelled in (declared(ctx.docs_path).sources if ctx.docs_path else ()))]
        if r}
    said = {repo: does_not_answer(clone_url_for(project, repo, token=token))
            for repo in repos.values()}
    return "; ".join(f"{repo}: {why}" for repo, why in said.items() if why)


def said(read: Read, *, language: str | None = None) -> str:
    """The list in one sentence: how many, by who acts, and what could not be read."""
    words = _words(language)["said"]
    parts = [words[g].format(n=n) for g, n in read.counts.items() if n]
    lines = [words["head"].format(parts=", ".join(parts))] if parts else []
    if not read.items:
        lines = [words["nothing" if not read.unread else "nothing_read"]]
    if read.unread:
        lines.append(words["unread"].format(
            what=" ".join(_words(language)["unread"][u] for u in read.unread)))
    return " ".join(lines)


def _with_their_reviews(project, rows: list[dict] | None) -> list[dict] | None:
    """Each of the project's jobs at its merge with what the review found (`row["review"]`): what a
    person decides there is read from it. One that did not say is left without."""
    waiting = [r for r in rows or [] if r.get("project") == getattr(project, "name", "")
               and r.get("state") == "awaiting_your_merge" and r.get("status") == "running"]
    if not waiting:
        return rows

    async def ask() -> dict:
        from beeverforge.product.release import client
        from beeverforge.runtime.temporal import view as tv

        return await tv.review_verdicts(await client(), waiting)

    from beeverforge.runtime.temporal.standing import from_a_thread

    try:
        said = from_a_thread(ask)
    except Exception as exc:  # noqa: BLE001 — the merge is still listed, without its reasons
        log.warning("%s project=%s the reviews of the changes at their merge (%s)", UNREAD,
                    getattr(project, "name", "?"), str(exc)[:160])
        return rows
    return [{**r, "review": said.get(r.get("workflow_id"))} if r in waiting else r for r in rows]


# ── the words ──────────────────────────────────────────────────────────────────────────────────

def _words(language: str | None) -> dict:
    from beeverforge.product.blockers_said import SAID
    from beeverforge.product.voice import _pick

    return _pick(SAID, language)


def _moment(at: str) -> str:
    return f"{at[:10]} {at[11:16]} UTC" if len(at) >= 16 else at


__all__ = ["GROUPS", "HANDLED", "OTHERS", "SOURCES", "YOU", "Blocker", "Read", "now", "of", "said"]
