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

import re
from types import SimpleNamespace

import pytest

from tests import the_po_turn_bed as bed

CONVERSATION = bed.conversation(6)
LONGER = CONVERSATION + "\n[2026-12-09 11:02] person:U1: and the one before it?"


class _Harness:
    name = "recorded"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def ask(self, *, sandbox, workspace, prompt: str, phase: str):
        self.prompts.append(prompt)
        return SimpleNamespace(ok=False, raw_output="", summary="", harness="recorded",
                               pause_reason=None, structured=None, input_tokens=0,
                               output_tokens=0, cost_usd=0.0)


def _prompt(tmp_path, *, conversation=CONVERSATION, question="What holds today?", **more) -> str:
    harness = _Harness()
    role_over = {k: more.pop(k) for k in ("pending_proposal", "search") if k in more}
    role = bed.role(tmp_path, harness=harness, **role_over)
    role.answer(sandbox=None, workspace=None, question=question, conversation=conversation,
                **more)
    return harness.prompts[-1]


def _before_the_volatile_part(prompt: str, conversation: str) -> str:
    """Everything up to and including the conversation block: the cache's prefix."""
    end = prompt.index(conversation) + len(conversation)
    return prompt[:end]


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


# ── 2. the prefix is byte-stable ────────────────────────────────────────────────────────────────

def _search(queries, round_):
    return "found"


def test_two_turns_of_one_conversation_share_every_byte_up_to_the_end_of_the_conversation(tmp_path):
    """The owner's "like ChatGPT": turn k+1 starts with turn k's bytes through the conversation, so
    a prefix cache serves them. Everything that moves between turns sits after it."""
    one = _prompt(tmp_path / "a", conversation=CONVERSATION, search=_search,
                  question="What holds today?", now="## When\nTuesday 9 December, 10:00")
    two = _prompt(tmp_path / "b", conversation=LONGER, search=_search,
                  question="and the one before it?", now="## When\nTuesday 9 December, 11:02",
                  asked="## Possibly asked before\n- REQ-0004")

    stable = _before_the_volatile_part(one, CONVERSATION)
    assert two.startswith(stable), "a byte above the conversation changed between two turns"
    assert len(stable) > 5_000


def test_two_conversations_of_one_product_share_everything_above_their_conversations(tmp_path):
    one = _prompt(tmp_path / "a", conversation=CONVERSATION, search=_search)
    two = _prompt(tmp_path / "b", conversation="[2026-12-08 09:00] person:U7: hello again",
                  search=_search, pending_proposal="record REQ-0200: allocation by headcount")

    head = lambda p, c: p[:p.index(c)]   # noqa: E731
    assert head(one, CONVERSATION) == head(two, "[2026-12-08 09:00] person:U7: hello again")


def test_the_prefix_names_no_random_path_and_no_clock(tmp_path):
    prompt = _prompt(tmp_path, search=_search)
    prefix = prompt[:prompt.index(CONVERSATION)]

    assert not re.search(r"\.beeverforge-facts-[0-9a-f]{8}", prefix)
    assert not re.search(r"turn-[0-9a-f]{16}|\.docs-[0-9a-f]{8}", prefix)
    assert not re.search(r"\b20\d\d-\d\d-\d\d\b", prefix), "a date above the conversation"


def test_what_changes_between_turns_is_all_below_the_conversation(tmp_path):
    """The index, the board, the glossary and the briefing change under a conversation; none of
    them is above it."""
    prompt = _prompt(tmp_path, search=_search)
    prefix = prompt[:prompt.index(CONVERSATION)]

    for volatile in ("# What THIS reply can and cannot do", "# The situation now",
                     "# What is holding work now",
                     "# Requirements index", "## Question", "# What we have been told"):
        assert volatile not in prefix, volatile


# ── 3. the rulebook is an identity plus acts at hand ───────────────────────────────────────────

def test_the_fixed_answer_prompt_is_about_ten_kilobytes():
    from tests.the_product_role_as_recorded import AS_RECORDED

    fixed = (AS_RECORDED / "prompts" / "answer.txt").read_text(encoding="utf-8")
    question = fixed.index("## Question")

    # 14,100: the record of every card (`record.md`) and the refused act (`acts/refused.md`) are
    # one pointer each — what they say is in their files, which the role opens when it needs them.
    # THE BOUND WAS FULL BEFORE THEM, AND IT DOES NOT GROW EACH TIME AN ITEM LANDS: the next
    # addition takes its room from an act file (`acts.py::_FILES`), as these two did
    # 14,200 since 2026-12-13, for two lines a person's conversation showed missing: the act that
    # queues a NAMED card, and that a bare yes answers what was asked LAST
    assert question < 14_200, f"the fixed answer prompt is {question} characters (was 36,395)"


def test_a_tar_sized_turn_is_under_forty_kilobytes(tmp_path, capsys):
    """The benchmark: the prompt's characters per block, before (the old prompt, behind its
    switch) and after, for the same large product."""
    before = bed.blocks(tmp_path / "old", lean=False)
    after = bed.blocks(tmp_path / "new", lean=True)
    rows = sorted(set(before) | set(after), key=lambda k: -before.get(k, 0))
    with capsys.disabled():
        print("\n\nlarge answer prompt, characters per block")
        print(f"  {'block':<18}{'before':>9}{'after':>9}")
        for name in rows:
            print(f"  {name:<18}{before.get(name, 0):>9}{after.get(name, 0):>9}")

    assert before["prompt"] > 80_000, "the bed no longer stands for a large product"
    assert after["prompt"] < 30_000, f"{after['prompt']} characters"
    assert after["identity+task"] + after["where_things_are"] + after["map"] < 18_000
    assert after["prompt"] < before["prompt"] / 3
    # what was tens of KB of tables is a line each
    for name in ("requirements", "board", "glossary", "capabilities"):
        assert after.get(name, 0) < 800, name


def test_the_lean_prompt_still_names_the_flows_the_chain_and_what_was_found(tmp_path):
    prompt = _prompt(tmp_path)

    for named in ("docs/.okf/flows/index.md", "chain.md", "found/before-the-turn.md",
                  "docs/.okf/system/index.md", "Never name a person from outside this conversation",
                  "NEVER SAY SOMETHING HAPPENED", "the requirement wins"):
        assert named in prompt or named.lower() in prompt.lower(), named


def test_the_big_knowledge_is_files_and_not_pasted(tmp_path):
    prompt = _prompt(tmp_path)

    assert "| REQ-0001 |" not in prompt, "the requirements index is pasted"
    assert "term 7" not in prompt, "the glossary is pasted"
    assert "capability 3:" not in prompt, "the capabilities are pasted"
    for opened in ("acts/", "index.md", "glossary.md"):
        assert opened in prompt, f"the prompt does not say where {opened} is"


def _looked_up(prompt: str) -> str:
    """The map's line that names the lookup files."""
    return next(line for line in prompt.splitlines() if "looked up, not pasted" in line)


def test_the_prompt_names_only_the_lookup_files_that_were_written(tmp_path):
    """A product with no glossary and no capabilities: `lookup_files` writes neither file, so the
    map must not send the model to open them - a path it names is a path that is there."""
    harness = _Harness()
    role = bed.role(tmp_path, harness=harness)
    role.domain = None
    role.sight = SimpleNamespace(blind=[], left_out=0, capabilities=[])
    written = role.lookup_files()
    assert "glossary.md" not in written and "capabilities.md" not in written

    role.answer(sandbox=None, workspace=None, question="What holds today?",
                conversation=CONVERSATION)
    line = _looked_up(harness.prompts[-1])

    assert "`index.md`" in line and "`acts/<act>.md`" in line
    assert "glossary.md" not in line and "capabilities.md" not in line, line
    full = _looked_up(_prompt(tmp_path / "full"))
    assert "`glossary.md`" in full and "`capabilities.md`" in full, full


def test_the_role_hands_the_pack_every_lookup_file_it_names(tmp_path):
    from beeverforge.product import acts

    files = bed.role(tmp_path).lookup_files()

    assert "| REQ-0001 |" in files["index.md"] and "REQ-0160" in files["index.md"]
    assert "term 7" in files["glossary.md"]
    assert "capability 3:" in files["capabilities.md"]
    assert {f"acts/{name}.md" for name in acts.NAMES} <= set(files)
    assert files == bed.role(tmp_path).lookup_files(), "the lookup files are not deterministic"


def test_every_act_has_a_file_and_the_grammar_names_every_marker():
    from beeverforge.product import acts
    from beeverforge.product.role import ACTS, STAGING_MARKERS

    assert len(acts.NAMES) == len(set(acts.NAMES)) >= 20
    for name in acts.NAMES:
        assert len(acts.procedure(name)) > 200, name
    grammar = acts.grammar("facts") + acts.always("facts")
    for marker in (*STAGING_MARKERS, "[[PLANO", "[[USO", "[[EVIDENCIA", "[[DECISAO",
                   *(m for m, *_ in ACTS)):
        assert marker.split(":")[0] in grammar, f"the grammar does not name {marker}"
    assert len(grammar) < 4_500, len(grammar)


def test_an_act_file_keeps_the_rule_the_paragraph_had():
    from beeverforge.product import acts
    from beeverforge.product.role import STAGED_AFTER_YOUR_REPLY

    assert "NOT for a question about it" in acts.procedure("agree")
    assert "never a paraphrase" in acts.procedure("record")
    assert "SPENDS MONEY" in acts.procedure("queue")
    assert STAGED_AFTER_YOUR_REPLY in acts.procedure("ticket")
    assert "NEEDS NO WRITTEN REQUIREMENT" in acts.procedure("defect")


def test_the_prompt_tells_the_role_to_open_the_act_before_it_writes_the_marker(tmp_path):
    prompt = _prompt(tmp_path)

    assert ".beeverforge-facts-product/acts/<act>.md" in prompt
    assert "EVERY ACT THEY ASKED FOR" in prompt
    assert "[[ACORDO: REQ-NNNN]]" in prompt


def test_without_a_pack_the_prompt_is_the_whole_rulebook_inline(tmp_path):
    """A pack that could not be written leaves the role nothing to open: the old prompt, whole."""
    harness = _Harness()
    role = bed.role(tmp_path, harness=harness, facts=False)
    role.answer(sandbox=None, workspace=None, question="q", conversation=CONVERSATION)
    prompt = harness.prompts[-1]

    assert "IF THEY SAY A REQUIREMENT IS AGREED" in prompt
    assert "| REQ-0001 |" in prompt


def test_the_switch_brings_the_old_prompt_back(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_LEAN", "off")
    prompt = _prompt(tmp_path)

    assert "IF THEY SAY A REQUIREMENT IS AGREED" in prompt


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


def test_a_question_beside_a_staged_proposal_is_answered_without_the_judge(monkeypatch):
    """The confirmation judge ran on EVERY message while something was staged, a question included;
    it fails only in the cheap direction (the proposal stays pending), so it is spared the ones
    that cannot be a yes."""
    from beeverforge.product import engine

    asked: list[str] = []
    module = SimpleNamespace(confirmed=lambda text, proposal: asked.append(text) or "neither",
                             settle_acceptance=lambda text, **k: None)
    project = SimpleNamespace(name="tar", language="en", product=SimpleNamespace(
        admins=[], agent_name="Nina"))
    entry = {"kind": "request", "answer": SimpleNamespace(draft=SimpleNamespace(title="t"))}
    monkeypatch.setattr(engine, "find_waiting", lambda *a, **k: ("k", entry))
    monkeypatch.setattr(engine, "_proposal_summary", lambda e: "a proposal")
    monkeypatch.setattr(engine, "proposal_of", lambda e, p: None)

    for text, judged in (("What does REQ-0012 say about the consolidation of the group accounts?",
                          False), ("pode ser, ok", True)):
        asked.clear()
        engine.settle(project, text=text, user="U1", thread="t", module=module)
        assert bool(asked) is judged, text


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


def test_a_plain_question_is_one_model_call(tmp_path):
    """The answer is the turn: no draft, no judge, no search unless the role asks for one."""
    from beeverforge.product import turn_log

    harness = _Harness()
    count, token = turn_log.begin()
    try:
        bed.role(tmp_path, harness=harness).answer(sandbox=None, workspace=None, question="q",
                                                   conversation=CONVERSATION)
    finally:
        turn_log.finish(count, token, project="tar")
    assert len(harness.prompts) == 1


# ── 5. the stable part is a system prompt, the only place a prefix cache can keep it ────────────

class _SystemHarness(_Harness):
    """A harness that takes the stable part as a system prompt, as the Claude Code adapter does."""

    def __init__(self, refuse: bool = False) -> None:
        super().__init__()
        self.systems: list[str] = []
        self.refuse = refuse

    def ask(self, *, sandbox, workspace, prompt: str, phase: str, system: str = ""):
        self.systems.append(system)
        if self.refuse and system:
            self.prompts.append(prompt)
            return SimpleNamespace(ok=False, raw_output="error: unknown option "
                                   "'--exclude-dynamic-system-prompt-sections'", summary="")
        return super().ask(sandbox=sandbox, workspace=workspace, prompt=prompt, phase=phase)


def _turn(tmp_path, harness, *, conversation, question="What holds today?"):
    bed.role(tmp_path, harness=harness).answer(sandbox=None, workspace=None, question=question,
                                               conversation=conversation)


def test_the_stable_part_travels_as_a_system_prompt_and_is_the_same_every_turn(tmp_path):
    one, two = _SystemHarness(), _SystemHarness()
    _turn(tmp_path / "a", one, conversation=CONVERSATION)
    _turn(tmp_path / "b", two, conversation=LONGER, question="and the one before it?")

    assert one.systems[-1] and one.systems[-1] == two.systems[-1]
    assert CONVERSATION not in one.systems[-1] and "## Question" not in one.systems[-1]
    assert CONVERSATION in one.prompts[-1] and one.prompts[-1].startswith("\n")
    whole = one.systems[-1] + "\n" + one.prompts[-1]
    assert whole == _prompt(tmp_path / "c", conversation=CONVERSATION), "the split lost a byte"


def test_a_harness_without_the_keyword_gets_the_whole_prompt(tmp_path):
    plain = _Harness()
    _turn(tmp_path, plain, conversation=CONVERSATION)

    assert plain.prompts[-1].startswith("You are the product owner") and CONVERSATION in plain.prompts[-1]


def test_the_switch_keeps_the_prompt_whole(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_SYSTEM_PREFIX", "off")
    harness = _SystemHarness()
    _turn(tmp_path, harness, conversation=CONVERSATION)

    assert harness.systems == [""] and harness.prompts[-1].startswith("You are the product owner")


def test_a_cli_that_does_not_know_the_flags_is_asked_again_with_the_prompt_whole(tmp_path):
    harness = _SystemHarness(refuse=True)
    _turn(tmp_path, harness, conversation=CONVERSATION)

    assert harness.systems[0] and harness.systems[1] == ""
    assert harness.prompts[-1].startswith("You are the product owner")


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


# ── a late word after a proposal lapsed ────────────────────────────────────────────────────────

@pytest.mark.parametrize("word", ["sim", "não"])
def test_a_late_yes_or_no_after_the_proposal_lapsed_hears_so(monkeypatch, word):
    """The row of the conversation's mutation plan that cut the `no` half survived since before
    this lot: nothing held that a late no is told the proposal expired, as a late yes is."""
    from beeverforge.product import engine

    project = SimpleNamespace(name="tar", language="pt-BR", product=SimpleNamespace(
        admins=[], agent_name="Nina"))
    module = SimpleNamespace(settle_acceptance=lambda text, **k: None,
                             confirmed=lambda text, proposal: "neither")
    monkeypatch.setattr(engine, "find_waiting", lambda *a, **k: (None, None))
    monkeypatch.setattr(engine, "peek_lapsed", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_expired_recently", lambda *a, **k: True)

    settled = engine.settle(project, text=word, user="U1", thread="t", module=module)

    assert settled.reply, f"a late {word!r} was answered with nothing"


# ── 5. the lean decision is one, and it is made on what was written ────────────────────────────

def test_a_role_with_a_pack_that_never_had_its_lookup_files_written_stays_inline(tmp_path):
    """`lookup_written` is the module's to say, after `add_lookup`: a role that has a facts mount
    and was never told the files exist must not send the model to `acts/` and `index.md`."""
    harness = _Harness()
    role = bed.role(tmp_path, harness=harness, lookup_written=None)
    role.answer(sandbox=None, workspace=None, question="q", conversation=CONVERSATION)
    prompt = harness.prompts[-1]

    assert "IF THEY SAY A REQUIREMENT IS AGREED" in prompt, "the whole rulebook, as it was"
    assert ".beeverforge-facts-product/acts/<act>.md" not in prompt
    assert role.lookup_written is False


def test_a_role_whose_lookup_files_were_written_is_lean(tmp_path):
    prompt = _prompt(tmp_path)
    assert "IF THEY SAY A REQUIREMENT IS AGREED" not in prompt
    assert ".beeverforge-facts-product/acts/<act>.md" in prompt


def test_the_rulebook_and_the_prompt_are_lean_or_inline_together(tmp_path, monkeypatch):
    """`answer()` chose the task text and `_prompt` chose the rest on two different conditions:
    without the dialogue's identity file the task said "open acts/<act>.md" over a prompt that was
    not lean. One decision, so the two agree."""
    from beeverforge.product import role as role_mod

    real = role_mod.role_prompt
    monkeypatch.setattr(role_mod, "role_prompt",
                        lambda name: None if name == "product_dialogue" else real(name))
    prompt = _prompt(tmp_path)

    assert "acts/<act>.md" not in prompt, "the task sent the model to files the prompt did not ship"
    assert "IF THEY SAY A REQUIREMENT IS AGREED" in prompt


def test_the_prompt_lists_only_the_lookup_files_that_were_written(tmp_path, monkeypatch):
    from beeverforge.product import role as role_mod

    monkeypatch.setattr(role_mod, "_how_tos", lambda: {})
    prompt = _prompt(tmp_path)

    looked_up = next(line for line in prompt.splitlines() if "looked up, not pasted" in line)
    assert "how-to/" not in looked_up
    assert "`acts/<act>.md`" in looked_up and "`index.md`" in looked_up


def test_the_prompt_lists_the_how_tos_when_there_are_some(tmp_path):
    looked_up = next(line for line in _prompt(tmp_path).splitlines()
                     if "looked up, not pasted" in line)
    assert "how-to/" in looked_up


def test_every_act_reaches_the_model_by_one_of_two_routes(tmp_path):
    """The lean prompt keeps the grammar and `always` and leaves each act in its file; the inline
    one carries every paragraph. A paragraph that is in neither is a rule the role never reads."""
    from beeverforge.product import acts

    files, inline = acts.files(), acts.inline()
    for name in acts.NAMES:
        body = acts.procedure(name).split("\n\n", 1)[1]
        assert f"acts/{name}.md" in files and body.split("\n\n")[0] in inline, name


def test_the_lean_prompt_still_carries_the_briefing_and_the_capabilities_it_points_at(tmp_path):
    """The briefing and capabilities guards run the pasted arm (`LEAN=off`); here is the lean one:
    the situation of the moment and what the platform can do are in the default prompt too."""
    prompt = _prompt(tmp_path)

    assert "# The situation now (the briefing" in prompt
    assert "# The product's capabilities" in prompt
    assert "`capabilities.md`" in prompt


def test_a_yes_with_a_question_after_it_is_not_judged_and_nothing_is_recorded(monkeypatch):
    """"Yes, you can record it. Just one doubt: does that apply to the branches too?" (said in
    Portuguese) - a yes and a question in one message. The judge is spared a message that asks something, so the proposal
    stays pending: the safe direction (never records without a clear yes), pinned here so a change
    to it is a decision. The person says yes alone to record it."""
    from beeverforge.product import engine

    asked: list[str] = []
    module = SimpleNamespace(confirmed=lambda text, proposal: asked.append(text) or "approve",
                             settle_acceptance=lambda text, **k: None)
    project = SimpleNamespace(name="tar", language="en", product=SimpleNamespace(
        admins=[], agent_name="Nina"))
    entry = {"kind": "request", "answer": SimpleNamespace(draft=SimpleNamespace(title="t"))}
    monkeypatch.setattr(engine, "find_waiting", lambda *a, **k: ("k", entry))
    monkeypatch.setattr(engine, "_proposal_summary", lambda e: "a proposal")
    monkeypatch.setattr(engine, "proposal_of", lambda e, p: None)
    recorded: list[str] = []
    monkeypatch.setattr(engine, "confirm_staged", lambda *a, **k: recorded.append("written"))

    engine.settle(project, text="Yes, go ahead and record it. Just one doubt: does this hold for "
                                "the branch offices as well?", user="U1", thread="t",
                  module=module)

    assert asked == [] and recorded == []
