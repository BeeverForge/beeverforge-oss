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
