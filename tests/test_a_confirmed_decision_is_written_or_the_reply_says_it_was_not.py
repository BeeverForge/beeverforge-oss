"""A decision a person confirmed is written, or the reply says it was not: "recorded" is never said over
nothing.

WHAT HAPPENED. In one evening a person confirmed what a dozen cards wait for and asked for cards to be
queued. The reply said the waits were recorded over a proposal of five other cards; the sentence that
named the twelve was dropped with the proposal, no wait was ever staged, and the platform saw it — it
logged that the reply claimed a write the turn did not make — and only watched. The next morning the
same role answered that the twelve were not recorded, and that it could not say which seven of the
cards the evening's confirmation covered.

THE RULES.
  1. What cards wait for and which cards are queued, said in one message, are ONE proposal that shows
     both, and one yes writes both. A start of the agreed work waits, and is said to wait.
  2. Each card is said, and recorded, by what its own write came to: written, already so, refused — or
     sent and not readable, which is never "recorded".
  3. A reply that says something was written on a turn that wrote nothing is READ, by a model, against
     what the platform did record (ADR-0031). A false one is written again, or stands with a line that
     says it was not; an honest reference to an earlier write is left alone.
  4. What every yes of the conversation wrote — the cards, the decision, who, when, and the result — is in
     the role's own files, whole, so a question about it days later has an answer.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import confirm as confirm_module
from beeverforge.product import facts, queueing, staging
from beeverforge.product.authoring import WriteResult
from beeverforge.product.role import read_answer
from tests.test_a_batch_of_decisions_is_one_proposal import (  # noqa: F401
    ADMIN,
    DOZEN,
    KEY,
    _clean_stage,
    _markers,
    _Module,
    _Project,
    _say,
    _staged,
)


@pytest.fixture
def board(monkeypatch):
    """The board and the Tech Lead as the queue's half of the yes meets them: every card waits in the
    backlog, and what was asked of the queue is kept."""
    asked: list[tuple] = []

    def _put(project, numbers, *, place, anchor, by, language):
        asked.append((list(numbers), place, anchor))
        return [queueing.Outcome(ref=n, queued=True, moved=True) for n in numbers]

    monkeypatch.setattr(queueing, "put_in_queue", _put)
    monkeypatch.setattr(queueing, "queue_said", lambda project, language, about=(): "The queue now.")
    return asked


def _yes(module):
    """The yes to what is staged, and the sentence with what it performed."""
    key, entry = staging.find_waiting(KEY, KEY, project=_Project(), person=ADMIN)
    return confirm_module.confirm(_Project(), key=key, entry=entry, module=module, user=ADMIN,
                                  lang="en")


class _Holds(_Module):
    """A module that reads back what a card waits for, as the real one does. `lost` are the cards
    whose write is not there afterwards, `unread` the ones that cannot be read."""

    def __init__(self, said, *, lost=(), unread=(), **kw):
        super().__init__(said, **kw)
        self.lost, self.unread, self.held = set(lost), set(unread), {}

    def correct_split(self, number, **kw):
        done = super().correct_split(number, **kw)
        if done.ok and number not in self.lost:
            self.held[number] = [str(w).lstrip("#") for w in kw["depends_on"]]
        return done

    def waits_held(self, number):
        return None if number in self.unread else self.held.get(number, [])


# ── 1. one proposal for both ───────────────────────────────────────────────────────────────────

def test_THE_CONVERSATION_the_twelve_waits_and_the_queue_are_one_proposal_and_one_yes(board):
    said = (f"I will record the waits and queue #301 after #250.\n{_markers(DOZEN)}\n"
            "[[FILA: 301; depois de 250]]")
    module = _Holds(said)

    shown = _say(module, "record these waits, and put #301 right after #250")

    entry = _staged()
    assert entry["kind"] == "together", entry
    assert all(card in shown and waits in shown for card, waits in DOZEN), shown
    assert "right after #250" in shown and "One yes does both" in shown, shown
    assert module.wrote == [] and board == [], "something was written before the yes"

    reply = _say(module, "yes")

    assert [n for _verb, n, _kw in module.wrote] == [c.lstrip("#") for c, _w in DOZEN]
    assert board == [(["301"], "after", "250")]
    assert all(card in reply for card, _w in DOZEN) and "The queue now." in reply, reply
    assert _staged() is None


def test_one_wait_and_the_queue_are_one_proposal_too(board):
    module = _Holds("Both.\n[[ESPERA: 301; 401]]\n[[FILA: 302; primeiro]]")

    shown = _say(module, "do both")
    assert "#401" in shown and "#302" in shown, shown
    _say(module, "yes")

    assert [n for _v, n, _k in module.wrote] == ["301"] and board == [(["302"], "first", "")]


def test_a_start_of_the_agreed_work_never_takes_the_place_of_the_decision(board):
    module = _Holds("Noted, and let us start.\n[[ESPERA: 301; 401]]\n[[FILA]]")

    shown = _say(module, "#301 waits for #401, and let us go on")

    assert _staged()["kind"] == "waits", _staged()
    assert "Not in this proposal: start the agreed work" in shown, shown


def test_when_one_half_cannot_go_the_other_is_proposed_alone_and_the_reason_is_said(board,
                                                                                    monkeypatch):
    monkeypatch.setattr(queueing, "out_of_the_queue", lambda module, numbers, language: (
        [], [(n, f"#{n} is being built") for n in numbers]))
    module = _Holds("Both.\n[[ESPERA: 301; 401]]\n[[FILA: 302; primeiro]]")

    shown = _say(module, "do both")

    assert _staged()["kind"] == "waits" and "#302 is being built" in shown, shown


def test_a_card_the_decision_frees_is_not_said_to_wait(board, monkeypatch):
    """The question is asked as things will be AFTER the yes, which writes the decision first."""
    from beeverforge.product.triage import Ticket

    cards = [Ticket(number="301", title="One", state="open", column="Backlog",
                    body="---\ndepends_on: ['#401']\n---\nx"),
             Ticket(number="401", title="Four", state="open", column="Backlog", body="x")]
    module = _Holds("Both.\n[[ESPERA: 301; nenhum]]\n[[FILA: 301; primeiro]]")
    module._read_board = lambda **_kw: (cards, "")
    module.project = SimpleNamespace(name="books", tracker=SimpleNamespace(repo="acme/books"))

    shown = _say(module, "#301 waits for nothing, and goes first")

    assert "waits in the queue for" not in shown, shown


def test_the_button_of_one_pair_never_approves_another():
    def pair(wait: str, card: str) -> dict:
        return {"kind": "together", "parts": [
            {"kind": "waits", "number": "301", "depends_on": [wait]},
            {"kind": "queue", "named": True, "numbers": [card], "place": "first", "anchor": ""}]}

    tokens = {staging.proposal_token(KEY, pair(w, c)) for w in ("401", "402") for c in ("5", "6")}
    assert len(tokens) == 4


# ── 2. each card by its own outcome ────────────────────────────────────────────────────────────

def test_one_failed_write_and_the_others_written_each_have_their_own_result(board):
    module = _Holds(f"Both.\n{_markers(DOZEN[:3])}\n[[FILA: 301; primeiro]]",
                    refuse={"#302": "#302 is closed"})
    _say(module, "do both")

    reply = _yes(module)

    rows = [(r["act"], r["card"], r["written"]) for r in reply.performed]
    assert rows == [("waits", "#301", True), ("waits", "#303", True), ("waits", "#302", False),
                    ("queue", "#301", True)], rows
    assert "#302 is closed" in reply and {r["by"] for r in reply.performed} == {ADMIN}


def test_a_write_the_card_does_not_hold_is_never_said_to_be_recorded():
    module = _Holds("Ok.\n[[ESPERA: 301; 401]]", lost=["301"])
    _say(module, "#301 waits for #401")

    reply = _yes(module)

    assert isinstance(reply, confirm_module.NotDone), type(reply)
    assert "does not say so" in reply and reply.performed[0]["written"] is False, reply


def test_a_write_that_cannot_be_read_back_is_said_as_that():
    module = _Holds(f"Ok.\n{_markers(DOZEN[:2])}", unread=["302"])
    _say(module, "these waits")

    reply = _yes(module)

    by_card = {r["card"]: r for r in reply.performed}
    assert by_card["#301"]["written"] is True and by_card["#302"]["written"] is False
    assert "could not read" in by_card["#302"]["said"], by_card
    assert "1 of 2" in reply, reply


def test_a_decision_the_card_already_holds_is_unchanged_and_a_retry_writes_it_once():
    class _Again(_Holds):
        def correct_split(self, number, **kw):
            held = self.held.get(number) == [str(w).lstrip("#") for w in kw["depends_on"]]
            if held:
                return WriteResult(ok=True, existed=True, ref=f"#{number}")
            return super().correct_split(number, **kw)

    module = _Again(f"Ok.\n{_markers(DOZEN[:2])}")
    module.held = {"301": ["401"]}
    _say(module, "these waits")

    reply = _yes(module)

    assert [n for _v, n, _k in module.wrote] == ["302"]
    assert {r["card"]: (r["written"], r["unchanged"]) for r in reply.performed} == {
        "#301": (False, True), "#302": (True, False)}


def test_the_real_module_reads_back_what_a_card_waits_for(monkeypatch):
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.product.module import ProductModule

    module = ProductModule.__new__(ProductModule)
    card = parse_ticket_body(id="#301", title="t", body="---\ndepends_on: ['#401']\n---\nx", repo="")
    monkeypatch.setattr(ProductModule, "_tracker", lambda self: SimpleNamespace(
        get_ticket=lambda ref: card))
    assert module.waits_held("301") == ["401"]

    def _fails(ref):
        raise RuntimeError("429")

    monkeypatch.setattr(ProductModule, "_tracker", lambda self: SimpleNamespace(get_ticket=_fails))
    assert module.waits_held("301") is None


# ── 3. "recorded" over nothing ─────────────────────────────────────────────────────────────────

class _Judged(_Holds):
    """A module whose model reads the reply's claim: `verdicts`, one per reading, and what it was
    handed. `replies` are the role's answers, one per asking."""

    def __init__(self, *replies: str, verdicts=()):
        super().__init__(replies[0])
        self.replies, self.verdicts, self.read = list(replies), list(verdicts), []
        self.asked: list[str] = []

    def answer(self, question, *, conversation="", elsewhere="", **_):
        self.asked.append(f"{conversation}\n{elsewhere}")
        return read_answer(self.replies[min(len(self.asked), len(self.replies)) - 1])

    def claims_what_was_not_written(self, reply, *, claim, record):
        self.read.append((reply, claim, record))
        return self.verdicts.pop(0)


def test_a_false_recorded_is_written_again_and_the_act_it_lost_is_proposed():
    module = _Judged("Recorded: #301 waits for #401.",
                     "I will record it.\n[[ESPERA: 301; 401]]", verdicts=["false"])

    shown = _say(module, "#301 waits for #401, I confirm")

    assert _staged()["number"] == "301", shown
    assert "Recorded:" not in shown and len(module.asked) == 2, shown
    assert "[[ESPERA:" in module.asked[1] and "Recorded: #301" in module.asked[1], module.asked[1]


def test_a_reply_that_still_claims_it_stands_with_the_line_that_it_was_not():
    module = _Judged("Recorded: #301 waits for #401.", "It is recorded on #301.",
                     verdicts=["false", "false"])

    shown = _say(module, "#301 waits for #401, I confirm")

    assert _staged() is None and module.wrote == []
    assert "Nothing was recorded with this message" in shown, shown


def test_an_honest_reference_to_an_earlier_write_is_left_alone():
    module = _Judged("The wait of #301 was recorded yesterday at 10:30.", verdicts=["true"])

    shown = _say(module, "did you record it?")

    assert shown == "The wait of #301 was recorded yesterday at 10:30." and len(module.asked) == 1


@pytest.mark.parametrize("verdict", ["neither", ""])
def test_a_claim_nobody_could_judge_is_left_alone_and_logged(verdict, caplog):
    """A wrong correction contradicts the role in front of the person (ADR-0031): in doubt, only
    the log says it."""
    module = _Judged("Recorded.", verdicts=[verdict])

    with caplog.at_level("WARNING"):
        shown = _say(module, "thanks")

    assert shown == "Recorded."
    assert [r for r in caplog.records if "BEEVERFORGE_PRODUCT_FALSE_CLAIM" in r.getMessage()]


def test_a_false_claim_in_front_of_a_proposal_is_not_said_and_the_proposal_is(board):
    module = _Judged("The 12 waits are recorded.\n[[ESPERA: 301; 401]]", verdicts=["false"])

    shown = _say(module, "these waits")

    assert _staged()["number"] == "301" and len(module.asked) == 1, "asked again for a sentence"
    assert "are recorded" not in shown and "Nothing is written yet" in shown, shown


def test_the_judge_is_handed_what_the_platform_did_record(monkeypatch):
    from beeverforge.memory import transcript

    monkeypatch.setattr(transcript, "rows_of", lambda project, thread: [
        _row("2026-03-04T10:30:00+00:00", "#21", "waits", True)])
    module = _Judged("It was recorded.", verdicts=["true"])

    _say(module, "was it?")

    assert "#21" in module.read[0][2] and module.read[0][1], module.read


def test_the_roles_reading_of_a_claim_is_one_word_and_in_doubt_neither():
    from beeverforge.contracts import AgentRunResult
    from beeverforge.product.corpus import Corpus
    from beeverforge.product.role import ProductRole

    prompts = []

    def role(answer: str, ok: bool = True) -> ProductRole:
        class _Harness:
            name = "h"

            def ask(self, *, sandbox, workspace, prompt, phase="ask"):
                prompts.append((phase, prompt))
                return AgentRunResult(ok=ok, summary=answer)

        return ProductRole(_Harness(), corpus=Corpus(requirements=[]))

    def read(answer: str, ok: bool = True) -> str:
        return role(answer, ok).judge_claim(sandbox=None, workspace=None, reply="Recorded: #9.",
                                            claim="Recorded", record="(nothing)")

    assert (read("false"), read("true"), read("It seems so.")) == ("false", "true", "neither")
    # NOBODY READ IT is no verdict of anybody's, and no caller takes it for one
    assert (read("false", ok=False), read("")) == ("", "")
    assert "Recorded: #9." in prompts[0][1] and "(nothing)" in prompts[0][1]


# ── 4. what was written can be asked about later ───────────────────────────────────────────────

def _row(ts: str, card: str, act: str, written: bool, *, said: str = "", by: str = "",
         unchanged: bool = False) -> dict:
    return {"ts": ts, "role": "agent", "extra": {"performed": [
        {"act": act, "card": card, "written": written, "unchanged": unchanged,
         "said": said or f"{card} now waits for #22.", "by": by}]}}


def test_every_card_every_yes_covered_is_in_the_roles_files_whole():
    rows = [_row(f"2026-03-04T10:{n:02d}:00+00:00", f"#{100 + n}", "waits", n != 7,
                 said="#107 is closed" if n == 7 else "", by=ADMIN) for n in range(12)]

    files, gaps = facts.gather("acme", None, read=lambda name: [], written=lambda: rows,
                               speaker=ADMIN)

    text = files["decisions.md"]
    assert all(f"#{100 + n}" in text for n in range(12)), text
    line = next(x for x in text.splitlines() if "#107" in x)
    assert "NOT written" in line and "#107 is closed" in line, line
    line = next(x for x in text.splitlines() if "#105" in x)
    assert "2026-03-04T10:05" in line and "#22" in line and "[you]" in line, line


def test_a_record_of_the_yeses_that_cannot_be_read_is_a_gap_and_never_no_yes():
    def _fails():
        raise RuntimeError("the store did not answer")

    files, gaps = facts.gather("acme", None, read=lambda name: [], written=_fails)

    assert any("what a yes wrote" in g and "not known" in g for g in gaps), gaps
    assert "No yes" not in files["decisions.md"]


def test_the_row_of_a_yes_keeps_who_said_it():
    from beeverforge.memory.transcript import performed_rows

    assert performed_rows([{"act": "waits", "card": "#5", "written": True, "by": ADMIN}])[0][
        "by"] == ADMIN
