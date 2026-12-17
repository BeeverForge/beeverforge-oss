"""A yes that restates what was proposed confirms it; a yes that changes it is proposed again once,
saying only what changed (the call of 2026-12-12).

THE CALL. The role proposed "record your decision on the card and ask the Tech Lead to queue it".
The person answered "Yes. Record the following decision on card #11 under my name and ask the Tech
Lead to queue and start #11 only", followed by the decision restated. Nothing was recorded: the
role proposed the same thing again, and a second "Yes, confirm" was needed. The word list reads a
yes only when every word is an assent (`assent.asserts_assent`), and the model judge read the
restatement as a change. Earlier in the same conversation the person had written "here are my
decisions and the next action I authorize", and the role answered with a suggestion of its own.

NOW:
- a message that opens with a yes, names no card the proposal does not, carries the proposal's
  own dictated words when it repeats any, and says nothing that changes it, confirms it — read
  before any judge (`restated.restates`);
- a yes the judge reads as a change is proposed again ONCE, with only what changed;
- the role's act files say a decision with the action the person authorises is THAT act.

It holds with a batch (A) and with the last-asked rule: the yes answers the one proposal last
asked of that person.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.product.role import read_answer
from tests.the_chat_turn import chat_turn

ADMIN, KEY = "UADM", "C1"
DECISION = "Use the March ledger as the source and leave the April file out."
CHANGED = "Use the February ledger as the source and leave the April file out."


class _Module:
    """The product module as the turn sees it; `said` is what the model answers, in order, and the
    judge is a model call that must not be needed for a restatement."""

    def __init__(self, *said: str, judged: str | None = None) -> None:
        self.said, self.judged, self.judge_asked = list(said), judged, 0
        self.wrote: list[tuple] = []

    def context(self):
        return SimpleNamespace(available=True, corpus=SimpleNamespace(by_number=lambda n: None),
                               reason="")

    def answer(self, question, **_):
        return read_answer(self.said.pop(0))

    def confirmed(self, reply, *, proposal):
        self.judge_asked += 1
        if self.judged is None:
            raise AssertionError(f"the judge was asked about a restatement: {reply!r}")
        return self.judged

    def may_send_back(self, number, actor):
        return True

    def correct_split(self, number, **kw):
        from beeverforge.product.authoring import WriteResult

        self.wrote.append(("correct_split", number, kw))
        return WriteResult(ok=True, ref=f"#{number}")

    def settle_acceptance(self, *_a, **_k):
        return None

    def close_decisions_answered(self, **_):
        return 0

    def record_decisions(self, *_a, **_k):
        return None


class _Project:
    name, language = "books", "en"

    def __init__(self) -> None:
        self.product = SimpleNamespace(admins=[ADMIN], agent_name="Nina", docs_repo="a/docs",
                                       channel_id=KEY, enabled=True, docs_branch="main",
                                       accept_on_behalf=False)


@pytest.fixture(autouse=True)
def _clean_stage(monkeypatch):
    from beeverforge.memory import transcript
    from beeverforge.product import shared_files
    from beeverforge.product import staging as _staging

    monkeypatch.setattr(_staging, "_PENDING", {})
    monkeypatch.setattr(_staging, "_EXPIRED_TOMBSTONES", {})
    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    monkeypatch.setattr(transcript, "recent_window",
                        lambda *a, **k: transcript.Window(turns=[]))
    written: list[dict] = []
    monkeypatch.setattr(shared_files, "instruct_card",
                        lambda *a, **k: written.append(k) or shared_files.Written(ok=True))
    monkeypatch.setattr(shared_files, "ask_to_queue",
                        lambda *a, **k: shared_files.Written(ok=True, said="queued"))
    return written


def _say(module: _Module, text: str) -> str:
    return str(chat_turn(_Project(), text=text, user=ADMIN, thread=KEY, channel=KEY,
                         module=module) or "")


def _staged() -> dict | None:
    return pc.find_waiting(KEY, KEY, project=_Project())[1]


# ── the call ────────────────────────────────────────────────────────────────────────────────────

def test_THE_CALL_a_yes_that_restates_the_decision_and_the_action_confirms_it(_clean_stage):
    module = _Module("I will record it as yours and ask the Tech Lead to queue it.\n"
                     f"[[INSTRUIR: #11; {DECISION}]]")
    _say(module, f"Here are my decisions and the next action I authorize: {DECISION} Record it "
                 "on #11 and ask the Tech Lead to queue #11.")
    assert _staged() and _staged()["kind"] == "instruct", _staged()

    done = _say(module, "Yes. Record the following decision on card #11 under my name and ask "
                        f"the Tech Lead to queue and start #11 only:\n{DECISION}")

    assert module.judge_asked == 0, "a restatement was sent to the judge"
    assert len(_clean_stage) == 1 and _staged() is None, (done, _clean_stage)
    assert "Confirm" not in done, "the same thing was proposed again"


@pytest.mark.parametrize("reply", [
    "Yes, but use the February ledger instead.",
    "Yes, but under my name.",
    "Yes. Record it on #12 as well.",
    f"Yes. Record the following decision on card #11:\n{CHANGED}",
])
def test_a_yes_that_changes_something_is_never_read_as_a_restatement(reply):
    from beeverforge.product.restated import restates

    entry = {"kind": "instruct", "number": "11", "instruction": DECISION}

    assert not restates(reply, entry), reply


@pytest.mark.parametrize("reply", [
    "Yes, go ahead with #11.",
    f"yes — {DECISION}",
    "Sim, pode registrar no #11 em meu nome e pedir ao Tech Lead para colocar só o #11 na fila: "
    + DECISION,
])
def test_a_yes_that_restates_in_either_language_is_one(reply):
    from beeverforge.product.restated import restates

    assert restates(reply, {"kind": "instruct", "number": "11", "instruction": DECISION}), reply


def test_a_question_or_no_yes_at_all_is_never_a_restatement():
    from beeverforge.product.restated import restates

    entry = {"kind": "instruct", "number": "11", "instruction": DECISION}
    for reply in (f"{DECISION}", "Yes? Record it on #11?", "Why #11? " + DECISION,
                  "Yes. Should the Tech Lead queue #11 now?"):
        assert not restates(reply, entry), reply


def test_a_yes_that_changes_it_is_proposed_again_once_with_only_what_changed(_clean_stage):
    module = _Module(f"Recording it.\n[[INSTRUIR: #11; {DECISION}]]",
                     f"Understood, the February ledger.\n[[INSTRUIR: #11; {CHANGED}]]",
                     judged="reject")
    _say(module, f"Record on #11: {DECISION}")

    again = _say(module, "Yes, but use the February ledger instead.")

    assert module.judge_asked == 1 and _clean_stage == [], "the change was recorded unread"
    assert "February" in again and "March" in again, again
    assert again.count("April file out") <= 1, "the whole proposal was said over"
    assert again.count("Confirm") == 1, again
    assert _staged()["instruction"] == CHANGED


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_what_changed_is_said_in_the_persons_language(language):
    from beeverforge.product.voice import only_what_changed

    said = only_what_changed([("instruction", "March", "February"), ("reason", "", "audit"),
                              ("for the card", "#11", "")], language=language)

    assert "February" in said and "March" in said and "audit" in said and "#11" in said
    assert "{" not in said and said.count("?") == 1, said
    if language != "en":
        assert said != only_what_changed([("instruction", "March", "February")], language="en")


# ── with a batch, and with the last-asked rule ──────────────────────────────────────────────────

def test_a_yes_that_restates_a_batch_confirms_it():
    pairs = [("#301", "#401"), ("#302", "#402"), ("#303", "#403")]
    marks = "\n".join(f"[[ESPERA: {c}; {w}; reconciliation]]" for c, w in pairs)
    module = _Module("The three waits.\n" + marks)
    _say(module, "record the reconciliation's waits")
    assert _staged()["kind"] == "batch"

    _say(module, "Yes, record the waits of #301, #302 and #303 as listed.")

    assert module.judge_asked == 0 and len(module.wrote) == 3 and _staged() is None


def test_a_restatement_naming_a_card_outside_the_batch_is_not_one():
    from beeverforge.product.restated import restates

    entry = {"kind": "batch", "of": "waits", "items": [
        {"kind": "waits", "number": "301", "depends_on": ["401"], "reason": "r"}]}

    assert restates("Yes, record #301 waiting for #401.", entry)
    assert not restates("Yes, record #301 waiting for #499.", entry)


# ── the prompt ──────────────────────────────────────────────────────────────────────────────────

def test_the_role_is_told_a_decision_with_the_action_it_authorises_is_that_act():
    from beeverforge.product import acts

    grammar = acts.grammar("facts")
    assert "authorise" in grammar.lower() and "suggestion of yours" in grammar.lower(), grammar
