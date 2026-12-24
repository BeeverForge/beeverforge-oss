"""The PO answers fast: a prompt byte-stable above the conversation, the rulebook as an identity
plus acts at hand, and no model call a turn does not need (lot 6, slice 2).

MEASURED ON A LARGE PRODUCT (`tests/the_po_turn_bed.py`), not on the golden fixture: the real
turns on a real product sent 120 to 190 KB of prompt across 2 or 3 model calls and wrote 50 to 90 thousand
tokens of NEW cache every turn. Four causes, one test each:

  1. the facts pack's folder had a random name per pass, and the answer's instruction (above the
     conversation) said where the pack was, so no two turns shared a prefix;
  2. the whole prompt reached the model as ONE block with nothing stable before it;
  3. the requirements index, the glossary and the capabilities, tens of KB of tables, were pasted;
  4. the 16 KB rulebook of acts was paid on every turn, though most turns are a question.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests import the_po_turn_bed as bed


class _Harness:
    name = "recorded"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def ask(self, *, sandbox, workspace, prompt: str, phase: str):
        self.prompts.append(prompt)
        return SimpleNamespace(ok=False, raw_output="", summary="", harness="recorded",
                               pause_reason=None, structured=None, input_tokens=0,
                               output_tokens=0, cost_usd=0.0)


# ── 1. the pack is where it was ─────────────────────────────────────────────────────────────────

def test_the_facts_pack_has_one_name_whatever_the_pass(tmp_path):
    from beeverforge.product import facts

    names = set()
    for n in range(3):
        root = tmp_path / f"view-{n}"
        root.mkdir()
        into = facts.write_facts(root, files={"loops.md": "- nothing is waiting on a person"},
                                 gaps=[])
        names.add(into.name)
    again = facts.write_facts(root, files={"loops.md": "- nothing is waiting on a person"},
                              gaps=[])
    names.add(again.name)

    assert names == {facts.FACTS_DIR}, "the pack's folder changes per pass, so the path in the prompt does"
    assert [p.name for p in root.glob(".beeverforge-facts-*")] == [facts.FACTS_DIR]


# ── 3. the rulebook is an identity plus acts at hand ───────────────────────────────────────────


def test_the_role_hands_the_pack_every_lookup_file_it_names(tmp_path):
    from beeverforge.product import acts

    files = bed.role(tmp_path).lookup_files()

    assert "| REQ-0001 |" in files["index.md"] and "REQ-0160" in files["index.md"]
    assert "term 7" in files["glossary.md"]
    assert "capability 3:" in files["capabilities.md"]
    assert {f"acts/{name}.md" for name in acts.NAMES} <= set(files)
    assert files == bed.role(tmp_path).lookup_files(), "the lookup files are not deterministic"


def test_an_act_file_keeps_the_rule_the_paragraph_had():
    from beeverforge.product import acts
    from beeverforge.product.role import STAGED_AFTER_YOUR_REPLY

    assert "NOT for a question about it" in acts.procedure("agree")
    assert "never a paraphrase" in acts.procedure("record")
    assert "SPENDS MONEY" in acts.procedure("queue")
    assert STAGED_AFTER_YOUR_REPLY in acts.procedure("ticket")
    assert "NEEDS NO WRITTEN REQUIREMENT" in acts.procedure("defect")


# ── 4. no model call a turn does not need ──────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "How many requirements are still proposed for the consolidation, and which ones wait on whom?",
    "What did we decide about the allocation key last month? " * 3,
    "Can you tell me which cards are in Review?",
    "we met on Monday with finance and went through every cost centre and the key for the group "
    "consolidation and the close calendar and the ledger migration and the open items and they "
    "asked for the report to carry the allocation per entity and the comparison with last year "
    "and the footnotes for each adjustment and who signs it off and when it goes to the board",
])
def test_a_question_is_never_judged_as_an_answer(text):
    from beeverforge.product.followup import reads_as_a_reply

    assert not reads_as_a_reply(text)


@pytest.mark.parametrize("text", ["ok", "beleza", "conferi, tudo certo", "sim, mas muda o titulo",
                                  "works?", "não é isso"])
def test_a_short_reply_is_still_judged(text):
    from beeverforge.product.followup import reads_as_a_reply

    assert reads_as_a_reply(text)


def test_a_delivery_open_costs_no_judge_for_a_question(monkeypatch):
    """The acceptance judge ran on every message of a conversation while a delivery was open."""
    from beeverforge.product.followup import reads_as_a_reply

    assert not reads_as_a_reply("Which of the requirements are blocked by the ledger migration?")
    assert reads_as_a_reply("ok, entendi")


def test_the_judge_is_not_asked_for_a_message_that_cannot_answer(tmp_path, monkeypatch):
    from beeverforge.product.module import ProductModule

    module = ProductModule.__new__(ProductModule)
    module.project = SimpleNamespace(name="tar")
    called: list = []
    monkeypatch.setattr(ProductModule, "_role", lambda self: called.append("role"))
    monkeypatch.setattr("beeverforge.memory.store.read", lambda name: called.append("ledger") or [])

    assert module._judge_acceptance("Which requirements still wait for the product admin to agree?"
                                    ) == ""
    assert called == [], "a question read the ledger or built a role to be judged"


# ── 5. the stable part is a system prompt, the only place a prefix cache can keep it ────────────


def test_the_claude_code_command_appends_the_system_prompt_and_moves_the_cwd_out_of_it():
    from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter

    agent = ClaudeCodeAdapter.__new__(ClaudeCodeAdapter)
    agent.max_turns = 5
    whole = agent._cli("hi", harness="/bin/claude", tools=["Read"], model=None,
                       prompt_path="/box/p.txt", system_path="/box/s.txt", system="x")
    plain = agent._cli("hi", harness="/bin/claude", tools=["Read"], model=None,
                       prompt_path="/box/p.txt")
    inline = agent._cli("hi", harness="/bin/claude", tools=["Read"], model=None,
                        prompt_path="/box/p.txt", system="the stable part")

    assert "--append-system-prompt-file /box/s.txt" in whole
    assert "--exclude-dynamic-system-prompt-sections" in whole
    assert "--append-system-prompt 'the stable part'" in inline
    assert "system-prompt" not in plain
