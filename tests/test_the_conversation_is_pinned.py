# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.memory.store as loop_store
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.memory.transcript import TRANSCRIPT_KIND
from beeverforge.product import channel as pc
from beeverforge.product import engine
from beeverforge.product.authoring import WriteResult
from beeverforge.product.config import ProductLink
from beeverforge.product.corpus import Corpus, Requirement
from beeverforge.product.key import product_key
from beeverforge.product.loader import ProductContext
from beeverforge.product.module import ProductModule
from beeverforge.product.queue import Proposed, QueueProposal, Readiness
from beeverforge.product.role import ProductAnswer, RequirementDraft
from beeverforge.product.triage import TriageReport
from tests.the_sink_door import SINK_DOOR

#: The product room. A bare message's conversation IS the room (the transport's key), which is how
#: a 1:1 client channel is actually used.
ROOM = "C0PROD"


ADMIN, CLIENT, OTHER = "U0ADMIN", "U0CLIENT", "U0OTHER"


LANG, AGENT, PROJECT = "pt-BR", "Nina", "books"


def _project(*, accept_on_behalf: bool = True) -> Project:
    """The suite's product room. IT LETS ITS ADMIN ACCEPT ON THE REQUESTER'S BEHALF (#266 slice 4).
    Most flows below have a client ask and the admin confirm, because what they pin is what a
    confirmation PERFORMS; since slice 4 bound the first yes to the requester, that is the
    `accept_on_behalf` path, and the room says so rather than every flow rewriting who asks. WHO
    may confirm is pinned in section 5, on the product's default (`accept_on_behalf=False`)."""
    return Project(name=PROJECT, repo_path="/t", language=LANG, channel_id="C0OPS",
                   product=ProductConfig(docs_repo="a/b", channel_id=ROOM, admins=[ADMIN],
                                         agent_name=AGENT, accept_on_behalf=accept_on_behalf))


def _req(number: int, title: str, **kw) -> Requirement:
    return Requirement(number=number, slug=f"r{number}", title=title,
                       path=f"requirements/{number:04d}-r{number}.md", **kw)


#: The base every flow that does not name a requirement reads: one text, still a proposal.
PRO_LABORE = _req(4, "Pró-labore")


class _Table:
    """The append-only telemetry table, in memory, behind the write AND the read.

    What `transcript.record` and the staging mirror (`messages.ask`/`answer`) write lands here, and
    what `transcript.recent` and `messages.pending`/`answer_of` read comes back out — so the
    conversation's memory and the panel's view of what is staged are the production code's own."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, rec) -> bool:
        self.rows.append({"project": rec.project, "kind": rec.kind, "ticket": rec.ticket,
                          "role": rec.role, "ts": rec.ts, "extra": dict(rec.extra)})
        return True

    def of_kind(self, project, kind, limit=500, **_kw) -> list[dict]:
        rows = [r for r in self.rows if r["project"] == project and r["kind"] == kind]
        return sorted(rows, key=lambda r: str(r["ts"]))[-limit:]

    def turns(self, thread: str) -> list[tuple[str, str, str]]:
        """`(role, text, actor)` for every transcript turn recorded under `thread`, in order.

        Read from the PRODUCT's partition — where the engine records since #266 slice 3 (ADR-0051
        D2: memory is keyed by the product, not the registry project). Where the turns land is the
        harness's to know; which turns they are is what every assertion below still pins."""
        return [(r["role"], r["extra"]["text"], r["extra"]["actor"])
                for r in self.of_kind(product_key(_project()), TRANSCRIPT_KIND)
                if r["ticket"] == thread]


@pytest.fixture()
def table(monkeypatch) -> _Table:
    t = _Table()
    monkeypatch.setattr(SINK_DOOR, lambda *a, **k: t)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind", t.of_kind)
    return t


@pytest.fixture()
def ledger(monkeypatch) -> list:
    """The loop ledger as a list, append-only like the real one."""
    rows: list = []
    monkeypatch.setattr(loop_store, "read", lambda project, **_k: list(rows))
    # the real `write` answers how many rows landed
    monkeypatch.setattr(loop_store, "write",
                        lambda project, loops, **_k: (rows.extend(loops), len(loops))[1])
    return rows


#: What the role says when the script has nothing more specific: a plain answer, no gesture.
PLAIN = ProductAnswer(ok=True, text="Hoje o extrato conciliado não muda — é o requisito 4.")


#: What the module composes when asked to introduce itself; the handler only passes it on.
INTRODUCED = "Nina: oi — eu cuido do produto de vocês. Hoje a base tem 1 requisito."


class _Module:
    """The product module with what leaves the process replaced — the model, the writes, the
    board — and the ledger's own verbs left real.

    `replies` maps a phrase to the answer the role gives any message containing it; anything else
    gets `PLAIN`. Every verb the conversation reaches is recorded in `calls`, in order. NOT a
    subclass: a verb this double does not declare raises, the handler answers "algo quebrou", and
    the test says so — rather than a real `ProductModule` method quietly reaching a forge."""

    def __init__(self, project, *, available: bool = True, replies: dict | None = None,
                 drafted: ProductAnswer | None = None, verdict: str = "neither",
                 acceptance: str = "neither", merged: bool = False, cards: tuple = (),
                 requirements: list | None = None, queue: tuple = ("12",)) -> None:
        self.project = project
        self.calls: list[tuple[str, dict]] = []
        self.replies = replies or {}
        self.drafted = drafted
        #: what the judge says of a reply to a PROPOSAL the word list cannot read (`confirmed`)
        self.verdict = verdict
        #: what the model says of a reply to "did it work?" the word list cannot read
        self.acceptance = acceptance
        #: whether a confirmed draft lands in the base (ADR-0047's first yes opens its cards)
        self.merged = merged
        #: the official cards `open_cards_for` opens for a draft that landed
        self.cards = list(cards)
        #: what `propose_queue` proposes to start
        self.queue = list(queue)
        self._board_tickets: list = []
        # an unreadable base carries an EMPTY corpus, exactly as `ProductContext` does in
        # production — which is what `_named_requirement` exists to tell from "no such number"
        reqs = list(requirements if requirements is not None else [PRO_LABORE])
        self._ctx = ProductContext(
            link=ProductLink(active=available, docs_repo="a/b",
                             reason="" if available else "o repositório a/b não respondeu"),
            corpus=Corpus(requirements=reqs) if available else Corpus())

    def _record(self, verb: str, **kw) -> None:
        self.calls.append((verb, kw))

    def verbs(self) -> list[str]:
        return [verb for verb, _ in self.calls]

    def asked(self, verb: str) -> list[dict]:
        return [kw for v, kw in self.calls if v == verb]

    # ── the ledger: ProductModule's own verbs, recorded on the way in ───────────────────────────
    def settle_acceptance(self, text):
        self._record("settle_acceptance", text=text)
        return ProductModule.settle_acceptance(self, text)

    def _judge_acceptance(self, text, **of):
        # the module's own: it reads the ledger FIRST and asks the model only with a delivery open
        return ProductModule._judge_acceptance(self, text, **of)

    # the conversation and the person a decision is scoped to (#266 slice 4) pass straight through
    def record_decisions(self, labels, *, channel="", **scope):
        self._record("record_decisions", labels=list(labels), channel=channel)
        return ProductModule.record_decisions(self, labels, channel=channel, **scope)

    def close_decisions_answered(self, *, channel="", **scope):
        self._record("close_decisions_answered", channel=channel)
        return ProductModule.close_decisions_answered(self, channel=channel, **scope)

    # ── the model ────────────────────────────────────────────────────────────────────────────────
    def context(self, **_kw):
        return self._ctx

    def _workspace(self):
        return None, None

    def _role(self):
        return SimpleNamespace(judge_acceptance=self._judged)

    def _judged(self, *, sandbox, workspace, reply, delivered):
        self._record("judge_acceptance", reply=reply, delivered=delivered)
        return self.acceptance

    def confirmed(self, reply, *, proposal):
        self._record("confirmed", reply=reply, proposal=proposal)
        return self.verdict

    #: what the role says when told an act it announced was not done — the same again for None
    again = None

    def answer(self, question, *, context="", conversation="", pending="", intake=None):
        self._record("answer", question=question, conversation=conversation, pending=pending,
                     intake=intake)
        if self.again and "THE PLATFORM DID NOT DO THE ACT" in conversation:
            return self.again
        for phrase, said in self.replies.items():
            if phrase in question:
                return said
        return PLAIN

    def draft(self, request, *, asked_by=""):
        self._record("draft", request=request, asked_by=asked_by)
        return self.drafted or ProductAnswer(ok=False, error="nada testável")

    def introduce(self, **_kw):
        self._record("introduce")
        return INTRODUCED

    # ── the writes: recorded, never performed ───────────────────────────────────────────────────
    def propose(self, answer, *, actor, asked_by="", date="", source="", on_own_behalf=False):
        self._record("propose", answer=answer, actor=actor, asked_by=asked_by, date=date,
                     source=source, **({"on_own_behalf": True} if on_own_behalf else {}))
        return WriteResult(ok=True, url="https://forge.example/pull/5", number=5,
                           merged=self.merged)

    def open_cards_for(self, number, *, actor, **_kw):
        self._record("open_cards_for", number=number, actor=actor)
        return [WriteResult(ok=True, ref=c) for c in self.cards]

    def stamp_acceptance(self, number, cards, *, actor, requester="", where="", **_kw):
        self._record("stamp_acceptance", number=number, cards=list(cards), actor=actor,
                     requester=requester, where=where)
        return [WriteResult(ok=True, ref=c) for c in cards]

    def file_defect(self, *, restated, reported_by, violates, severity="", source=""):
        self._record("file_defect", restated=restated, reported_by=reported_by,
                     violates=violates, severity=severity, source=source)
        return WriteResult(ok=True, ref="#88")

    def file_ticket(self, *, title, described, reported_by, source=""):
        self._record("file_ticket", title=title, described=described, reported_by=reported_by,
                     source=source)
        return WriteResult(ok=True, ref="#89", url="https://board.example/89")

    def record_decision(self, number, *, decision, actor, where=""):
        self._record("record_decision", number=number, decision=decision, actor=actor,
                     where=where)
        return WriteResult(ok=True)

    def note_fact(self, *, term, body, said_by, where=""):
        self._record("note_fact", term=term, body=body, said_by=said_by, where=where)
        return WriteResult(ok=True, ref="domain/fechamento.md")

    # the board this module keeps: every card it is asked about waits in the backlog, in the order
    # it was last given — what the reply is read back from (2026-12-13)
    def where_cards_are(self, numbers):
        return {n: (n, "backlog", "Backlog") for n in numbers}

    def backlog_order(self):
        return next((list(kw["numbers"]) for verb, kw in reversed(self.calls)
                     if verb == "reorder"), [])

    def reorder(self, numbers, *, actor, board=None):
        self._record("reorder", numbers=list(numbers), actor=actor)
        return [WriteResult(ok=True, ref=f"#{n}") for n in numbers]

    def promote(self, numbers, *, actor, board=None):
        self._record("promote", numbers=list(numbers), actor=actor)
        return [WriteResult(ok=True, ref=f"#{n}") for n in numbers]

    def accept(self, number, *, actor):
        self._record("accept", number=number, actor=actor)
        return WriteResult(ok=True)

    def drop(self, number, *, actor, reason=""):
        self._record("drop", number=number, actor=actor, reason=reason)
        return WriteResult(ok=True)

    def close_card(self, number, *, actor, in_favour_of=None, reason=""):
        self._record("close_card", number=number, actor=actor, in_favour_of=in_favour_of,
                     reason=reason)
        return WriteResult(ok=True)

    def correct_card(self, number, *, actor, text="", title=""):
        self._record("correct_card", number=number, actor=actor, text=text, title=title)
        return WriteResult(ok=True)

    def align_card(self, number, *, requirement, actor):
        self._record("align_card", number=number, requirement=requirement, actor=actor)
        return WriteResult(ok=True)

    def break_down(self, number, *, actor, asked_for, board=None):
        self._record("break_down", number=number, actor=actor, asked_for=asked_for)
        return [WriteResult(ok=True, ref="#40")]

    def refine(self, number, *, actor, tracker=None):
        self._record("refine", number=number, actor=actor)
        return WriteResult(ok=True)

    def baseline(self, **_kw):
        self._record("baseline")
        return WriteResult(ok=True, url="https://forge.example/pull/9")

    # ── the board reads ─────────────────────────────────────────────────────────────────────────
    def triage_board(self, **_kw):
        self._record("triage_board")
        return TriageReport(), ""

    def review_needs_action(self, **_kw):
        self._record("review_needs_action")
        return SimpleNamespace(decisions=[]), ""

    def propose_queue(self, **_kw):
        self._record("propose_queue")
        return Readiness(), QueueProposal(items=[Proposed(ticket=t) for t in self.queue]), ""


class _Conversation:
    """One product conversation, driven the way a transport drives it.

    `receipts` is every sentence handed to `notify`; `offers` is every `(text, token, approve,
    reject)` handed to `confirm`. `posts_buttons` is whether the transport managed to post them —
    False is a surface without interactive buttons, which gets the proposal back as prose."""

    def __init__(self, project, module, *, posts_buttons: bool = False) -> None:
        self.project, self.module = project, module
        self.posts_buttons = posts_buttons
        self.receipts: list[str] = []
        self.offers: list[tuple[str, str, str, str]] = []

    def _offer(self, text, token, approve, reject):
        self.offers.append((text, token, approve, reject))
        return self.posts_buttons

    def say(self, text: str, *, user: str, thread: str = ROOM, channel: str = ROOM,
            source: str = "", fingerprint: str = ""):
        """THE ONE PLACE THIS SUITE REACHES THE CONVERSATION: the turn engine, through the neutral
        `Message` (#266 slice 2) — the thread is the conversation, the room the one it lives in,
        the user the speaker. `source` is where the message came from (a permalink);
        `fingerprint` is what a click already verified. What comes back is rendered by the chat
        adapter's `deliver`, the one production renderer of a surface with two callbacks: the
        receipts to `notify`, a reply with options to `confirm`, and None when the buttons were
        posted."""
        replies = engine.turn(self.project,
                              engine.Message(project=self.project.name, conversation=thread,
                                             room=channel, speaker=user, text=text,
                                             source=source, fingerprint=fingerprint),
                              module=self.module)
        return pc.deliver(replies, notify=self.receipts.append, confirm=self._offer)


REQUEST = "preciso exportar o extrato em PDF"


DRAFTED = ProductAnswer(ok=True, draft=RequirementDraft(
    title="Exportar o extrato em PDF",
    must_be_true=["o extrato exportado mostra o mesmo saldo da tela"]))


ASKED_FOR = ProductAnswer(ok=True, text="Hoje não exportamos em PDF.", is_request=True)


def _asking(project, **kw) -> _Module:
    """A module whose role hears REQUEST as a request and drafts it."""
    return _Module(project, replies={"PDF": ASKED_FOR}, drafted=DRAFTED, **kw)


ASKS = ProductAnswer(ok=True, text="Preciso que vocês decidam isso.",
                     decisions=["fechar ou não os cards em Review"])
