"""A pass that ends unfinished is read in time linear in its stream, and its question is its own (#871).

WHAT WAS WRONG: a pass that stopped at its turn cap handed its whole stream to `parse_decision`,
which looked for a bare object with a greedy run on each side of `"options"`, so the search ran to
the end of the text from every `{`: 0.09 s for 50 KB, 1.3 s for 200 KB, 5.4 s for 400 KB, minutes for
the 3 MB a long pass leaves. `re` holds the interpreter for the whole search, so every job beside it
on the worker missed its heartbeat and was ended. The advice, the hand-off and the missing-material
block were looked for the same way, the last one right after the decision, on the same stream.

WHAT IS HELD: each of the four grows linearly over the shapes a stream takes, up to 3 MB, and still
finds the block that is there. The growth is a ratio, never seconds (`tests/linear_growth.py`). And a
stopped builder's question is read from its final message first, as its missing-material block is:
in a stream of events the block is escaped inside its event, where no reader finds it.
"""

from __future__ import annotations

import json

import pytest

from beeverforge.adapters.agent.claude_code import _parse_stream
from beeverforge.contracts import (
    JobState,
    parse_advice,
    parse_decision,
    parse_handoff,
    parse_missing_material,
)
from beeverforge.contracts.handover import parse_proven_by, without_proven_by
from beeverforge.contracts.review_threads import _claims
from beeverforge.contracts.run import AgentRunResult
from beeverforge.runtime.temporal.activities import _parse_verdict
from beeverforge.techlead.loop import _last_json
from tests import linear_growth, the_git_bed
from tests.a_product_with_its_context import a_card, a_code_repository, a_runner
from tests.linear_growth import linear

git_bed = the_git_bed.git_bed

READERS = [parse_decision, parse_advice, parse_handoff, parse_missing_material]
THREE_MB = 3_000_000

QUESTION = {"question": "Which rounding does the total use?",
            "options": [{"key": "A", "label": "half up"}, {"key": "B", "label": "half even"}]}
ASKED = "I cannot choose this alone.\n\n```json\n" + json.dumps(QUESTION, indent=1) + "\n```"

#: One read of a file by a tool, as the harness prints it: braces, and no block of the builder's.
_EVENT = json.dumps({"type": "user", "message": {"content": [
    {"type": "tool_result", "content": "RULES = {'a': {'b': 1}}\n" * 4}]}}) + "\n"


def _events(size: int) -> str:
    return (_EVENT * (size // len(_EVENT) + 1))[:size]


def _repeated(piece: str):
    return lambda size: piece * (size // len(piece))


SHAPES = {
    "a stream of events, no fence": _events,
    "fences that never close": _repeated("```json\n{ \n"),
    "braces that never close": _repeated('{"a": '),
}


# ── in time linear in the size ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("read", READERS, ids=lambda f: f.__name__)
def test_a_stream_of_three_megabytes_is_read_linearly(read, shape):
    """The small step fails a quadratic reader in a second or two; 3 MB is reached only past it."""
    make = SHAPES[shape]
    linear(read, make, 5_000)
    linear(read, make, THREE_MB // 4)
    assert read(make(THREE_MB)) is None


@pytest.mark.parametrize("cost, refused", [
    (lambda n: n * (1 if n <= 1_000 else 2.3), False),
    (lambda n: n * n, True),
    (lambda n: n + n * n / 2_000, True),
], ids=["a cache's step", "quadratic", "quadratic past a size"])
def test_a_step_met_once_is_linear_and_quadratic_work_is_not(monkeypatch, cost, refused):
    """A runner's cache made a linear scan 8.9 times slower for 4 times the text."""
    monkeypatch.setattr(linear_growth, "_seconds", lambda read, text, reps: reps * cost(len(text)))
    if refused:
        with pytest.raises(AssertionError, match="one size up"):
            linear(len, _repeated("x"), 1_000)
    else:
        assert linear_growth.growth(len, _repeated("x"), 1_000) > linear_growth.LINEAR_AT_MOST
        linear(len, _repeated("x"), 1_000)


@pytest.mark.parametrize("asked", [ASKED, "So: " + json.dumps(QUESTION)], ids=["fenced", "bare"])
def test_a_question_at_the_end_of_three_megabytes_is_found(asked):
    said = "I read the module and ran its tests. " * (THREE_MB // 37)
    found = parse_decision(said + asked + "\nI stop here.")
    assert found is not None and found.question == QUESTION["question"]
    assert [o.key for o in found.options] == ["A", "B"]


def test_a_text_nested_past_what_json_reads_is_no_block():
    deep = '{"options": ' * 200_000 + "1" + "}" * 200_000
    assert [read(deep) for read in READERS] == [None] * 4


# ── whose question it is ─────────────────────────────────────────────────────────────────────────

class _Stops:
    """A builder whose pass ends unfinished, with the stream it left read by the harness's own
    parser; a recovery pass after it finishes the work."""

    def __init__(self, ended: dict) -> None:
        self.stream = _events(400_000).rsplit("\n", 1)[0] + "\n" + json.dumps(ended)
        self.recovered = False

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        stopped = _parse_stream(1, self.stream)
        assert not stopped.ok and stopped.pause_reason is None, stopped.summary
        return stopped

    def recover(self, *, sandbox, workspace, context, **_more) -> AgentRunResult:
        self.recovered = True
        (workspace.path / "mapping.py").write_text("RULES = {}\n")
        return AgentRunResult(ok=True, summary="finished the mapping", cost_usd=0.01)


def _run(git_bed, tmp_path, builder):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    return a_runner(repo, a_card(), builder, tmp_path).run("#21")


def _result(**over) -> dict:
    return {"type": "result", "subtype": "error_during_execution", "is_error": True, **over}


def test_a_stopped_pass_that_asks_in_its_final_message_waits_for_the_answer(git_bed, tmp_path):
    """In the stream the block is escaped inside its event, so reading the stream never found it and
    a recovery pass was spent on a question."""
    builder = _Stops(_result(result=ASKED))
    result = _run(git_bed, tmp_path, builder)

    assert result.state is JobState.BLOCKED, (result.state, result.note)
    assert result.decision.question == QUESTION["question"]
    assert [o.key for o in result.decision.options] == ["A", "B"]
    assert not builder.recovered


def test_a_pass_at_its_turn_cap_with_no_final_message_goes_on_to_recovery(git_bed, tmp_path):
    """The case that stalled the worker: no message to read apart, so the stream itself is read."""
    builder = _Stops(_result(subtype="error_max_turns"))
    result = _run(git_bed, tmp_path, builder)

    assert builder.recovered, (result.state, result.note)
    assert result.state is JobState.PR_OPEN, (result.state, result.note)


@pytest.mark.parametrize("options", [3, True, None, "A or B", {"A": "x"}])
def test_options_that_are_not_a_list_are_no_question_and_raise_nothing(options):
    """`parse_decision` never raises (#1336): the block before it is still the one read."""
    bad = "\n```json\n" + json.dumps({"question": "q", "options": options}) + "\n```"
    assert parse_decision(bad) is None
    assert parse_decision(ASKED + bad).question == QUESTION["question"]


# ── a hand-over, a thread's answer, a diagnosis and a sizer's verdict are fenced blocks too ───────────────────────

def _claimed(text: str) -> dict:
    return _claims([text])


FENCED_READERS = [parse_proven_by, without_proven_by, _parse_verdict, _last_json, _claimed]


@pytest.mark.parametrize("piece", ["```{", "```json\n{ \n", "```{} ", '{"verdict" '],
                         ids=["openers", "fences that never close", "closers with no fence",
                              "a bare object that never closes"])
@pytest.mark.parametrize("read", FENCED_READERS, ids=lambda f: f.__name__)
def test_the_fenced_blocks_of_a_hand_over_and_of_a_verdict_are_read_linearly(read, piece):
    linear(read, _repeated(piece), 4_000)


def _block(**said) -> str:
    return "```json\n" + json.dumps(said) + "\n```"


def test_the_last_hand_over_block_is_read_and_only_the_platforms_blocks_are_taken_out():
    first, last = _block(proven_by={"1": "a.py"}), _block(proven_by={"2": ["b.py::t"]})
    other, threads = _block(a={"b": 1}), _block(review_threads={})
    text = f"Done.\n  {first}  \n{other}\nThen {last}\n{threads}\nEnd. ```{{ never closed"

    assert parse_proven_by(text) == {2: ["b.py::t"]}
    assert without_proven_by(text) == f"Done.\n{other}\nThenEnd. ```{{ never closed"
    assert parse_proven_by("```{" + '"proven_by": {"1": "c.py"}}```') == {1: ["c.py"]}
    assert parse_proven_by("no block") is None and without_proven_by("no block ") == "no block"


def test_a_thread_answer_and_a_diagnosis_are_the_last_block_that_reads():
    threads, other = _block(review_threads={"T1": "fixed"}), _block(a={"b": 1})

    assert _claimed(f"{_block(review_threads={})}{threads}\n{other} ```{{ open") == {"T1": "fixed"}
    assert _claimed("no block") == {} and _claimed("") == {}
    assert _last_json(f"{threads} {other} ```{{not json}}```") == {"a": {"b": 1}}
    assert _last_json('so: {"a": {"b": 2}} it is') == {"a": {"b": 2}}
    assert _last_json("} none {") is None and _last_json("") is None


def test_the_sizers_verdict_is_the_last_fenced_block_or_else_the_bare_object():
    fit, split = _block(verdict="fit"), _block(verdict="split")

    assert _parse_verdict(f"{fit} {split}\nprose").verdict == "split"
    assert _parse_verdict('so: {"verdict": "unclear"} it is').verdict == "unclear"
