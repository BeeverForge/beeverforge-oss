"""A file sent while a proposal waits for confirmation reaches the answer (#876).

A person attached a Markdown file while the role had a proposal waiting for their yes. The role
answered that only the file's name had reached it, and every later turn said the same while the
proposal stayed pending — the files sent earlier (#381) included.

`engine.turn` settles first: with a proposal pending and a reply the word lists cannot read (a
message of files alone is `[name.md]`), `settle` asks `module.confirmed()`, and that pass builds the
role — `_role()` → `_write_facts()` → `_the_attachments()` — before the engine has handed the
module the message's files (`answer(attachments=…)`) or its conversation (`answering_in`). The read
was cached on the module "once per turn", so the answer was handed the judge's empty one.

What these tests hold: a read is reused only for the same conversation and the same files; the
answer of a real `ProductModule` whose judge ran first is handed the message's file, in its pack
and in its prompt; and the conversation's earlier files reach it too.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from beeverforge.contracts import AgentRunResult
from beeverforge.product import attachments as files
from beeverforge.product.module import _the_attachments
from tests import documents_bed as bed

ANA = "person:ana"
RULES = b"# Assessment rules\n\nRule 36: a request that stores client data is assessed at L2.\n"


def _module(project, conversation: str = "", carried=()):
    """A module as `_the_attachments` reads it: its conversation and its message's files."""
    return SimpleNamespace(project=project, _conversation=conversation,
                           _attachments=[f.as_dict() for f in carried])


def _counted(monkeypatch) -> list[int]:
    """How many times the store's files are read for a turn — "once" is a count, not an identity:
    a read made again hands back a tuple that is as much `module._attached_read` as the first."""
    reads: list[int] = []
    real = files.for_the_turn

    def counting(*a, **k):
        reads.append(1)
        return real(*a, **k)

    monkeypatch.setattr(files, "for_the_turn", counting)
    return reads


def test_a_read_made_before_the_message_s_files_never_stands_for_the_answer(tmp_path,
                                                                           monkeypatch):
    project = bed.project(tmp_path)
    rules = files.store(bed.KEY, conversation=ANA, name="rules.md", data=RULES)
    module = _module(project)

    # the judge's pass: no conversation told yet, no files handed yet
    assert _the_attachments(module) == ({}, []) and module._attached_listed == []

    # the answer's pass, on the same module: the engine has handed both now
    module._conversation, module._attachments = ANA, [rules.as_dict()]
    reads = _counted(monkeypatch)
    texts, images = _the_attachments(module)
    assert "Rule 36" in texts["found/attached-1.md"] and images == []
    assert [(i["name"], i["file"]) for i in module._attached_listed] == [
        ("rules.md", "found/attached-1.md")]
    # and read once for it: the pack and the role are handed the same read
    done = len(reads)
    assert _the_attachments(module) is module._attached_read and len(reads) == done


def test_the_message_s_own_file_is_read_though_its_conversation_was_read_before(tmp_path):
    """The same conversation, now with the message's file: read again, as the message's own —
    not the earlier read, where the same file was one sent earlier."""
    project = bed.project(tmp_path)
    rules = files.store(bed.KEY, conversation=ANA, name="rules.md", data=RULES)
    module = _module(project, ANA)
    _the_attachments(module)
    assert [i.get("earlier") for i in module._attached_listed] == [True]

    module._attachments = [rules.as_dict()]
    texts, _images = _the_attachments(module)
    [line] = module._attached_listed
    assert not line.get("earlier"), "the message's own file was handed as one sent earlier"
    assert texts["found/attached-1.md"].startswith("# Attached to the message: rules.md")


def test_the_conversation_s_earlier_files_reach_the_answer_after_the_judge_s_pass(tmp_path):
    project = bed.project(tmp_path)
    files.store(bed.KEY, conversation=ANA, name="rules.md", data=RULES)
    module = _module(project)
    _the_attachments(module)

    # "can't you open and read a file?" — the message carries nothing, the conversation does
    module._conversation = ANA
    texts, _images = _the_attachments(module)
    [line] = module._attached_listed
    assert line["name"] == "rules.md" and line["earlier"] is True
    assert "Rule 36" in texts[line["file"]]


class _Agent:
    """The role's model, recording every prompt it is handed."""

    name = "recording"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary="neither" if phase != "ask" else "Li o ficheiro.")


def _real_module(tmp_path, monkeypatch):
    """A real `ProductModule` with a recording model, its workspace a directory of the test's and
    nothing read over a network: the board is empty and the answer is not bounded."""
    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext
    from beeverforge.product.module import ProductModule

    agent = _Agent()
    module = ProductModule(bed.project(tmp_path), agent=agent, context=ProductContext(
        link=ProductLink(active=True, docs_repo="lark/context")))
    root = tmp_path / "ws"
    root.mkdir()
    module._combined = str(root)
    monkeypatch.setattr(module, "_workspace", lambda: (None, str(root)))
    monkeypatch.setattr(module, "_board_cards", lambda: [])
    monkeypatch.setattr(module, "already_asked", lambda _q: "")
    monkeypatch.setattr("beeverforge.product.module._bound_answer", lambda _m, answer: answer)
    return module, agent, root


def _handed_the_file(agent: _Agent, root: Path) -> None:
    """The answer was told of the file, and its pack holds what the file says."""
    prompt = agent.prompts[-1]
    assert "## Attached to this message (1 file)" in prompt, "the answer was not told of the file"
    assert "found/attached-1.md` — rules.md" in prompt
    [written] = [p / "found" / "attached-1.md" for p in root.iterdir()
                 if (p / "found" / "attached-1.md").is_file()]
    assert "Rule 36" in written.read_text(encoding="utf-8")


def test_a_real_module_whose_judge_ran_first_hands_the_answer_the_file(tmp_path, monkeypatch):
    """The turn's own order (`engine.turn`): the judge of a pending proposal, then the
    conversation, then the answer with the message's file."""
    module, agent, root = _real_module(tmp_path, monkeypatch)
    rules = files.store(bed.KEY, conversation=ANA, name="rules.md", data=RULES)

    module.confirmed("[rules.md]", proposal="requirement 7: the revised assignment rule")
    module.answering_in(ANA)
    module.answer("[rules.md]", conversation="", attachments=[rules.as_dict()])

    _handed_the_file(agent, root)


def test_with_no_proposal_pending_the_same_module_hands_the_answer_the_file(tmp_path,
                                                                            monkeypatch):
    """The control: the same module and file, no judge first — what held before this fix, so the
    test above fails for the judge's pass and for nothing in its bed."""
    module, agent, root = _real_module(tmp_path, monkeypatch)
    rules = files.store(bed.KEY, conversation=ANA, name="rules.md", data=RULES)

    module.answering_in(ANA)
    module.answer("[rules.md]", conversation="", attachments=[rules.as_dict()])

    _handed_the_file(agent, root)
