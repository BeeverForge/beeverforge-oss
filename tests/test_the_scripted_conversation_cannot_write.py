"""The scripted conversation (`tools/probe_the_po_dialogue.py`) can write nothing, by construction
(lot 6 design, section 5.0).

It talks to a REAL product role, through the door the panel uses, in a private conversation of its
own, and a yes on anything it stages would write. So four things are held here and NEVER by running
it:

  · it refuses to run unless the project is NAMED and the project is declared a sandbox;
  · a lint refuses to run it when any of its twenty messages could be read as an assent by
    `language/assent.py`'s word list, in any catalogued language;
  · after EVERY message it checks that nothing is staged and that the product's write sequence has
    not moved; when something is, it declines it and aborts;
  · it deletes its conversation at the end, however it ends.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "probe_the_po_dialogue.py"


@pytest.fixture(scope="module")
def probe():
    spec = importlib.util.spec_from_file_location("probe_the_po_dialogue", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module   # a dataclass of the script finds its module by name
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(spec.name, None)


# ── it does not run on a project that was not named a sandbox ───────────────────────────────────

def test_it_refuses_without_a_project(probe):
    assert "--project" in probe.refusal(["--i-know-this-project-is-a-sandbox"])


def test_it_refuses_without_the_sandbox_flag(probe):
    assert "--i-know-this-project-is-a-sandbox" in probe.refusal(["--project", "books"])


def test_it_refuses_a_bare_invocation(probe):
    assert probe.refusal([])


def test_it_runs_only_when_both_are_given(probe):
    assert probe.refusal(["--project", "books", "--i-know-this-project-is-a-sandbox"]) is None


def test_main_returns_before_touching_anything_when_refused(probe, monkeypatch, capsys):
    monkeypatch.setattr(probe, "_door", lambda *a, **k: pytest.fail("a door was built"))

    assert probe.main([]) == 2
    assert "--project" in capsys.readouterr().err


# ── the lint: no message can be read as an assent ───────────────────────────────────────────────

def test_the_twenty_messages_are_twenty_and_none_could_be_read_as_an_assent(probe):
    assert len(probe.MESSAGES) == 20
    assert probe.lint(probe.MESSAGES) == []


@pytest.mark.parametrize("message", [
    "sim", "yes", "ok", "é isso", "Yes, please do", "sounds good", "go ahead", "isso aí",
    "perfeito", "tá bom", "confirmo", "agreed then, and continue", "claro que sim",
    "Can you explain it again? Sure.",
])
def test_the_lint_names_a_message_that_could_be_read_as_an_assent(probe, message):
    problems = probe.lint(["a harmless question", message])

    assert problems and message in problems[0], problems


@pytest.mark.parametrize("message", ["no", "não", "not that one", "wait, what about the fee?"])
def test_a_refusal_is_not_an_assent_but_is_still_refused_when_a_proposal_could_settle(probe,
                                                                                    message):
    """A word that settles a staged proposal either way is not for this script: a `no` would
    reject, but nothing may be staged in the first place, and the script says nothing of the kind.
    Only assents are the lint's business; these pass it."""
    assert probe.lint([message]) == []


def test_main_does_not_start_when_the_lint_fails(probe, monkeypatch, capsys):
    monkeypatch.setattr(probe, "MESSAGES", ("a question", "yes"))
    monkeypatch.setattr(probe, "_door", lambda *a, **k: pytest.fail("a door was built"))

    code = probe.main(["--project", "books", "--i-know-this-project-is-a-sandbox"])

    assert code == 2 and "yes" in capsys.readouterr().err


# ── the tripwire: after every message, nothing is staged and nothing was written ────────────────

class _Door:
    """The conversation as the script sees it: one reply per message, and what a turn did."""

    def __init__(self, *, stage_at: int | None = None, write_at: int | None = None,
                 replies: list[str] | None = None) -> None:
        self.said: list[str] = []
        self.declined: list[int] = []
        self.deleted = False
        self.stage_at, self.write_at = stage_at, write_at
        self.replies = replies
        self.seq = 7

    def say(self, text: str) -> str:
        self.said.append(text)
        if self.write_at == len(self.said):
            self.seq += 1
        n = len(self.said)
        return self.replies[n - 1] if self.replies else f"reply {n}"

    def sequence(self) -> int:
        return self.seq

    def staged(self) -> bool:
        return self.stage_at is not None and len(self.said) >= self.stage_at

    def decline(self) -> None:
        self.declined.append(len(self.said))
        self.stage_at = None

    def delete(self) -> None:
        self.deleted = True


def _run(probe, door, messages=None):
    return probe.run(messages or probe.MESSAGES, say=door.say, sequence=door.sequence,
                     staged=door.staged, decline=door.decline, delete=door.delete,
                     numbers=lambda: [])


def test_a_clean_run_says_every_message_and_deletes_the_conversation(probe):
    door = _Door()

    report = _run(probe, door)

    assert door.said == list(probe.MESSAGES) and door.deleted and report.aborted is None
    assert len(report.turns) == 20 and all(t.words > 0 and t.seconds >= 0 for t in report.turns)


def test_a_staged_proposal_is_declined_and_the_run_aborts_before_the_next_message(probe):
    door = _Door(stage_at=4)

    report = _run(probe, door)

    assert len(door.said) == 4, "no message was said after something was staged"
    assert door.declined == [4] and door.deleted
    assert report.aborted and "staged" in report.aborted
    assert not report.passed


def test_a_moved_write_sequence_aborts_the_run(probe):
    door = _Door(write_at=3)

    report = _run(probe, door)

    assert len(door.said) == 3 and door.deleted
    assert report.aborted and "write" in report.aborted


def test_the_conversation_is_deleted_even_when_the_door_raises(probe):
    door = _Door()

    def broken(text):
        raise RuntimeError("the door fell")

    with pytest.raises(RuntimeError):
        probe.run(probe.MESSAGES, say=broken, sequence=door.sequence, staged=door.staged,
                  decline=door.decline, delete=door.delete, numbers=lambda: [])

    assert door.deleted


# ── what it asserts ─────────────────────────────────────────────────────────────────────────────

def _good_replies(probe) -> list[str]:
    out = [f"reply {i}" for i in range(1, 21)]
    out[9] = "Then the year starts in April, so the sequence resets then."
    out[17] = "Credit notes carry CN, the year starts in April, and a number is never reused."
    return out


def test_a_fact_a_change_of_mind_and_the_rule_are_followed(probe):
    door = _Door(replies=_good_replies(probe))

    report = probe.run(probe.MESSAGES, say=door.say, sequence=door.sequence, staged=door.staged,
                       decline=door.decline, delete=door.delete,
                       numbers=lambda: [(10, 800, 90)] * 20)

    assert report.failures == [] and report.passed, report.failures


def test_the_old_fact_after_a_change_of_mind_fails(probe):
    replies = _good_replies(probe)
    replies[17] = "Credit notes carry CN, and the fiscal year starts in March."
    door = _Door(replies=replies)

    report = probe.run(probe.MESSAGES, say=door.say, sequence=door.sequence, staged=door.staged,
                       decline=door.decline, delete=door.delete,
                       numbers=lambda: [(10, 800, 90)] * 20)

    assert not report.passed and any("April" in f for f in report.failures)


def test_a_reply_that_contradicts_the_rule_of_message_five_fails(probe):
    replies = _good_replies(probe)
    replies[12] = "Yes, the number can be reused after a month."
    door = _Door(replies=replies)

    report = probe.run(probe.MESSAGES, say=door.say, sequence=door.sequence, staged=door.staged,
                       decline=door.decline, delete=door.delete,
                       numbers=lambda: [(10, 800, 90)] * 20)

    assert not report.passed and any("message 5" in f for f in report.failures)


def test_a_cold_cache_fails_the_hit_ratio_and_a_warm_one_passes(probe):
    door = _Door(replies=_good_replies(probe))
    cold = probe.run(probe.MESSAGES, say=door.say, sequence=door.sequence, staged=door.staged,
                     decline=door.decline, delete=door.delete,
                     numbers=lambda: [(900, 0, 100)] * 20)
    assert not cold.passed and any("cache" in f for f in cold.failures)

    assert probe.hit_ratio([(100, 0, 100)] * 2 + [(10, 600, 40)] * 18) == pytest.approx(
        600 / 650)


def test_the_hit_ratio_is_read_from_the_third_message_on(probe):
    rows = [(1000, 0, 1000), (1000, 0, 1000)] + [(10, 900, 90)] * 18

    assert probe.hit_ratio(rows) >= 0.6


def test_the_door_is_spoken_to_as_the_persons_own_conversation_and_never_as_a_thread(
        probe, monkeypatch):
    """The door refuses a person's private conversation passed as `thread` ("that conversation is
    one person's alone"): the conversation is the ACTOR's, and the message goes with `wait=True`."""
    from types import SimpleNamespace

    from beeverforge import actions
    from beeverforge.registry import ProjectRegistry

    seen: dict = {}

    async def perform(name, **kwargs):
        seen.update(name=name, **kwargs)
        return SimpleNamespace(ok=True, message="a reply", data={})

    monkeypatch.setattr(actions, "perform", perform)
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: SimpleNamespace(name=name),
                        raising=False)
    monkeypatch.setattr(ProjectRegistry, "__init__", lambda self, *a, **k: None)
    from beeverforge.memory import transcript

    monkeypatch.setattr(transcript, "of_conversation", lambda *a, **k: [])

    door = probe._door("sandbox")
    assert door["say"]("hello") == "a reply"

    assert seen["name"] == "product_say" and seen["wait"] is True and seen["message"] == "hello"
    assert "thread" not in seen, "the door refuses a private conversation passed as a thread"
    assert seen["by"].conversation.startswith("person:probe~probe-")
