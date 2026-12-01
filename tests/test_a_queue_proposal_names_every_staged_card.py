"""A queue proposal names every card its confirmation queues (#475).

THE EVIDENCE. Asked to queue the first card of a break-down, the product role answered that it
would queue "only card #1", while the proposal it staged held #1, #2 and #3 — and the button
under it would have queued all three. The role's sentence and the staged act came from two
places, and nothing compared them. A person approves what they read; the act that runs is the
staged one (ADR-0029).

So the cards the proposal lists are read from the staged entry's numbers, and a role sentence
that names a different set of cards than the staged one is dropped before posting. A sentence
that names exactly the staged cards, or none at all, still leads the proposal as it did.
"""

from __future__ import annotations

import pytest

from beeverforge.product.queue import Proposed, QueueProposal, Readiness
from beeverforge.product.voice import queue_proposal
from tests.the_chat_turn import chat_turn


class _Product:
    def __init__(self):
        self.admins = ["UADM"]
        self.agent_name, self.docs_repo, self.channel_id = "Nina", "a/docs", "C1"
        self.enabled, self.docs_branch, self.staging_url = True, "main", ""


class _Project:
    name, language = "books", "pt-BR"

    def __init__(self):
        self.product = _Product()


class _Answer:
    def __init__(self, text=""):
        self.ok, self.text, self.gesture = True, text, "queue"
        self.is_request, self.is_defect = False, False
        self.decisions, self.violates, self.draft = [], None, None


class _Module:
    """A board offering `tickets` (#1, #2 and #3 by default), and a role that said `text` about
    it."""

    _board_tickets: list = []

    def __init__(self, text, tickets=("1", "2", "3")):
        self._answer = _Answer(text)
        self._tickets = list(tickets)

    def answer(self, question, **_):
        return self._answer

    def propose_queue(self, **_):
        proposal = QueueProposal(items=[Proposed(ticket=t) for t in self._tickets])
        return Readiness(ready=list(self._tickets)), proposal, None

    def confirmed(self, *_a, **_k):
        return "neither"

    def settle_acceptance(self, _t):
        return None

    def record_decisions(self, *_a, **_k):
        return 0

    def close_decisions_answered(self, **_):
        return 0

    def context(self):
        from types import SimpleNamespace

        class _Corpus:
            requirements: list = []

            def by_number(self, _n):
                return None

            def promises(self):
                return []

        return SimpleNamespace(available=True, corpus=_Corpus(), reason="")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    from beeverforge.product import staging as _staging
    monkeypatch.setattr(_staging, "_PENDING", {})
    monkeypatch.setattr(_staging, "_EXPIRED_TOMBSTONES", {})
    from beeverforge.memory import transcript

    monkeypatch.setattr(transcript, "record", lambda *a, **k: "")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    yield


#: A phrase no pattern matches, so the turn goes through the role's `[[FILA]]` gesture and its
#: sentence travels as the preamble.
_ONLY_THE_MODEL_READS = "queremos que o time arregace as mangas nisso agora"


def _posted(preamble: str, tickets=("1", "2", "3")) -> str:
    from beeverforge.product.intents import match_intent

    matched = match_intent(_ONLY_THE_MODEL_READS)
    assert matched is None or matched[0] != "queue", "the phrase takes the pattern shortcut"
    said = chat_turn(_Project(), text=_ONLY_THE_MODEL_READS, user="UADM", thread="C1",
                     channel="C1", module=_Module(preamble, tickets))
    return getattr(said, "text", None) or str(said)


def _staged() -> list[str]:
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product import staging

    entries = list(staging._PENDING.values())
    assert len(entries) == 1, entries
    return [canonical_ref(n) for n in entries[0]["numbers"]]


# ── 1. the list is read from the staged numbers ───────────────────────────────────────────────

def test_every_staged_number_is_listed_even_one_the_proposal_items_lack():
    text = queue_proposal(Readiness(ready=["1"]),
                          QueueProposal(items=[Proposed(ticket="1"), Proposed(ticket="2")]),
                          numbers=["1", "2", "3"])

    for ref in ("#1", "#2", "#3"):
        assert f"**{ref}**" in text, (ref, text)


def test_the_list_follows_the_staged_order():
    text = queue_proposal(Readiness(ready=["1", "2", "3"]),
                          QueueProposal(items=[Proposed(ticket="1"), Proposed(ticket="2"),
                                               Proposed(ticket="3")]),
                          numbers=["3", "1", "2"])

    assert text.index("**#3**") < text.index("**#1**") < text.index("**#2**"), text


def test_the_posted_proposal_names_every_card_the_board_offers():
    text = _posted("claro")

    for ref in ("#1", "#2", "#3"):
        assert f"**{ref}**" in text, (ref, text)
    assert _staged() == ["1", "2", "3"]


# ── 2. a sentence naming other cards than the staged ones is dropped ─────────────────────────

def test_a_sentence_naming_only_card_1_is_not_posted_beside_three_staged():
    sentence = "Vou colocar na fila só o card #1."

    text = _posted(sentence)

    assert sentence not in text, text
    for ref in ("#1", "#2", "#3"):
        assert f"**{ref}**" in text, (ref, text)
    assert _staged() == ["1", "2", "3"]


def test_a_sentence_naming_a_card_not_staged_is_not_posted():
    sentence = "Vou começar pelo #7."

    text = _posted(sentence)

    assert sentence not in text, text


# ── 3. a sentence naming no card, or exactly the staged ones, still leads ─────────────────────

def test_a_sentence_naming_no_card_still_leads():
    sentence = "claro, vamos lá"

    assert _posted(sentence).startswith(sentence)


def test_a_sentence_counting_cards_without_a_hash_still_leads():
    sentence = "os 3 cards prontos vão para a fila"

    assert _posted(sentence).startswith(sentence)


def test_a_sentence_naming_exactly_the_staged_cards_still_leads():
    sentence = "#3, #1 e #2 vão para a fila"

    assert _posted(sentence).startswith(sentence)


# ── 4. a Jira key is the same card in either case ──────────────────────────────────────────────

def test_a_sentence_naming_the_staged_jira_keys_in_lowercase_still_leads():
    sentence = "dar-1 e dar-2 vão para a fila"

    assert _posted(sentence, tickets=("DAR-1", "DAR-2")).startswith(sentence)


def test_a_sentence_in_capitals_matches_jira_keys_staged_in_lowercase():
    sentence = "DAR-1 e DAR-2 vão para a fila"

    assert _posted(sentence, tickets=("dar-1", "dar-2")).startswith(sentence)
