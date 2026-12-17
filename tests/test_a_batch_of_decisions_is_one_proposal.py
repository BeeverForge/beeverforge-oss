"""Several decisions of one kind are ONE proposal, confirmed by ONE yes, each written through its
own card's door (the call of 2026-12-12).

THE CALL. A business person had a consolidated list of dependency corrections across about a dozen
cards: "authorise all dependency corrections already validated in the consolidated reconciliation;
record the dependencies using actual card identifiers". The role answered that each wait was a
separate decision on its own card, that it could put only one forward per reply and had no way to
record several at once — then staged one card ("shall I record on #159 that it waits for #166 …?
Confirm?"), got "yes", wrote it, and needed "next" for each of the others.

THREE THINGS MADE IT ONE AT A TIME, and each is pinned here:

- the fixed prompt said "ONE ACT PER REPLY: when they ask for two, end with the first";
- the reply's reader staged the first marker and dropped every other (`role.read_answer`);
- a conversation holds one staged entry per person (`staging.remember`), so a second marker could
  only displace the first.

Now every marker of one kind in a reply is one proposal (`role.BATCHED_ACTS`, at most
`role.BATCH_LIMIT`), staged as one entry of kind `batch`, shown with every card and its decision
before the one question; the one yes runs each decision through its own executor — the card's own
door, with its own note — and the reply says what was written card by card, what failed and why,
and what to do about it. A failure on one card never loses the others.

THE NAMES ARE NEUTRAL: the cards are #301 … #312, the reason is "consolidated reconciliation".
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.product.authoring import WriteResult
from beeverforge.product.role import read_answer
from tests.the_chat_turn import chat_turn

ADMIN, KEY = "UADM", "C1"
REASON = "consolidated reconciliation"
#: The most decisions one proposal carries (`role.BATCH_LIMIT`), as the call's brief sets it.
BATCH_LIMIT = 20

#: The dozen corrections of the call: each card and the card it waits for.
DOZEN = [(f"#{301 + n}", f"#{401 + n}") for n in range(12)]


def _markers(pairs, reason: str = REASON) -> str:
    return "\n".join(f"[[ESPERA: {card}; {waits}; {reason}]]" for card, waits in pairs)


class _Module:
    """The product module as the turn sees it: the model's text read by the role's own parser, and
    every write recorded — none may run before the yes. `refuse` names the cards whose door says
    no, with the door's sentence."""

    def __init__(self, said: str, *, refuse: dict[str, str] | None = None,
                 carries: dict[str, str] | None = None) -> None:
        self.said, self.refuse, self.carries = said, dict(refuse or {}), dict(carries or {})
        self.wrote: list[tuple[str, str, dict]] = []

    def context(self):
        return SimpleNamespace(available=True, corpus=SimpleNamespace(by_number=lambda n: None),
                               reason="")

    def answer(self, question, **_):
        return read_answer(self.said)

    def correct_split(self, number, **kw):
        self.wrote.append(("correct_split", number, kw))
        if f"#{number}" in self.refuse:
            return WriteResult(ok=False, ref=f"#{number}", refusal="not_waiting",
                               detail=self.refuse[f"#{number}"])
        return WriteResult(ok=True, ref=f"#{number}")

    def close_card(self, number, **kw):
        self.wrote.append(("close_card", number, kw))
        return SimpleNamespace(ok=True, detail="", existed=False, ref=f"#{number}")

    def what_only_it_carries(self, number, other):
        from beeverforge.product.module import Carried

        said = self.carries.get(f"#{str(number).lstrip('#')}")
        return Carried(criteria=(said,)) if said else Carried()

    def settle_acceptance(self, *_a, **_k):
        return None

    def confirmed(self, *_a, **_k):
        return "neither"

    def close_decisions_answered(self, **_):
        return 0

    def record_decisions(self, *_a, **_k):
        return None


class _Project:
    name, language = "books", "en"

    def __init__(self, language: str = "en") -> None:
        self.language = language
        self.product = SimpleNamespace(admins=[ADMIN], agent_name="Nina", docs_repo="a/docs",
                                       channel_id=KEY, enabled=True, docs_branch="main",
                                       accept_on_behalf=False)


@pytest.fixture(autouse=True)
def _clean_stage(monkeypatch):
    from beeverforge.memory import transcript
    from beeverforge.product import staging as _staging

    monkeypatch.setattr(_staging, "_PENDING", {})
    monkeypatch.setattr(_staging, "_EXPIRED_TOMBSTONES", {})
    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    monkeypatch.setattr(transcript, "recent_window",
                        lambda *a, **k: transcript.Window(turns=[]))
    yield


def _say(module: _Module, text: str, *, project: _Project | None = None) -> str:
    return str(chat_turn(project or _Project(), text=text, user=ADMIN, thread=KEY, channel=KEY,
                         module=module) or "")


def _staged(project: _Project | None = None) -> dict | None:
    return pc.find_waiting(KEY, KEY, project=project or _Project())[1]


# ── the call ────────────────────────────────────────────────────────────────────────────────────

def test_THE_CALL_a_dozen_dependency_corrections_are_one_proposal_one_yes_and_all_written():
    module = _Module("These are the twelve corrections of the reconciliation, as one decision.\n"
                     + _markers(DOZEN))

    asked = _say(module, "authorise all dependency corrections already validated in the "
                         "consolidated reconciliation; record the dependencies using actual "
                         "card identifiers")

    staged = _staged()
    assert staged and staged["kind"] == "batch" and staged["of"] == "waits", staged
    assert [i["number"] for i in staged["items"]] == [c.lstrip("#") for c, _ in DOZEN]
    assert [i["depends_on"] for i in staged["items"]] == [[w.lstrip("#")] for _, w in DOZEN]
    assert module.wrote == [], "a card was written before anybody said yes"
    # EVERY CARD AND ITS DECISION BEFORE THE ONE QUESTION
    question = asked.rindex("?")
    for card, waits in DOZEN:
        assert card in asked[:question] and waits in asked[:question], (card, asked)
    assert asked.count("Confirm") == 1, asked
    assert "one at a time" not in asked.lower() and "[[" not in asked, asked

    done = _say(module, "yes")

    assert [(verb, number) for verb, number, _ in module.wrote] == [
        ("correct_split", c.lstrip("#")) for c, _ in DOZEN]
    for (_verb, _number, kw), (_card, waits) in zip(module.wrote, DOZEN, strict=True):
        assert kw == {"actor": ADMIN, "depends_on": [waits.lstrip("#")], "because": REASON}, kw
    # WHAT WAS WRITTEN, CARD BY CARD
    for card, waits in DOZEN:
        assert card in done and waits in done, (card, done)
    assert "12 of 12" in done, done
    assert _staged() is None, "the batch is still waiting after its yes"


def test_each_decision_is_written_through_its_own_cards_door_with_its_own_note():
    """The single act's sentence, said of every card: the note that the decision was theirs is
    left on each card by its own write (`correct_split`), never once for the lot."""
    from beeverforge.product.voice import waits_recorded

    pairs = DOZEN[:3]
    module = _Module("Three corrections.\n" + _markers(pairs))
    _say(module, "record these three waits")

    done = _say(module, "yes")

    assert len(module.wrote) == 3
    for card, waits in pairs:
        assert waits_recorded(number=card, waits=[waits], language="en") in done, done


# ── a failure on one card never loses the others ───────────────────────────────────────────────

def test_a_card_its_door_refuses_is_said_with_why_and_what_to_do_and_the_others_are_written():
    refused = "#305 has already started, so what it waits for can no longer change."
    module = _Module("All twelve.\n" + _markers(DOZEN), refuse={"#305": refused})
    _say(module, "record all the waits")

    done = _say(module, "yes")

    assert len(module.wrote) == 12, "a refusal stopped the cards after it"
    assert "11 of 12" in done, done
    assert refused in done, done
    # WHAT TO DO ABOUT IT is said, naming the card: the rest is written, and that card is the
    # person's to decide again
    from beeverforge.product.voice import batch_written

    told = batch_written("waits", written=[("#301", "w")], failed=[("#305", refused)],
                         language="en")
    assert told in done or told.split("\n")[-1] in done, (told, done)
    assert "#305" in told.split("\n")[-1], told


def test_a_card_whose_write_broke_does_not_lose_the_others():
    class _Breaks(_Module):
        def correct_split(self, number, **kw):
            if number == "302":
                self.wrote.append(("correct_split", number, kw))
                raise RuntimeError("the tracker hung up")
            return super().correct_split(number, **kw)

    module = _Breaks("Three.\n" + _markers(DOZEN[:3]))
    _say(module, "record them")

    done = _say(module, "yes")

    assert [n for _v, n, _k in module.wrote] == ["301", "302", "303"], "the card after it was lost"
    assert "2 of 3" in done and "#302" in done, done
    assert "the tracker hung up" not in done, "a traceback reached the person"


def test_a_card_the_product_was_too_busy_to_write_waits_for_the_next_yes_alone():
    """The product's semaphore refusing one write is no decision about that card: it is staged
    again, alone, and the person's next yes writes it — the written ones are never written twice."""

    class _Busy(_Module):
        def correct_split(self, number, **kw):
            if number == "302" and not getattr(self, "_once", False):
                self._once = True
                self.wrote.append(("correct_split", number, kw))
                self.__dict__.setdefault("_write_outcomes", []).append("refused")
                return WriteResult(ok=False, ref="#302", detail="busy")
            return super().correct_split(number, **kw)

    module = _Busy("Three.\n" + _markers(DOZEN[:3]))
    _say(module, "record them")

    done = _say(module, "yes")

    assert "2 of 3" in done and "#302" in done and "yes" in done.split("\n")[-1], done
    again = _staged()
    assert again and again["kind"] == "batch" and [i["number"] for i in again["items"]] == ["302"]

    _say(module, "yes")

    assert [n for _v, n, _k in module.wrote] == ["301", "302", "303", "302"], module.wrote
    assert _staged() is None


def test_when_every_card_is_refused_the_answer_is_a_refusal_naming_each():
    module = _Module("Two.\n" + _markers(DOZEN[:2]),
                     refuse={"#301": "no such card #301.", "#302": "no such card #302."})
    _say(module, "record both")

    done = _say(module, "yes")

    assert "no such card #301." in done and "no such card #302." in done, done
    assert "0 of 2" in done, done


def test_the_executor_says_a_refusal_when_nothing_was_written_so_a_click_is_told_refused():
    """`answer_staged` names the outcome from what the executor returns: a batch that wrote nothing
    is `refused` (its one refusal word when every card shared it), never `done`."""
    from beeverforge.product.confirm import _EXECUTORS, Refused

    items = [{"kind": "waits", "number": n, "depends_on": ["#401"], "reason": ""}
             for n in ("301", "302")]
    module = _Module("", refuse={"#301": "started.", "#302": "started."})

    said = _EXECUTORS["batch"](_Project(), {"kind": "batch", "of": "waits", "items": items},
                               module=module, user=ADMIN, lang="en")

    assert isinstance(said, Refused) and said.refusal == "not_waiting", repr(said)
    partly = _EXECUTORS["batch"](_Project(), {"kind": "batch", "of": "waits", "items": [
        {**items[0], "number": "303"}, items[1]]}, module=module, user=ADMIN, lang="en")
    assert not isinstance(partly, Refused), "a batch that wrote a card was said as refused"


# ── the bound ───────────────────────────────────────────────────────────────────────────────────

def test_a_batch_over_the_bound_stages_twenty_and_says_the_rest_come_after():
    many = [(f"#{501 + n}", f"#{601 + n}") for n in range(BATCH_LIMIT + 3)]
    module = _Module("All of them.\n" + _markers(many))

    asked = _say(module, "record all of these")

    staged = _staged()
    from beeverforge.product import role

    assert len(staged["items"]) == BATCH_LIMIT == role.BATCH_LIMIT, staged
    left = [c for c, _ in many[BATCH_LIMIT:]]
    assert staged["more"] == left, staged
    assert str(BATCH_LIMIT) in asked, asked
    for card in left:
        assert card in asked, (card, asked)

    _say(module, "yes")

    assert len(module.wrote) == BATCH_LIMIT
    assert {n for _v, n, _k in module.wrote}.isdisjoint({c.lstrip("#") for c in left})


# ── the reply's reader ──────────────────────────────────────────────────────────────────────────

def test_every_marker_of_one_kind_is_read_as_one_batch_and_another_kind_still_waits():
    answer = read_answer("ok\n" + _markers(DOZEN[:3]) + "\n[[INSTRUIR: #900; run the tests]]")

    assert answer.gesture == "waits"
    assert [b["number"] for b in answer.gesture_batch] == ["#301", "#302", "#303"]
    assert [b["waits"] for b in answer.gesture_batch] == ["#401", "#402", "#403"]
    assert answer.acts_not_staged == 1, "the other kind was counted as staged"
    assert "[[" not in answer.text


def test_one_marker_is_one_act_as_it_always_was():
    answer = read_answer("ok\n[[ESPERA: #301; #401; why]]")

    assert answer.gesture == "waits" and answer.gesture_batch == []
    assert answer.gesture_args == {"number": "#301", "waits": "#401", "reason": "why"}


def test_the_same_card_twice_is_staged_once_and_said():
    module = _Module("Two.\n[[ESPERA: #301; #401; a]]\n[[ESPERA: #301; #402; b]]\n"
                     "[[ESPERA: #302; #402; c]]")

    asked = _say(module, "record them")

    staged = _staged()
    assert [i["number"] for i in staged["items"]] == ["301", "302"], staged
    assert "#301" in asked and "#402" in asked


# ── a batch of closes is the same mechanism ────────────────────────────────────────────────────

def test_several_closes_are_one_proposal_and_one_yes_closes_each_card():
    module = _Module("Duplicates.\n[[FECHAR: #701; em favor de #801; the same request]]\n"
                     "[[FECHAR: #702; em favor de #802; the same request]]\n"
                     "[[FECHAR: #703]]")

    asked = _say(module, "close the three duplicates")

    staged = _staged()
    assert staged["kind"] == "batch" and staged["of"] == "close", staged
    for card in ("#701", "#702", "#703", "#801", "#802"):
        assert card in asked, (card, asked)

    _say(module, "yes")

    assert [(v, n) for v, n, _k in module.wrote] == [
        ("close_card", "701"), ("close_card", "702"), ("close_card", "703")]
    assert module.wrote[0][2]["in_favour_of"] == "801"


def test_a_close_of_a_card_that_carries_what_its_survivor_does_not_is_left_out_and_said():
    """#567 holds inside a batch: a person never closes, in a list, the one card that carries a
    criterion its survivor does not — that card is asked on its own."""
    module = _Module("Duplicates.\n[[FECHAR: #701; em favor de #801]]\n"
                     "[[FECHAR: #702; em favor de #802]]\n[[FECHAR: #703; em favor de #803]]",
                     carries={"#702": "exports the ledger as CSV"})

    asked = _say(module, "close the duplicates")

    staged = _staged()
    assert [i["number"] for i in staged["items"]] == ["701", "703"], staged
    assert "#702" in asked and "exports the ledger as CSV" in asked, asked


# ── the token, the languages, the page ─────────────────────────────────────────────────────────

def test_two_batches_that_differ_in_one_decision_never_share_a_button():
    from beeverforge.product.staging import proposal_token

    one = {"kind": "batch", "of": "waits", "items": [
        {"kind": "waits", "number": "301", "depends_on": ["#401"], "reason": "r"},
        {"kind": "waits", "number": "302", "depends_on": ["#402"], "reason": "r"}]}
    other = {**one, "items": [one["items"][0],
                              {"kind": "waits", "number": "302", "depends_on": ["#499"],
                               "reason": "r"}]}

    assert proposal_token("k", one) != proposal_token("k", other)


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_the_proposal_and_what_it_wrote_are_said_in_the_persons_language(language):
    from beeverforge.product.voice import batch_confirmation, batch_written

    items = [{"kind": "waits", "number": "301", "depends_on": ["#401"], "reason": "r"},
             {"kind": "waits", "number": "302", "depends_on": [], "reason": ""}]
    asked = batch_confirmation("waits", items, more=["#350"], language=language)
    done = batch_written("waits", written=[("#301", "ok")], failed=[("#302", "refused.")],
                         busy=["#303"], language=language)

    for said in (asked, done):
        assert "{" not in said and "#301" in said and "#302" in said, said
    assert "#350" in asked and "#303" in done
    if language != "en":
        assert asked != batch_confirmation("waits", items, more=["#350"], language="en")


def test_the_reply_carries_the_batch_whole_for_a_page():
    from beeverforge.api.events import ReplyData
    from beeverforge.product.engine import Reply

    module = _Module("Three.\n" + _markers(DOZEN[:3]))
    project = _Project()
    from beeverforge.product.engine import Message, turn

    replies = turn(project, Message(project="books", conversation=KEY, room=KEY, speaker=ADMIN,
                                    text="record the three", via="slack"), module=module)
    offered = next(r for r in replies if isinstance(r, Reply) and r.options is not None)

    assert offered.batch is not None and offered.batch.kind == "waits"
    assert [i.card for i in offered.batch.items] == ["#301", "#302", "#303"]
    assert offered.batch.items[0].waits == ["#401"] and offered.batch.limit == BATCH_LIMIT
    assert offered.batch.items[0].decision, offered.batch
    frame = {"seq": 1, "id": "1.0", "text": offered.text, "type": "answer", "in_reply_to": "",
             "options": offered.options.model_dump(), "proposal": None, "final": True,
             "took_s": None, "filed": [], "batch": offered.batch.model_dump(mode="json"),
             "performed": []}
    ReplyData.model_validate(frame)


# ── the prompt says it ─────────────────────────────────────────────────────────────────────────

def test_the_prompt_no_longer_says_one_act_per_reply_without_the_batch():
    from beeverforge.product import acts

    grammar = acts.grammar("facts")
    assert "ONE ACT PER REPLY: when they ask for two" not in grammar, grammar
    waits = acts.procedure("waits")
    assert "SEVERAL CARDS" in waits and str(BATCH_LIMIT) in waits, waits
    assert "one yes" in waits.lower(), waits
    assert "SEVERAL CARDS" in acts.procedure("close")
