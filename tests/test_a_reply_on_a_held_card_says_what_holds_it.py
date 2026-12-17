"""The Tech Lead's reply to a comment on a card held at a gate says what holds it, who releases it
and with which words, and whether it frees itself (the card of 2026-12-12).

THE CARD. A business person, calling a card stuck, pasted its pull request's description as a
comment on it — a way of asking "why is this stuck?". The Tech Lead replied: "I read your comment on
#15. Its job is stopped and waits on a person: the job reads your comment when it is answered, and
nothing else changed." It named neither what held the card nor what anybody could do, and told a
person who was asked nothing that the job would read them.

`techlead/comments.reply_to` answered every comment on a held card with that one fixed sentence.
It now reads the gate's own reason from the job's state as the engine gives it today — what the job
waits on (`action`), its note, the review's reading — and says, in the comment's language:

- what holds the card, in one sentence from that reason;
- who releases it and how, with the exact words they can say to the Tech Lead;
- whether it frees itself, and when.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state
from beeverforge.techlead import comments

PR = "https://github.com/acme/app/pull/15"
TRUNK = [f"a real run of the trunk pipeline on main publishes image {n} and records its digest"
         for n in range(1, 6)]


def _review(status: str = "unknown") -> dict:
    return {"decision": "approved", "score": 80, "evidence_checked": True,
            "acceptance": [{"criterion": c, "status": status} for c in TRUNK]}


def _merge_gate(*, auto: bool = False, review: dict | None = None) -> dict:
    return {"state": "merging" if auto else "awaiting_your_merge",
            "action": {"kind": "merge_wait", "pr_url": PR, "auto": auto,
                       "note": "waiting for CI / the merge" if auto
                       else "waiting for your review and merge"},
            "review": review if review is not None else _review()}


def _world(gate: dict | None, *, kind: str = card_state.PARKED):
    state = card_state.CardState(ref="15", kind=kind, job_state=(gate or {}).get("state", ""),
                                 waiting_on="a merge", answer_it="merge, adjust or discard")
    return comments.World(state_of=lambda card: state, lifted=lambda *a: False,
                          reply=lambda prompt, can: ("the model", ""),
                          gate_of=lambda card: gate)


def _pending(body: str = "## Summary\n\nPublishes both images from the trunk pipeline.\n\n"
                         "## Why\n\nThe release needs the digests.") -> comments.Pending:
    return comments.Pending(card="15", id="c1", author="ana", body=body,
                            at="2026-12-12T10:00:00Z")


_PROJECT = SimpleNamespace(name="acme", language="en")


# ── the card ────────────────────────────────────────────────────────────────────────────────────

def test_THE_CARD_the_reply_says_what_holds_it_who_releases_it_with_which_words_and_when():
    text, outcome, _left = comments.reply_to(_PROJECT, _world(_merge_gate()), _pending())

    assert outcome == "held", outcome
    assert "the job reads your comment" not in text and "nothing else changed" not in text
    # WHAT HOLDS IT, from the gate's own reason: a merge, and the review's reading
    assert "#15" in text and "merge" in text and PR in text, text
    assert "none of its 5" in text or "5 of its 5" in text, text
    # WHO RELEASES IT, AND THE EXACT WORDS
    assert '"merge #15"' in text and '"discard #15"' in text and '"adjust #15' in text, text
    # WHETHER IT FREES ITSELF
    assert "does not free itself" in text, text


def test_a_merge_the_policy_makes_says_it_frees_itself_when_the_checks_pass():
    text, *_ = comments.reply_to(_PROJECT, _world(_merge_gate(auto=True,
                                                              review=_review("passed"))),
                                   _pending())

    assert "by itself" in text and "checks" in text, text
    assert '"merge #15"' not in text, "a person was asked to do what the factory is doing"


def test_a_job_that_asked_a_question_names_the_question_and_how_to_answer_it():
    gate = {"state": "on_hold", "action": {
        "kind": "decision", "note": "two ways to read the spec",
        "decision": {"question": "Should the digests go to the release notes or a file?",
                     "options": [{"key": "notes", "label": "release notes"},
                                 {"key": "file", "label": "a file"}]}}}

    text, *_ = comments.reply_to(_PROJECT, _world(gate), _pending("why is this stuck?"))

    assert "Should the digests go to the release notes or a file?" in text, text
    assert '"resume #15' in text and "release notes" in text and "a file" in text, text


def test_a_rate_limit_frees_itself_and_says_so():
    gate = {"state": "paused", "action": {"kind": "rate_limit",
                                          "note": "usage limit until 14:00 UTC"}}

    text, *_ = comments.reply_to(_PROJECT, _world(gate), _pending("stuck?"))

    assert "by itself" in text and "usage limit until 14:00 UTC" in text, text
    assert '"resume #15"' in text, text


def test_a_job_stopped_on_an_impediment_says_its_note_and_both_words():
    gate = {"state": "on_hold", "action": {"kind": "impediment",
                                           "note": "a merge conflict on main"}}

    text, *_ = comments.reply_to(_PROJECT, _world(gate), _pending("stuck?"))

    assert "a merge conflict on main" in text and '"resume #15"' in text and \
        '"skip #15"' in text, text


def test_a_gate_that_could_not_be_read_still_says_what_it_waits_on_and_the_words():
    text, *_ = comments.reply_to(_PROJECT, _world(None), _pending("stuck?"))

    assert "a merge" in text and '"merge #15"' in text, text
    assert "could not be read" in text, text
    assert "the job reads your comment" not in text


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_the_reply_is_in_the_comments_language(language):
    from beeverforge.techlead.comments import held_reply

    gates = [_merge_gate(), _merge_gate(auto=True, review=_review("passed")),
             {"state": "paused", "action": {"kind": "rate_limit", "note": "n"}},
             {"state": "on_hold", "action": {"kind": "impediment", "note": "n"}},
             {"state": "awaiting_prod_approval", "action": None}, None]
    for gate in gates:
        said = held_reply("15", gate, waiting_on="a merge", language=language)
        assert "#15" in said and "{" not in said, said
    if language != "en":
        assert held_reply("15", _merge_gate(), waiting_on="", language=language) != \
            held_reply("15", _merge_gate(), waiting_on="", language="en")


def test_the_fixed_sentence_is_gone_from_every_language():
    for words in comments._SAID.values():
        for sentence in words.values():
            text = sentence if isinstance(sentence, str) else " ".join(sentence)
            assert "reads your comment when it is answered" not in text
            assert "lê o seu comentário quando for respondido" not in text
