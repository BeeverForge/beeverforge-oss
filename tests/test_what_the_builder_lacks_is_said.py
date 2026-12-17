"""What the builder lacks is said, and becomes the card's refinement finding.

WHAT HAPPENED. A run that changed nothing ended with one generic sentence — "the agent finished its
pass and changed nothing … name the file or behaviour that should change" — whether the material
the builder needed was missing, the card was already true or it could not be done. The builder had
no way to say WHAT it lacked: its one structured way out was a choice between options.

What is pinned:

  1. the builder's role gives it a second way out, a missing-material block (what it needed, where
     it looked, what would unblock it), beside the decision block;
  2. the block is read from the final message into a `RefinementFinding` — the builder's words,
     word for word and bounded — and nothing else is taken for one;
  3. a finished pass that gives the block and changes nothing ends NEEDS_REFINEMENT with the
     finding on `RunResult.refinement_finding`, in the hold's note and on the card, the generic
     sentence gone and the cause declared — before the gates and their repair passes run;
  4. a stopped pass that gives the block is not "recovered": same end, no recovery pass;
  5. a pass that changed nothing and gave no block says the builder gave no reason, quotes its
     last words as that, and offers no generic remedy;
  6. a credential in the builder's words never reaches the card.

Where the finding goes from there — the card's record, the product owner's question, and the park
of a run that was not lent the product's documents — is held by
`test_an_end_without_delivery_is_routed_by_its_cause.py` and, on the real workflow,
`test_the_finding_reaches_the_product_owner_from_the_workflow.py`, which starts its own engine.
"""

from __future__ import annotations

import json

import pytest

from beeverforge.adapters.agent.roles import role_prompt
from beeverforge.contracts import JobState, RefinementFinding, parse_missing_material
from beeverforge.contracts.refinement import NEEDED_MAX, UNBLOCKS_MAX
from beeverforge.contracts.run import AgentRunResult
from tests import the_git_bed
from tests.a_product_with_its_context import a_card, a_code_repository, a_runner

git_bed = the_git_bed.git_bed

NEEDED = "the input each rule reads, which the decision package does not list for rule R3"
LOOKED = ["documents/decision-package.md (table B8)", "documents/rule-catalogue.md"]
UNBLOCKS = "the pricing team names the input rule R3 reads, or the card drops R3"


def _block(**over) -> str:
    body = {"needed": NEEDED, "looked": LOOKED, "unblocks": UNBLOCKS, **over}
    return ("I read the requirement and the documents it cites.\n\n```json\n"
            + json.dumps({"missing_material": body}, indent=1) + "\n```")


# ── 1. the role ──────────────────────────────────────────────────────────────────────────────────

def test_the_builders_role_has_the_missing_material_way_out():
    role = role_prompt("executor")
    section = role[role.index("## When the material the card needs is missing"):]
    section = section[:section.index("\n## ", 3)]
    shown = section[section.index("```json") + len("```json"):section.rindex("```")]
    shape = json.loads(shown)
    assert set(shape["missing_material"]) == {"needed", "looked", "unblocks"}
    assert "last such block" in section and "as you wrote them" in " ".join(section.split())
    assert role.index("## When the material the card needs is missing") < role.index(
        "## When the ticket forces a choice you cannot make"), "the decision block stays beside it"


# ── 2. the block, read ───────────────────────────────────────────────────────────────────────────

def test_the_block_is_read_word_for_word():
    found = parse_missing_material(_block())
    assert isinstance(found, RefinementFinding)
    assert (found.needed, found.looked, found.unblocks) == (NEEDED, LOOKED, UNBLOCKS)
    assert found.by == "builder"
    for words in (NEEDED, UNBLOCKS, *LOOKED):
        assert words in found.text


@pytest.mark.parametrize("text", [
    "",
    "I changed nothing.",
    '```json\n{"missing_material": {"needed": ""}}\n```',
    '```json\n{"missing_material": "a string"}\n```',
    '```json\n{"missing_material": {"needed": "x"\n```',
    '```json\n{"question": "a or b?", "options": [{"key": "a"}, {"key": "b"}]}\n```',
])
def test_nothing_else_is_taken_for_a_block(text):
    assert parse_missing_material(text) is None


def test_the_last_block_wins_and_each_part_is_bounded():
    from beeverforge.contracts import refinement

    text = _block(needed="first") + "\n\nthen\n\n" + _block(needed="x" * 5000,
                                                              looked=[f"p{i}" for i in range(20)])
    found = parse_missing_material(text)
    assert found.needed.startswith("x") and len(found.needed) == refinement.NEEDED_MAX
    assert found.needed.endswith("…") and len(found.looked) == refinement.LOOKED_MAX


# ── 3 to 6. on a real run ────────────────────────────────────────────────────────────────────────

def _stream(final: str, *, read: str = "") -> str:
    """A harness's output as it really arrives: one JSON event a line, what a tool `read`, then the
    final message."""
    return "\n".join(json.dumps(event) for event in (
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": read}]}},
        {"type": "result", "result": final}))


class _Lacks:
    """A builder that reads, writes nothing, and says what it lacked — finished or stopped."""

    def __init__(self, *, ok: bool = True, words: str = "") -> None:
        self.ok = ok
        self.words = words or _block()

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        return AgentRunResult(ok=self.ok, summary="material is missing", cost_usd=0.01,
                              raw_output=_stream(self.words))

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        raise AssertionError("a repair or recovery pass ran on a card whose material is missing")

    recover = repair


class _ChangesNothing(_Lacks):
    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        return AgentRunResult(ok=True, summary="The mapping already holds; nothing to do.",
                              cost_usd=0.01)


@pytest.mark.parametrize("ok", [True, False], ids=["finished", "stopped"])
def test_a_builder_that_says_what_it_lacks_ends_needing_refinement_with_its_finding(
        git_bed, tmp_path, ok):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    # a gate that would FAIL on the untouched tree: had it run, the repair pass would have too
    runner = a_runner(repo, a_card(), _Lacks(ok=ok), tmp_path, validate={"test": "false"})

    result = runner.run("#21")

    assert result.state is JobState.NEEDS_REFINEMENT, result.note
    found = result.refinement_finding
    assert found is not None, "the finding did not reach the result"
    assert (found.needed, found.looked, found.unblocks) == (NEEDED, LOOKED, UNBLOCKS)
    assert NEEDED in result.note and UNBLOCKS in result.note
    assert "name the file or behaviour that should change" not in result.note
    assert result.hold_cause == "requirement", "the builder's words would be read as prose"
    assert result.refinement_cause == "card-content", "the card's own content, declared"
    assert result.validations == [], "the gates ran on a tree the builder left as it found it"
    told = "\n".join(runner.tracker.comments)
    assert NEEDED in told, "the card was not told what the builder lacked"
    assert runner.forge.opened is None


def test_without_a_block_the_end_says_the_builder_gave_no_reason(git_bed, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    runner = a_runner(repo, a_card(), _ChangesNothing(), tmp_path)

    result = runner.run("#21")

    assert result.state is JobState.NEEDS_REFINEMENT
    assert result.refinement_finding is None
    assert result.hold_cause == "requirement", "the agent's last words would be read as prose"
    assert result.refinement_cause == "no-reason", "no block is the case of no reason given"
    assert "the builder gave no reason" in result.note
    assert "Its last words: “The mapping already holds; nothing to do.”" in result.note
    assert "name the file or behaviour that should change" not in result.note, (
        "the generic remedy tells the person nothing the run learned")


def test_a_block_a_tool_printed_is_not_the_builders(git_bed, tmp_path):
    """The builder read a file that shows the block — its own role, for one — and found nothing to do."""
    class _ReadTheBlock(_Lacks):
        def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
            return AgentRunResult(ok=True, summary="nothing to do", cost_usd=0.01,
                                  raw_output=_stream("The mapping already holds.", read=_block()))

    repo = a_code_repository(git_bed, tmp_path / "repo")
    result = a_runner(repo, a_card(), _ReadTheBlock(), tmp_path).run("#21")

    assert result.refinement_finding is None, result.note
    assert "Its last words: “The mapping already holds.”" in result.note


def test_after_a_recovery_pass_the_last_words_are_the_recoverys(git_bed, tmp_path):
    class _StopsThenFinishes(_Lacks):
        def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
            return AgentRunResult(ok=False, summary="stopped", cost_usd=0.01,
                                  raw_output=_stream("I ran out of turns while reading."))

        def recover(self, *, sandbox, workspace, context, brief, instruction="") -> AgentRunResult:
            return AgentRunResult(ok=True, summary="done", cost_usd=0.01,
                                  raw_output=_stream("The mapping already holds; nothing to do."))

    repo = a_code_repository(git_bed, tmp_path / "repo")
    result = a_runner(repo, a_card(), _StopsThenFinishes(), tmp_path).run("#21")

    assert "Its last words: “The mapping already holds; nothing to do.”" in result.note, result.note
    assert "ran out of turns" not in result.note


def test_a_credential_the_length_bound_would_cut_in_two_is_withheld_whole():
    """The bound cuts what the withholding left, never the other way round."""
    from beeverforge.orchestrator.machine import _finding_of

    secret = "ghp_" + "A1b2C3d4E5f6G7h8I9j0" * 2
    for part, limit in (("needed", NEEDED_MAX), ("unblocks", UNBLOCKS_MAX)):
        words = "x" * (limit - 12) + " " + secret + " tail"
        found = _finding_of(AgentRunResult(ok=True, summary="", raw_output=_stream(
            _block(**{part: words}))))
        assert "ghp_" not in found.text and "ghp_" not in getattr(found, part), getattr(found, part)


@pytest.mark.parametrize("ok", [True, False], ids=["finished", "stopped"])
def test_a_block_beside_a_change_is_judged_by_the_change(git_bed, tmp_path, ok):
    """A pass that wrote its deliverable is a delivery, whatever block its message ends with, and
    finished or stopped alike: a stopped pass that wrote half a document and said what it lacked
    is recovered, never sent to the product owner as 'material missing' with its work discarded."""

    class _WritesAndLacks(_Lacks):
        def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
            (workspace.path / "mapping.py").write_text("RULES = {}\n")
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

        def recover(self, *, sandbox, workspace, context, **_more) -> AgentRunResult:
            return AgentRunResult(ok=True, summary="finished the mapping", cost_usd=0.01)

    repo = a_code_repository(git_bed, tmp_path / "repo")
    result = a_runner(repo, a_card(), _WritesAndLacks(ok=ok), tmp_path).run("#21")
    assert result.refinement_finding is None, result.note
    assert result.state is JobState.PR_OPEN, (result.state, result.note)


def test_a_stopped_pass_that_committed_what_it_wrote_is_judged_by_its_change(git_bed, tmp_path):
    """The working tree is clean because the builder committed: the branch is not the base."""
    import subprocess

    class _CommitsAndLacks(_Lacks):
        def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
            (workspace.path / "mapping.py").write_text("RULES = {}\n")
            for args in (["add", "-A"], ["-c", "user.name=b", "-c", "user.email=b@example.com",
                                          "commit", "-qm", "half of it"]):
                subprocess.run(["git", *args], cwd=workspace.path, check=True)
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

        def recover(self, *, sandbox, workspace, context, **_more) -> AgentRunResult:
            return AgentRunResult(ok=True, summary="finished the mapping", cost_usd=0.01)

    repo = a_code_repository(git_bed, tmp_path / "repo")
    result = a_runner(repo, a_card(), _CommitsAndLacks(ok=False), tmp_path).run("#21")

    assert result.refinement_finding is None, result.note
    assert result.state is JobState.PR_OPEN, (result.state, result.note)


def test_a_credential_in_the_builders_words_never_reaches_the_card(git_bed, tmp_path):
    secret = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _Lacks(words=_block(needed=f"the token {secret} to read the shared drive"))
    runner = a_runner(repo, a_card(), agent, tmp_path)

    result = runner.run("#21")

    assert result.refinement_finding is not None
    assert secret not in result.refinement_finding.needed
    assert secret not in result.note and secret not in "\n".join(runner.tracker.comments)
