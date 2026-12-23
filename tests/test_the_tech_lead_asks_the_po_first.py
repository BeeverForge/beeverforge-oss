# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import contextlib
from types import SimpleNamespace

from beeverforge.contracts import AcceptanceCriterion, JobState, Ticket
from beeverforge.knowledge import ask
from beeverforge.knowledge.ask import Entry
from beeverforge.runtime.temporal import asks

B8 = "B8.1 pays on day 1, B8.2 pays on day 30, B8.3 never pays"


RECORD = [
    Entry(ask.DECISION, "REQ-0012", B8),
    Entry(ask.GLOSSARY, "Late fee", "Late fee: 2% after 30 days of delay"),
    Entry(ask.CRITERION, "REQ-0007", "The fee is charged once per invoice, never twice"),
    Entry(ask.DOCUMENT, "policy/refunds.md", "Refunds are issued within 14 days of the request."),
]


QUESTION = "What does table B8 of the decision package say?"


class _Role:
    """The product role, scripted: `says` is what it answers (a string, or a callable of the
    question); a `str` of None means no answer arrives."""

    def __init__(self, says=None, record=None, boom=False):
        self.says = says
        self.record = RECORD if record is None else record
        self.boom = boom
        self.asked: list[str] = []

    def __call__(self, project):
        return contextlib.nullcontext(self)

    def consult(self, question, context):
        self.asked.append(question)
        if self.boom:
            raise RuntimeError("the product role is away")
        text = self.says(question) if callable(self.says) else self.says
        return SimpleNamespace(ok=text is not None, text=text or "")

    def entries(self):
        return self.record


def _answer_from_the_record():
    return f'The decision register says "{B8}" (decision on REQ-0012).'


class _Tracker:
    def __init__(self, ticket):
        self.ticket = ticket
        self.said: list[tuple[str, str]] = []
        self.moves: list[tuple[str, JobState]] = []
        self.bodies: list[str] = []

    def get_ticket(self, ref):
        return self.ticket

    def comment(self, ref, body):
        self.said.append((ref, body))

    def update_body(self, ref, body):
        self.bodies.append(body)
        self.ticket = self.ticket.model_copy(update={"raw": body})

    def set_state(self, ref, state, reason=None, *, needs_person=None):
        self.moves.append((ref, state))
        return True

    def mention(self, login):
        return f"@{login}"


def _ticket(**over) -> Ticket:
    base = dict(id="#41", title="Pay the scenarios", repo="acme/app", objective="x",
                acceptance_criteria=[AcceptanceCriterion(
                    text="The 12 scenarios of table B8 of the decision package are covered")],
                author="mara", raw="Executes **REQ-0012**\n\nThe scenarios of table B8.")
    base.update(over)
    return Ticket(**base)


class _World:
    def __init__(self, monkeypatch, *, ticket=None, ledger=None, role=None, state="open"):
        import beeverforge.memory.store as loop_store

        self.ledger: list = list(ledger or [])
        self.ticket = ticket or _ticket()
        self.tracker = _Tracker(self.ticket)
        self.tracker.state = state
        self.role = role or _Role(_answer_from_the_record())
        self.project = SimpleNamespace(
            name="acme", language="en", repo_path="/x",
            tracker=SimpleNamespace(kind="github", repo="acme/app", options={}),
            forge=SimpleNamespace(kind="github", repo="acme/app", options={}))
        self.loops_opened: list = []
        monkeypatch.setattr(loop_store, "read", lambda name, **_k: list(self.ledger))
        monkeypatch.setattr(loop_store, "write",
                            lambda name, rows: self.ledger.extend(rows) or len(rows))
        self.tick = iter(f"2026-12-09T10:{n // 60:02d}:{n % 60:02d}+00:00" for n in range(10_000))

    def ask(self, questions, *, trigger=ask.MATERIAL, once=False, role=None):
        return asks.ask_first(self.project, self.tracker, self.tracker.ticket, questions,
                              trigger=trigger, lang="en", repo="acme/app",
                              role_factory=role or self.role, now=lambda: next(self.tick),
                              poster="beeverforge-bot", once=once)

    def rounds(self):
        return [x for x in self.ledger if (x.context or {}).get(ask.CTX_PO_ROUND)]

    def waiting(self):
        from beeverforge.memory.ledger import CARD_QUESTION, waiting

        return [x for x in waiting(self.ledger, kind=CARD_QUESTION)]


def _sweep_loop(ts="2026-12-09T10:00:00+00:00"):
    from beeverforge.memory.ledger import CARD_QUESTION, open_loop

    return open_loop(CARD_QUESTION, "41", owner="techlead", about="abc", ts=ts, context={
        "requester": "mara", "poster": "bot", "asked_at": ts, "paths": "",
        "question": QUESTION, "repo": "o/r", "language": "en", "gap_keys": "",
        ask.CTX_TRIGGER: ask.MATERIAL, ask.CTX_REQUIREMENT: "12"})


def _sweep(monkeypatch, loops, comments):
    from tests.test_a_question_reaches_the_person_who_asked import _Sweep

    s = _Sweep(monkeypatch, loops=loops, comments=comments)
    bodies: list = []
    s.tracker.get_ticket = lambda ref: SimpleNamespace(state="open", title="t", state_reason="",
                                                       raw="Executes **REQ-0012**")
    s.tracker.update_body = lambda ref, body: bodies.append(body)
    s.bodies = bodies
    return s
