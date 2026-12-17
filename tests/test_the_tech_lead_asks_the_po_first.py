"""The Tech Lead asks the product role first, and the person only what the record cannot settle
(flow v2 S4: #1014, and the ask half of #1019).

THE FOUR CASES OF #1014, with a fake consult standing in for the product role:
  the answer is in the record      -> the card carries the quoted passage and goes back to TO-DO;
  it is not in the record          -> ONE comment to the requester, in business words, the card parked;
  the record is contradictory      -> the same comment, with both passages;
  no answer arrives                -> the person is asked, and chased once after 48 hours.

And what makes them safe: an answer counts only when every passage it quotes is found in the record
the CODE read (never the role's own grade); a question gets one round; a requirement spends two
questions; the counts live in the ledger, so a restart cannot reset them.
"""

from __future__ import annotations

import contextlib
import json
from types import SimpleNamespace

import pytest

from beeverforge.contracts import AcceptanceCriterion, JobState, Ticket
from beeverforge.knowledge import ask
from beeverforge.knowledge.ask import Entry
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import asks

# ── the record, and the role ────────────────────────────────────────────────────────────────────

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


# ── what an answer must be, to count (pure) ─────────────────────────────────────────────────────

@pytest.mark.parametrize("quote, kind, ref", [
    (B8, ask.DECISION, "REQ-0012"),
    ("Late fee: 2% after 30 days", ask.GLOSSARY, "Late fee"),
    ("charged once per invoice", ask.CRITERION, "REQ-0007"),
    ("issued within 14 days", ask.DOCUMENT, "policy/refunds.md"),
])
def test_an_answer_quoting_a_decision_a_term_a_criterion_or_a_document_passage_counts(
        quote, kind, ref):
    judged = ask.judge(f'It says "{quote}".', RECORD)
    assert judged.accepted
    assert [(c.kind, c.ref) for c in judged.citations] == [(kind, ref)]


def test_whitespace_case_and_table_pipes_do_not_hide_a_passage():
    record = [Entry(ask.DECISION, "REQ-0003", "| Pays on   DAY 30 | no refund |")]
    assert ask.judge('"pays on day 30"', record).accepted


@pytest.mark.parametrize("answer, why", [
    ("It pays on day 30.", "nothing quoted is an opinion"),
    ('It says "B8.4 pays on day 90 and never refunds".', "a passage the record does not hold"),
    (f'It says "{B8}" and also "Everything is refunded in full always".',
     "one real passage does not launder a fabricated one"),
    ('It says "day 30".', "a quotation shorter than the minimum matches anything"),
    ("", "an empty answer"),
])
def test_an_answer_the_record_does_not_hold_is_not_an_answer(answer, why):
    assert not ask.judge(answer, RECORD).accepted, why


def test_the_roles_own_confidence_is_never_read():
    """A grade is what a fabricated citation reaches (ADR-0048 refutation 3): only the code's own
    check against the record counts, and `judge` takes no grade at all."""
    import inspect

    assert list(inspect.signature(ask.judge).parameters) == ["answer", "record"]


def test_a_role_that_says_the_record_disagrees_with_itself_is_never_an_answer():
    said = f'CONTRADICTION: "{B8}" against "Late fee: 2% after 30 days of delay"'
    judged = ask.judge(said, RECORD)
    assert judged.outcome == ask.CONTRADICTORY and not judged.accepted
    assert len(judged.citations) == 2, "both passages travel to the person"


def test_the_record_is_read_from_the_requirements_decisions_criteria_glossary_and_documents():
    from beeverforge.product.corpus import Corpus, Requirement
    from beeverforge.product.domain import Domain, Fact

    body = ("## What must be true\n\n- The fee is charged once per invoice\n\n"
            "## Decisions taken during execution\n\n| Date | Decision | Who |\n|---|---|---|\n"
            "| 2026-11-02 | Table B8 pays on day 30 | mara, card #41 |\n")
    corpus = Corpus(requirements=[Requirement(number=12, slug="fees", path="0012-fees.md",
                                              body=body)])
    domain = Domain(facts=[Fact(term="Late fee", body="2% after 30 days", status="confirmed",
                                source="mara")])
    record = ask.record_of(corpus, domain, [("policy/refunds.md", "Refunds in 14 days.")])
    held = {(e.kind, e.ref) for e in record}
    assert (ask.DECISION, "REQ-0012") in held and (ask.CRITERION, "REQ-0012") in held
    assert (ask.GLOSSARY, "Late fee") in held and (ask.DOCUMENT, "policy/refunds.md") in held
    assert any("pays on day 30" in e.text for e in record if e.kind == ask.DECISION)


# ── the four cases of #1014 ─────────────────────────────────────────────────────────────────────

def test_case_1_the_answer_is_in_the_record_the_card_carries_it_and_goes_back_to_the_queue(
        monkeypatch):
    w = _World(monkeypatch)

    result = w.ask([QUESTION])

    assert result.outcome == asks.ANSWERED and result.answered == 1 and result.asked == 0
    [body] = w.tracker.bodies
    assert f'"{B8}"' in body and "decision recorded on REQ-0012" in body
    assert body.startswith("Executes **REQ-0012**"), "what the card said is untouched"
    assert [m[1] for m in w.tracker.moves] == [JobState.NEEDS_REFINEMENT, JobState.TODO], (
        "parked and returned through the card's door: the card ends in TO-DO, not in progress")
    assert not w.waiting(), "nobody was asked"
    [round_] = w.rounds()
    assert round_.outcome == ask.PO_ANSWERED and round_.context[ask.CTX_REQUIREMENT] == "REQ-12"
    assert len(w.role.asked) == 1 and ask.CONTRADICTION in w.role.asked[0], (
        "the role is told to quote, and how to say the record disagrees")


def test_case_2_it_is_not_in_the_record_so_the_requester_is_asked_once_in_business_words(
        monkeypatch):
    w = _World(monkeypatch, role=_Role("The record does not say."))

    result = w.ask([QUESTION])

    assert result.outcome == asks.ASKED and result.asked == 1 and result.answered == 0
    [(ref, body)] = w.tracker.said
    first, *_ = body.splitlines()
    assert first.startswith("[beeverforge:question] ") and all(ord(c) < 128 for c in first)
    assert "@mara" in body and QUESTION in body
    assert "looked in the product's record" in body
    assert "gate" not in body and "okf" not in body.lower(), "business language, no jargon"
    assert not w.tracker.bodies, "nothing was written on the card: nothing was settled"
    assert [m[1] for m in w.tracker.moves] == [JobState.NEEDS_REFINEMENT]
    [loop] = w.waiting()
    assert loop.subject == "41" and loop.context["requester"] == "mara"
    assert loop.context[ask.CTX_TRIGGER] == ask.MATERIAL
    assert loop.context[ask.CTX_REQUIREMENT] == "12"
    [round_] = w.rounds()
    assert round_.outcome == ask.PO_COULD_NOT


def test_case_3_a_contradictory_record_goes_to_the_person_with_both_passages(monkeypatch):
    said = f'CONTRADICTION: "{B8}" but also "Late fee: 2% after 30 days of delay"'
    w = _World(monkeypatch, role=_Role(said))

    result = w.ask([QUESTION])

    assert result.outcome == asks.ASKED
    [(_, body)] = w.tracker.said
    assert "two different things" in body and B8 in body and "2% after 30 days" in body
    assert not w.tracker.bodies
    assert w.rounds()[0].outcome == ask.PO_CONTRADICTORY


@pytest.mark.parametrize("role", [
    _Role(None), _Role(boom=True), _Role("The record does not say.", record=[]),
], ids=["no answer arrives", "the role is away", "the record is empty"])
def test_case_4_no_answer_arrives_so_the_person_is_asked(monkeypatch, role):
    w = _World(monkeypatch, role=role)
    result = w.ask([QUESTION])
    assert result.outcome == asks.ASKED and len(w.waiting()) == 1
    assert w.rounds()[0].outcome == ask.PO_COULD_NOT


def test_a_fabricated_citation_is_asked_to_the_person_and_never_written_on_the_card(monkeypatch):
    w = _World(monkeypatch, role=_Role('The register says "B8.9 pays everybody on day 5 always".'))
    result = w.ask([QUESTION])
    assert result.outcome == asks.ASKED and not w.tracker.bodies


def test_what_the_record_settled_is_written_and_only_the_rest_is_asked(monkeypatch):
    def says(question):
        return (_answer_from_the_record() if "B8" in question else "The record does not say.")

    w = _World(monkeypatch, role=_Role(says))
    result = w.ask([QUESTION, "Which currency does the fee use?"])

    assert result.outcome == asks.ASKED and result.answered == 1 and result.asked == 1
    assert len(w.tracker.bodies) == 1 and B8 in w.tracker.bodies[0]
    asked_text = w.tracker.said[-1][1]
    assert "Which currency" in asked_text and QUESTION not in asked_text.split("\n\n", 1)[0]
    assert any(B8 in body for _ref, body in w.tracker.said[:-1]), (
        "what was settled is said on the card before the question")


def test_nobody_the_tracker_can_notify_means_the_caller_decides(monkeypatch):
    w = _World(monkeypatch, role=_Role("The record does not say."),
               ticket=_ticket(author="beeverforge-bot[bot]", requester="U04ABC"))
    result = w.ask([QUESTION])
    assert result.outcome == asks.NOBODY and not result.took_the_card
    assert not w.waiting() and not w.tracker.moves
    assert "nobody" in w.tracker.said[0][1]


# ── the bounds, and a restart ───────────────────────────────────────────────────────────────────

def test_a_third_question_of_the_requirement_goes_straight_to_the_person(monkeypatch):
    w = _World(monkeypatch, role=_Role("The record does not say."))
    w.ask(["First question about the fee?"])
    w.ask(["Second question about the fee?"])
    assert len(w.role.asked) == 2 and ask.po_rounds(w.ledger, "REQ-12") == 2

    w.ask(["Third question about the fee?"])

    assert len(w.role.asked) == 2, "the product role was not asked a third time"
    assert any("Third question" in x.context.get("question", "") for x in w.waiting())


def test_the_same_question_is_never_put_to_the_role_twice(monkeypatch):
    w = _World(monkeypatch, role=_Role("The record does not say."))
    w.ask([QUESTION])
    w.ask([QUESTION])
    assert len(w.role.asked) == 1


def test_the_counts_live_in_the_ledger_so_a_restart_cannot_reset_them(monkeypatch):
    first = _World(monkeypatch, role=_Role("The record does not say."))
    first.ask(["First question about the fee?"])
    first.ask(["Second question about the fee?"])
    spent = list(first.ledger)

    restarted = _World(monkeypatch, ledger=spent, role=_Role(_answer_from_the_record()))
    restarted.ask(["A question the record could settle?"])

    assert restarted.role.asked == [], "the restarted worker still knew the requirement was spent"
    assert any("could settle" in x.context.get("question", "") for x in restarted.waiting())


def test_a_requirement_with_no_questions_left_does_not_borrow_another_ones(monkeypatch):
    w = _World(monkeypatch, role=_Role("The record does not say."))
    w.ask(["First question about the fee?"])
    w.ask(["Second question about the fee?"])
    other = _World(monkeypatch, ledger=w.ledger, role=_Role(_answer_from_the_record()),
                   ticket=_ticket(id="#77", raw="Executes **REQ-0030**"))
    assert other.ask([QUESTION]).outcome == asks.ANSWERED


def test_a_spent_requirement_with_nobody_to_notify_comments_once_not_every_hour(monkeypatch):
    """The review's F1 on #1052: with the requirement's two rounds spent no round row was written,
    so `once` never saw the question as asked and the card was commented on at every hourly round."""
    w = _World(monkeypatch, role=_Role("The record does not say."),
               ticket=_ticket(author="beeverforge-bot[bot]", requester="U04ABC"))
    w.ask(["First question about the fee?"])
    w.ask(["Second question about the fee?"])
    before = len(w.tracker.said)

    for _ in range(3):
        w.ask(["Third question about the fee?"], once=True)

    assert len(w.tracker.said) == before + 1, "the same unaddressed question was commented again"
    assert len(w.role.asked) == 2, "the spent requirement was never put to the role again"
    assert ask.po_rounds(w.ledger, "REQ-12") == 2, "the marker is not a round with the role"


def test_the_marker_of_a_question_not_put_to_the_role_survives_a_restart(monkeypatch):
    first = _World(monkeypatch, role=_Role("The record does not say."))
    first.ask(["First question about the fee?"])
    first.ask(["Second question about the fee?"])
    first.ask(["Third question about the fee?"], once=True)
    restarted = _World(monkeypatch, ledger=list(first.ledger),
                       role=_Role("The record does not say."))

    assert restarted.ask(["Third question about the fee?"], once=True).note == "already asked"


def test_at_most_three_questions_ride_one_card(monkeypatch):
    w = _World(monkeypatch, role=_Role("The record does not say."))
    result = w.ask([f"Question number {n} about the fee?" for n in range(6)])
    assert result.asked == 3


def test_a_trigger_looked_at_every_hour_asks_nothing_twice(monkeypatch):
    w = _World(monkeypatch, role=_Role("The record does not say."))
    assert w.ask([QUESTION], trigger=ask.REQUIREMENT_PARK, once=True).outcome == asks.ASKED
    again = w.ask([QUESTION], trigger=ask.REQUIREMENT_PARK, once=True)
    assert again.outcome == asks.DID_NOT_ASK and len(w.tracker.said) == 1


# ── nothing fails in silence ────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _no_round_kept_from_another_test():
    """The rounds a failed write keeps live in the process: none crosses from one test to the
    next."""
    kept = getattr(asks, "_UNCOUNTED", {})
    kept.clear()
    yield
    kept.clear()


def test_an_unreadable_ledger_asks_nothing_and_says_so(monkeypatch, caplog):
    """THE REAL STORE, failing as it fails: `records_of_kind` raises `StoreUnreadable`, which
    `memory/store.read` turns into an empty memory for every other reader -- and which the asks
    must not read as "nothing was ever asked" (the review of #1052)."""
    import beeverforge.memory.store as loop_store
    from beeverforge.observability.query import StoreUnreadable

    real_read = loop_store.read
    w = _World(monkeypatch)
    monkeypatch.setattr(loop_store, "read", real_read)

    def unreadable(project, kind, *, limit=500, **_kw):
        raise StoreUnreadable("the telemetry store did not answer")

    monkeypatch.setattr("beeverforge.observability.query.records_of_kind", unreadable)
    with caplog.at_level("WARNING"):
        result = w.ask([QUESTION], once=True)
    assert result.outcome == asks.DID_NOT_ASK and "ledger" in result.degraded
    assert "BEEVERFORGE_ASK_NO_LEDGER" in caplog.text
    assert not w.tracker.said and not w.role.asked, (
        "a question was put on an empty memory nobody could tell from a lost one")
    assert loop_store.read("acme") == [], "every other reader keeps the degraded read"


def test_a_round_the_ledger_did_not_take_is_not_asked_again_in_the_next_round(monkeypatch,
                                                                               caplog):
    import beeverforge.memory.store as loop_store

    w = _World(monkeypatch, role=_Role("The record does not say."),
               ticket=_ticket(author="beeverforge-bot[bot]", requester="U04ABC"))
    monkeypatch.setattr(loop_store, "write", lambda name, rows: 0)
    with caplog.at_level("WARNING"):
        for _ in range(3):
            w.ask([QUESTION], once=True)

    assert "BEEVERFORGE_ASK_ROUND_UNCOUNTED" in caplog.text
    assert len(w.role.asked) == 1, "a round the ledger did not take was put to the role again"
    assert len(w.tracker.said) == 1, "the unaddressed question was commented on every round"

    # the ledger takes rows again: the round it lost is written with the next ones
    monkeypatch.setattr(loop_store, "write",
                        lambda name, rows: w.ledger.extend(rows) or len(rows))
    w.ask(["Another question about the fee?"], once=True)
    assert ask.had_its_round(w.ledger, "41", ask_hash(QUESTION)), (
        "the round kept in the process never reached the ledger")
    assert not getattr(asks, "_UNCOUNTED", {}).get("acme")


def ask_hash(question: str) -> str:
    from beeverforge.knowledge import gather as g

    return g.question_hash([question])


def test_the_sweeps_keywords_are_the_real_record_answers():
    """The sweep calls `ProductModule(...).record_answer(..., requirement=N)`; a fake module
    takes any keyword, so the real signature is bound here."""
    import inspect

    from beeverforge.product.module import ProductModule

    inspect.signature(ProductModule.record_answer).bind(
        object(), about="fee", question="What is the fee?", answer="2%", said_by="mara",
        where="card #41", requirement=12)


def test_a_round_that_could_not_be_counted_is_said_loudly(monkeypatch, caplog):
    w = _World(monkeypatch)
    import beeverforge.memory.store as loop_store

    monkeypatch.setattr(loop_store, "write", lambda name, rows: 0)
    with caplog.at_level("WARNING"):
        result = w.ask([QUESTION])
    assert "ledger" in result.degraded and "BEEVERFORGE_ASK_ROUND_UNCOUNTED" in caplog.text


def test_a_card_body_that_could_not_be_written_is_said_and_the_answer_stays_a_comment(
        monkeypatch, caplog):
    w = _World(monkeypatch)

    def refuse(ref, body):
        raise RuntimeError("protected")

    w.tracker.update_body = refuse
    with caplog.at_level("WARNING"):
        result = w.ask([QUESTION])
    assert "card" in result.degraded and "BEEVERFORGE_ASK_CARD_NOT_WRITTEN" in caplog.text
    assert any(B8 in body for _ref, body in w.tracker.said), "the answer is still on the card"


def test_a_role_that_blows_up_is_a_question_for_the_person_not_a_crash(monkeypatch):
    class Exploding:
        def __call__(self, project):
            raise RuntimeError("no module")

    w = _World(monkeypatch)
    result = w.ask([QUESTION], role=Exploding())
    assert result.outcome == asks.DID_NOT_ASK and "ask" in result.degraded


# ── what is written on the card is what readiness asked for (#1019) ─────────────────────────────

def test_the_quotation_on_the_card_is_what_the_readiness_check_counts_as_cited():
    from beeverforge.product import readiness

    ticket = _ticket()
    gates = ["test: pytest -q"]
    before = readiness.readiness(ticket, gates=gates)
    assert [p.kind for p in before] == [readiness.UNCITED_MATERIAL]

    # no double quotes in the line: only the blockquote makes it a quotation to the builder
    line = "Q: What does table B8 say? — A: B8.2 pays on day 30 (decision on REQ-0012)"
    body = ask.with_section(ticket.raw, "What the product's record says", [line])
    assert "\n> Q: What does table B8 say?" in body
    after = readiness.readiness(ticket.model_copy(update={"raw": body}), gates=gates)
    assert after == []
    assert ask.with_section(body, "What the product's record says", [line]) == body, (
        "a retried write adds nothing")


def _preflight_world(tmp_path, monkeypatch, ticket, *, sizer, role):
    """`_do_preflight` over a real clone with the sizer and the product role faked."""
    import beeverforge.credentials as bot_mod
    import beeverforge.factory as factory_mod
    from beeverforge.adapters.agent import registry as harnesses
    from beeverforge.adapters.forge import registry as forge_registry
    from beeverforge.contracts.project import Project, ProviderRef
    from tests.test_a_card_starts_only_when_it_is_ready import _origin_with_gates
    from tests.test_preflight import _FakeSizerAdapter

    world = _World(monkeypatch, ticket=ticket, role=role)
    origin = _origin_with_gates(tmp_path, "  test: pytest -q")
    monkeypatch.setattr(acts, "_tracker_for", lambda project: world.tracker)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: Project(
        name="books", repo_path="/work/books", language="en",
        tracker=ProviderRef(kind="github", repo="o/app")))
    monkeypatch.setattr(forge_registry, "clone_url_for",
                        lambda project, repo="", *, token=None: str(origin))
    monkeypatch.setattr(bot_mod, "forge_token", lambda: None)
    monkeypatch.setattr(factory_mod, "github_app_token_from_env", lambda: None)
    monkeypatch.setattr(acts, "_pf_emit", lambda *a, **kw: None)
    monkeypatch.setattr(asks, "po_role", role)
    sized: list = []
    monkeypatch.setitem(harnesses.HARNESSES, "claude_code",
                        lambda **kw: sized.append(1) or _FakeSizerAdapter(sizer))
    world.sized = sized
    return world


#: What the rehearsal answers for the card that points at table B8: it looked, and no tree holds it.
_NOT_IN_ANY_TREE = json.dumps({
    "verdict": "fit", "reasons": "one outcome", "plan": [],
    "missing": [{"criterion": 1, "needed": "table B8 of the decision package, which no tree holds",
                 "looked": ["the code checkout", "the product's documents"], "who": "requester",
                 "kind": "content"}]})


def test_a_card_citing_material_nobody_gave_the_builder_asks_the_role_and_quotes_it_unparked(
        tmp_path, monkeypatch):
    """NO NEEDS ACTION BEFORE A JOB EXISTS (ready-before-the-lane): the rehearsal, with the trees
    open, finds the material the card points at in none of them; the product role is asked first
    and its answer is quoted on the card — and the card waits in the backlog for its next door,
    never parked. (A pattern that reads "table B8 of the decision package" off the card's prose is
    a suspicion at a start door: it sends the card to the rehearsal, it does not refuse it.)"""
    from beeverforge.product import readiness
    from beeverforge.runtime.temporal.io import PreflightInput

    w = _preflight_world(tmp_path, monkeypatch, _ticket(), role=_Role(_answer_from_the_record()),
                         sizer=_NOT_IN_ANY_TREE)

    verdict = acts._do_preflight(PreflightInput(project="books", issue="#41"))

    assert verdict.verdict == "not_ready", "the floor is free: no job of the card exists"
    assert w.sized == [1], "the rehearsal judged it, with the trees open"
    assert len(w.role.asked) == 1 and "table B8" in w.role.asked[0]
    # the last write of the card carries the answer (its proofs, written where the kinds are —
    # proof at the source — went before it)
    body = w.tracker.bodies[-1]
    assert B8 in body
    assert readiness.readiness(w.tracker.ticket, gates=["test: pytest -q"]) == [], (
        "the card now cites what it needs: its next door can start it")
    assert JobState.NEEDS_REFINEMENT not in [m[1] for m in w.tracker.moves]
    assert w.waiting() == []


def test_what_the_record_cannot_say_is_asked_of_the_requester_and_the_card_is_never_parked(
        tmp_path, monkeypatch):
    from beeverforge.runtime.temporal.io import PreflightInput

    w = _preflight_world(tmp_path, monkeypatch, _ticket(), role=_Role("The record does not say."),
                         sizer=_NOT_IN_ANY_TREE)

    verdict = acts._do_preflight(PreflightInput(project="books", issue="#41"))

    assert verdict.verdict == "not_ready" and w.sized == [1]
    assert any("table B8" in body for _, body in w.tracker.said)
    assert JobState.NEEDS_REFINEMENT not in [m[1] for m in w.tracker.moves], (
        "no Needs Action before a job exists")
    assert w.waiting() == [], "nothing waits on a parked card: the conversation holds it"


def test_a_card_with_other_problems_too_goes_back_to_the_product_owner_with_the_one_sentence(
        tmp_path, monkeypatch):
    """Answering the material would not make the card ready, so the material is not asked about by
    itself: the card goes back to the BACKLOG awaiting refinement, and the product owner is put
    ONE question — the start check's one plain sentence, whole."""
    from beeverforge.runtime.temporal.io import PreflightInput

    # a second problem the record cannot settle: the deliverable is a decision, not code (a card
    # another card's text names is none since #1025 — what a card waits for is its decision)
    ticket = _ticket(acceptance_criteria=[AcceptanceCriterion(
        text="Covers table B8 of the decision package")], deliverable="decision")
    role = _Role(_answer_from_the_record())
    w = _preflight_world(tmp_path, monkeypatch, ticket, role=role,
                         sizer='{"verdict": "fit", "reasons": "ok"}')
    verdict = acts._do_preflight(PreflightInput(project="books", issue="#41"))
    assert verdict.verdict == "not_ready"
    [question] = role.asked
    assert "#41 needs refining before the factory can build it. The start check found:" in question
    assert verdict.reasons in question, "the one sentence, whole, is what the product owner reads"
    assert [m[1] for m in w.tracker.moves] == [JobState.SKIPPED], (
        "back in the backlog (the tracker's state for it), never in Needs Action: no run waits "
        "on anybody")


def test_a_sizer_that_cannot_size_asks_the_role_first_and_then_the_person(tmp_path, monkeypatch):
    from beeverforge.runtime.temporal.io import PreflightInput

    ticket = _ticket(acceptance_criteria=[AcceptanceCriterion(text="Fees are charged")],
                     raw="Executes **REQ-0012**")
    sizer = ('{"verdict": "unclear", "reasons": "vague", '
             '"questions": ["When does table B8 pay?"]}')
    w = _preflight_world(tmp_path, monkeypatch, ticket, role=_Role(_answer_from_the_record()),
                         sizer=sizer)

    verdict = acts._do_preflight(PreflightInput(project="books", issue="#41"))

    assert verdict.verdict == "unclear" and w.sized == [1]
    assert B8 in w.tracker.bodies[0]
    assert JobState.NEEDS_REFINEMENT not in [m[1] for m in w.tracker.moves], (
        "no Needs Action before a job exists: the card waits in the backlog")


def test_a_sizer_question_the_record_cannot_settle_goes_to_the_requester(tmp_path, monkeypatch):
    from beeverforge.runtime.temporal.io import PreflightInput

    ticket = _ticket(acceptance_criteria=[AcceptanceCriterion(text="Fees are charged")],
                     raw="Executes **REQ-0012**")
    sizer = '{"verdict": "unclear", "reasons": "vague", "questions": ["Which currency?"]}'
    w = _preflight_world(tmp_path, monkeypatch, ticket, role=_Role("The record does not say."),
                         sizer=sizer)
    verdict = acts._do_preflight(PreflightInput(project="books", issue="#41"))
    assert verdict.verdict == "unclear"
    assert any("Which currency?" in body for _, body in w.tracker.said)
    assert JobState.NEEDS_REFINEMENT not in [m[1] for m in w.tracker.moves]


def test_a_material_question_that_reached_nobody_is_not_put_to_the_product_owner_again(
        tmp_path, monkeypatch):
    """The only thing stopping the card is material nobody gave the builder. The record cannot say
    and nobody this tracker can notify was asked: the question is on the card, once, and the
    refusal that returns the card to the backlog puts no second one to the product owner.

    BEFORE THE LANE (ready-before-the-lane) the rehearsal is what finds the material in no tree,
    and the refusal's own routing is what asks — one routing, so one question: the card is told
    why it went back, the product's record is asked once, and nobody is recorded as waited on."""
    from beeverforge.runtime.temporal.io import PreflightInput

    ticket = _ticket(author="beeverforge-bot[bot]", requester="U04ABC")
    w = _preflight_world(tmp_path, monkeypatch, ticket, role=_Role("The record does not say."),
                         sizer=_NOT_IN_ANY_TREE)

    verdict = acts._do_preflight(PreflightInput(project="books", issue="#41"))

    assert verdict.verdict == "not_ready" and w.sized == [1], "the rehearsal judged it"
    assert len(w.role.asked) == 1, "the question was put to the role twice"
    # the platform's own line on the proofs (proof at the source) is no question and no refusal
    said = [text for _ref, text in w.tracker.said
            if not text.startswith(("How each acceptance criterion is proven",
                                    "Before this card starts:"))]
    [question] = [t for t in said if t.startswith("Before starting, the product's record did "
                                                  "not settle")]
    [refusal] = [t for t in said if t != question]
    assert "table B8" in question
    assert "Back in the backlog" in refusal and "?" not in refusal.split("Reason:")[0], refusal
    assert w.waiting() == [], "a question was recorded for a person nobody could notify"


def test_a_sizer_with_nobody_to_ask_still_parks_the_card_unclear(tmp_path, monkeypatch):
    from beeverforge.runtime.temporal.io import PreflightInput

    ticket = _ticket(acceptance_criteria=[AcceptanceCriterion(text="Fees are charged")],
                     author="beeverforge-bot[bot]", requester="U04ABC")
    sizer = '{"verdict": "unclear", "reasons": "vague", "questions": ["Which currency?"]}'
    _preflight_world(tmp_path, monkeypatch, ticket, role=_Role("The record does not say."),
                     sizer=sizer)
    verdict = acts._do_preflight(PreflightInput(project="books", issue="#41"))
    assert verdict.verdict == "unclear" and verdict.questions == ["Which currency?"]


# ── the REQUIREMENT park ────────────────────────────────────────────────────────────────────────

def test_a_job_parked_for_the_requirement_asks_the_record_once_and_not_every_hour(monkeypatch):
    w = _World(monkeypatch, role=_Role("The record does not say."))
    monkeypatch.setattr(acts, "_tracker_for", lambda project: w.tracker)
    monkeypatch.setattr(asks, "po_role", w.role)
    note = "pre-flight: can't size this ticket — which tax applies?"

    first = acts._ask_about_a_requirement_park(w.project, "#41", note)
    again = acts._ask_about_a_requirement_park(w.project, "#41", note)

    assert first.outcome == asks.ASKED and "which tax applies" in w.tracker.said[0][1]
    assert again.outcome == asks.DID_NOT_ASK and len(w.tracker.said) == 1
    assert w.waiting()[0].context[ask.CTX_TRIGGER] == ask.REQUIREMENT_PARK


def test_a_park_the_record_settles_is_answered_on_the_card(monkeypatch):
    w = _World(monkeypatch, role=_Role(_answer_from_the_record()))
    monkeypatch.setattr(acts, "_tracker_for", lambda project: w.tracker)
    monkeypatch.setattr(asks, "po_role", w.role)
    result = acts._ask_about_a_requirement_park(w.project, "#41", "the ticket is unclear")
    assert result.outcome == asks.ANSWERED and B8 in w.tracker.bodies[0]


def test_the_watch_round_asks_before_it_escalates_a_requirement_park():
    """The wiring of the round, which needs a live engine to run: the park's cause is read, the
    record is asked once, and a settled park is resumed (inspection, as the workflow's wiring is)."""
    import inspect

    src = inspect.getsource(acts)
    watch = src[src.index("if verdict_now.cause == CAUSE_REQUIREMENT_PARK"):]
    watch = watch[:watch.index("tempered = temper(")]
    assert "_ask_about_a_requirement_park" in watch
    assert 'asked.outcome == "answered"' in watch and "_resume_or_owe_the_settled_park" in watch
    helper = src[src.index("async def _resume_what_the_record_settled"):]
    helper = helper[:helper.index("def _ask_about_a_requirement_park")]
    assert '"act_on_impediment", args=["resume", ""]' in helper


# ── the answer of the person, and the 48-hour chase ─────────────────────────────────────────────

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


def test_the_persons_answer_is_a_decision_on_the_requirement_and_is_written_on_the_card(
        monkeypatch):
    from beeverforge.adapters.tracker.base import TicketComment

    answer = TicketComment(author="mara", body="B8.1 pays on day 1; the rest on day 30.",
                           created_at="2026-12-09T11:00:00+00:00")
    s = _sweep(monkeypatch, [_sweep_loop()], [answer])

    assert s.run().startswith("answered:1")

    (call,) = s.module.calls
    assert call["requirement"] == 12 and call["said_by"] == "mara", (
        "recorded as a decision on the requirement, so the role answers it alone next time")
    [body] = s.bodies
    assert "B8.1 pays on day 1; the rest on day 30." in body and QUESTION in body
    assert "What mara answered" in body
    assert s.tracker.moves == [("41", JobState.TODO)], "the card is back in the queue"
    assert not s.into_bundle, "a question about a requirement describes no file"


def test_a_gather_question_is_untouched_by_all_of_this(monkeypatch):
    """The ADR-0048 gather is about a FILE: its answer is a fact about the file, never a decision
    on a requirement and never written into the card's body."""
    from beeverforge.adapters.tracker.base import TicketComment
    from tests.test_a_question_reaches_the_person_who_asked import _loop

    answer = TicketComment(author="mara", body="2% after 30 days.",
                           created_at="2026-09-06T11:00:00+00:00")
    s = _sweep(monkeypatch, [_loop()], [answer])
    s.run()
    assert "requirement" not in s.module.calls[0] and s.bodies == []


def test_the_chase_after_two_days_is_the_same_number_the_ask_module_states():
    assert acts.CARD_QUESTION_CHASE_AFTER_HOURS == ask.CHASE_AFTER_HOURS == 48.0


# ── the person's answer to a requirement-park question resumes the parked job ───────────────────

def _park_loop():
    from dataclasses import replace

    loop = _sweep_loop()
    return replace(loop, context={**loop.context, ask.CTX_TRIGGER: ask.REQUIREMENT_PARK})


def test_the_persons_answer_to_a_park_question_records_that_a_resume_is_due(monkeypatch):
    from beeverforge.adapters.tracker.base import TicketComment
    from beeverforge.memory.ledger import RESUME_DUE, waiting

    answer = TicketComment(author="mara", body="Use the 2% rule.",
                           created_at="2026-12-09T11:00:00+00:00")
    s = _sweep(monkeypatch, [_park_loop()], [answer])
    s.run()
    due = waiting(s.written, kind=RESUME_DUE)
    assert [d.subject for d in due] == ["41"], "the sweep stays sync: it only says a resume is due"


def test_an_answer_to_any_other_question_owes_no_resume(monkeypatch):
    from beeverforge.adapters.tracker.base import TicketComment
    from beeverforge.memory.ledger import RESUME_DUE, waiting

    answer = TicketComment(author="mara", body="B8 pays on day 30.",
                           created_at="2026-12-09T11:00:00+00:00")
    s = _sweep(monkeypatch, [_sweep_loop()], [answer])
    s.run()
    assert waiting(s.written, kind=RESUME_DUE) == []


class _Engine:
    def __init__(self, fail=0):
        self.signals: list = []
        self.fail = fail

    def handle(self, client, project, ticket):
        engine = self

        class _H:
            async def signal(self, name, args=()):
                if engine.fail:
                    engine.fail -= 1
                    raise RuntimeError("engine away")
                engine.signals.append((ticket, name, list(args)))
        return _H()


def _due_row():
    from beeverforge.memory.ledger import RESUME_DUE, open_loop

    return open_loop(RESUME_DUE, "41", owner="techlead", about="abc", ts="2026-12-09T12:00:00+00:00")


async def _tick(monkeypatch, engine, ledger, parked):
    import beeverforge.runtime.temporal.view as view

    monkeypatch.setattr(view, "job_handle", engine.handle)
    return await acts._resume_what_is_due(object(), "acme", ledger, parked)


async def test_within_one_watch_tick_the_parked_job_is_resumed_once_and_never_twice(monkeypatch):
    from beeverforge.memory.ledger import RESUME_DUE, waiting

    engine = _Engine()
    ledger = [_due_row()]
    rows = await _tick(monkeypatch, engine, ledger, {"#41": ("sig", "requirement")})
    assert engine.signals == [("#41", "act_on_impediment", ["resume", ""])]
    ledger += rows
    assert waiting(ledger, kind=RESUME_DUE) == []
    await _tick(monkeypatch, engine, ledger, {"#41": ("sig", "requirement")})
    assert len(engine.signals) == 1, "a resume that landed is never sent again"


async def test_a_failed_resume_is_logged_with_its_code_and_retried_on_the_next_tick(
        monkeypatch, caplog):
    from beeverforge.memory.ledger import RESUME_DUE, waiting

    engine = _Engine(fail=1)
    ledger = [_due_row()]
    with caplog.at_level("WARNING"):
        rows = await _tick(monkeypatch, engine, ledger, {"#41": ("sig", "requirement")})
    assert "BEEVERFORGE_RESUME_FAILED" in caplog.text and rows == []
    assert waiting(ledger, kind=RESUME_DUE), "still due"
    rows = await _tick(monkeypatch, engine, ledger, {"#41": ("sig", "requirement")})
    assert len(engine.signals) == 1 and waiting(ledger + rows, kind=RESUME_DUE) == []


async def test_a_settled_park_whose_resume_fails_owes_the_resume_and_the_next_round_pays_it(
        monkeypatch):
    """The review's F2 on #1052: the watch round's park branch moved the card back to TO-DO, the
    resume failed, and nothing recorded the debt, so the next round (which finds the question
    already asked) never resumed the job and it held its lane."""
    import beeverforge.runtime.temporal.view as view
    from beeverforge.memory.ledger import RESUME_DUE, waiting

    engine = _Engine(fail=1)
    monkeypatch.setattr(view, "job_handle", engine.handle)

    sent, owed = await acts._resume_or_owe_the_settled_park(object(), "acme", "#41")

    assert not sent and waiting(owed, kind=RESUME_DUE), "the failed resume is a debt in the ledger"
    paid = await acts._resume_what_is_due(object(), "acme", owed, {"#41": ("sig", "requirement")})
    assert engine.signals == [("#41", "act_on_impediment", ["resume", ""])]
    assert waiting(owed + paid, kind=RESUME_DUE) == []


async def test_a_settled_park_whose_resume_lands_owes_nothing(monkeypatch):
    import beeverforge.runtime.temporal.view as view

    engine = _Engine()
    monkeypatch.setattr(view, "job_handle", engine.handle)
    assert await acts._resume_or_owe_the_settled_park(object(), "acme", "#41") == (True, [])


async def test_a_job_that_is_no_longer_parked_is_not_signalled_and_the_debt_is_closed(
        monkeypatch):
    from beeverforge.memory.ledger import RESUME_DUE, waiting

    engine = _Engine()
    ledger = [_due_row()]
    rows = await _tick(monkeypatch, engine, ledger, {})
    assert engine.signals == [] and waiting(ledger + rows, kind=RESUME_DUE) == []


def test_the_watch_round_pays_the_debt_before_its_clean_return_and_adds_no_second_signal():
    import inspect

    src = inspect.getsource(acts)
    watch = src[src.index("async def techlead_watch"):src.index("async def _resume_what_is_due")]
    assert watch.index("_resume_what_is_due") < watch.index('return "clean"')
    assert '.signal(' in watch and watch.count("act_on_impediment") == 1, (
        "the round's one resume site is untouched")
