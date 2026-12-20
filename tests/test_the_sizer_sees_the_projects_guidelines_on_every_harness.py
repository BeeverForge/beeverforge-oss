"""The auto-split sizer is handed the project's guidelines on every harness (#1008, part c).

On Claude the sizer's prompt is the brief every pass carries (`ticket_brief`), the declared
documents in it under the prompt budget (ADR-0056). Every other harness is sized through
`techlead._ticket_text`, which carried none: a project that wrote how large a card may be, or what
every story must state, saw its cards split without it.

Each test asks the REHEARSAL (`rehearsal.ask`, the one caller of the sizer) with a real checkout
on disk and reads the prompt the harness was handed. Only the harness's own call is faked.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent import registry
from beeverforge.adapters.agent.base import NOTICE_HEADING, ticket_brief
from beeverforge.adapters.agent.techlead import _ticket_text
from beeverforge.contracts import AcceptanceCriterion, AgentRunResult, Manifest, Ticket
from beeverforge.orchestrator import context as ctx
from beeverforge.runtime import rehearsal

BUDGET = "BEEVERFORGE_PROMPT_BUDGET"
UNREAD_HEADING = "### Declared and could not be read"
EVERY_HARNESS = sorted(registry.HARNESSES)
#: …and the ones sized through `techlead._ticket_text`, which had no guideline
GENERIC = [h for h in EVERY_HARNESS if h != "claude_code"]

STORY = "# Stories\nEvery part names its upgrade path."
MONEY = "# Money\nMoney is Decimal, never float."


@pytest.fixture(autouse=True)
def _the_default_budget(monkeypatch):
    monkeypatch.delenv(BUDGET, raising=False)


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def _card() -> Ticket:
    return Ticket(id="#7", title="Add a thing", repo="o/app", objective="add the thing",
                  acceptance_criteria=[AcceptanceCriterion(text="the thing is there")])


def _manifest(*guidelines: str, components: dict[str, list[str]] | None = None,
              **docs) -> Manifest:
    return Manifest(docs={"guidelines": list(guidelines), **docs}, validate={"test": "true"},
                    components={name: {"path": f"{name}/**", "stack": "python", "guidelines": g}
                                for name, g in (components or {}).items()})


def _sized(harness: str, root: Path, manifest: Manifest, monkeypatch) -> str:
    """The prompt `harness` was handed for the sizing of one card of `root`."""
    asked: list[str] = []

    def answer(self, sandbox=None, workspace=None, prompt="", phase="", **kw):
        asked.append(prompt)
        return AgentRunResult(ok=True, summary="{}")

    project = SimpleNamespace(name="books", harness=harness, model=None, language=None)
    built = registry.build_techlead(project)
    door = "_invoke" if harness == "claude_code" else "ask"
    monkeypatch.setattr(type(getattr(built, "agent", built)), door, answer)
    rehearsal.ask(project, _card(), checkout=root, manifest=manifest)
    assert len(asked) == 1, "the sizing is one call"
    return asked[0]


def _without_markers(text: str) -> str:
    """`text` with the fence marker, drawn per prompt, written as one word."""
    return re.sub(r"(<<<(?:end )?data )[0-9a-f]+", r"\1N", text)


# ── every harness, every guideline, once ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_the_sizer_is_handed_each_guideline_once_in_the_order_the_manifest_names_them(
        harness, tmp_path, monkeypatch):
    _write(tmp_path, {"rules/stories.md": STORY, "rules/money.md": MONEY,
                      "api/rules.md": "# API\nEvery route is versioned."})
    prompt = _sized(harness, tmp_path, _manifest("rules/stories.md", "rules/money.md",
                                                 components={"api": ["api/rules.md"]}), monkeypatch)

    at = [prompt.index(x) for x in (STORY, MONEY, "Every route is versioned.")]
    assert at == sorted(at), "the cascade's order: the project's, then its components'"
    for text in (STORY, MONEY, "Every route is versioned."):
        assert prompt.count(text) == 1
    assert "## Declared by this project — AUTHORITATIVE" in prompt[:at[0]]


@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_a_file_named_under_two_keys_is_handed_once(harness, tmp_path, monkeypatch):
    _write(tmp_path, {"rules/stories.md": STORY})
    prompt = _sized(harness, tmp_path,
                    _manifest("rules/stories.md", components={"api": ["./rules/stories.md"]},
                              constraints="rules/*.md"), monkeypatch)

    assert prompt.count(STORY) == 1


@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_the_size_rules_document_is_not_said_again_among_the_guidelines(
        harness, tmp_path, monkeypatch):
    """`docs/configuration.md`: the rule's file "may also stay listed under `guidelines`"."""
    rule = "One pull request is about 500 changed lines."
    _write(tmp_path, {"rules/size.md": rule + "\n", "rules/money.md": MONEY})
    prompt = _sized(harness, tmp_path, _manifest("rules/size.md", "rules/money.md",
                                                 size_rule="rules/size.md"), monkeypatch)

    assert prompt.count(rule) == 1 and prompt.count(MONEY) == 1
    assert prompt.index("Size rule (binding") < prompt.index(rule) < prompt.index(MONEY)


@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_a_size_rule_that_was_cut_keeps_its_whole_text_among_the_guidelines(
        harness, tmp_path, monkeypatch):
    """The rule's block carries 4,000 characters: what it lost is only in the guideline."""
    _write(tmp_path, {"rules/size.md": "r" * 5_000 + " THE LAST CLAUSE"})
    prompt = _sized(harness, tmp_path,
                    _manifest("rules/size.md", size_rule="rules/size.md"), monkeypatch)

    assert "THE LAST CLAUSE" in prompt


def test_the_size_rules_file_declared_as_a_constraint_stays_in_the_claudes_brief(
        tmp_path, monkeypatch):
    """A constraint that happens to be the size rule's file is not a guideline: the brief carries
    it under Constraints as it did before, while only a copy among the guidelines is dropped."""
    rule = "One pull request is about 500 changed lines."
    _write(tmp_path, {"docs/size.md": rule + "\n", "docs/adr/0001-kiln.md": "# The kiln decision"})
    prompt = _sized("claude_code", tmp_path,
                    _manifest(constraints="docs/**", size_rule="docs/size.md"), monkeypatch)

    constraints = prompt[prompt.index("### Constraints (ADRs — must not be violated)"):]
    assert rule in constraints, "the constraint file left the brief"
    assert prompt.count(rule) == 2, "the rule is first and the constraint is kept under Constraints"


# ── what the sizer of a harness without one of its own still does not see ────────────────────────

@pytest.mark.parametrize("harness", GENERIC)
def test_the_rest_of_the_declared_documents_stay_out_of_the_tickets_text(
        harness, tmp_path, monkeypatch):
    _write(tmp_path, {"rules/money.md": MONEY, "docs/adr/0001-kiln.md": "# The kiln decision"})
    prompt = _sized(harness, tmp_path, _manifest("rules/money.md", constraints="docs/adr/*.md"),
                    monkeypatch)

    assert MONEY in prompt and "The kiln decision" not in prompt
    assert (ctx.ORG_DEFAULTS_DIR / "tdd.md").read_text()[:200] not in prompt


def test_a_project_without_guidelines_gets_the_text_it_got_before(tmp_path):
    """Written out, not computed: the text of 0.3.4 for this card, byte for byte."""
    _write(tmp_path, {"docs/adr/0001-kiln.md": "# The kiln decision"})
    context = ctx.build_context(_manifest(constraints="docs/adr/*.md"), tmp_path, _card(),
                                knowledge_map="")
    context.number_the_criteria = True

    assert context.documents, "the records and the framework's baseline are in the context"
    assert _ticket_text(context) == (
        "# Ticket #7: Add a thing\n\n## Objective\nadd the thing\n\n"
        "## Acceptance criteria (numbered as the platform counts them)\n1. the thing is there")


@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_a_project_without_guidelines_gets_one_prompt_whatever_the_budget(
        harness, tmp_path, monkeypatch):
    bare = _sized(harness, tmp_path, _manifest(), monkeypatch)
    monkeypatch.setenv(BUDGET, "off")

    assert UNREAD_HEADING not in bare and NOTICE_HEADING not in bare
    assert _without_markers(_sized(harness, tmp_path, _manifest(), monkeypatch)) == (
        _without_markers(bare))


# ── under the prompt budget ──────────────────────────────────────────────────────────────────────

def _three(root: Path) -> Manifest:
    names = [f"rules/{n}.md" for n in ("one", "two", "three")]
    _write(root, {n: f"# {n}\n" + n[6] * 3_000 for n in names})
    return _manifest(*names)


@pytest.mark.parametrize("harness", GENERIC)
def test_a_guideline_over_the_budget_is_named_and_not_inlined(
        harness, tmp_path, monkeypatch, caplog):
    manifest = _three(tmp_path)
    monkeypatch.setenv(BUDGET, "7500")
    with caplog.at_level(logging.WARNING):
        prompt = _sized(harness, tmp_path, manifest, monkeypatch)

    # THE BRIEF'S ORDER: the last declared is tried first, what is kept reads in the file's order
    assert "t" * 3_000 in prompt and prompt.count("# rules/three.md") == 1
    assert "# rules/one.md" not in prompt and "o" * 3_000 not in prompt
    assert prompt.index("# rules/two.md") < prompt.index("# rules/three.md")
    notice = prompt[prompt.index(NOTICE_HEADING):]
    assert "`rules/one.md` — left out (3,015 characters)" in notice
    assert "a budget of 7,500 bytes" in notice and BUDGET in notice
    said = [r.getMessage() for r in caplog.records if "leaves 1 of 3" in r.getMessage()]
    assert len(said) == 1, "one line in the job's log, as the brief says it"


def test_the_budget_bounds_the_tickets_whole_text_to_the_byte(tmp_path):
    """The fit is measured on the text the harness is handed, the card in it: at exactly its size
    every guideline is kept, and one byte under it the first declared is left out."""
    context = ctx.build_context(_three(tmp_path), tmp_path, _card(), knowledge_map="")
    context.prompt_budget = None
    whole = _ticket_text(context)

    context.prompt_budget = len(whole.encode())
    assert _ticket_text(context) == whole
    context.prompt_budget -= 1
    less = _ticket_text(context)
    assert "# rules/one.md" not in less and "# rules/two.md" in less and "# rules/three.md" in less


@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_the_budget_turned_off_inlines_every_guideline(harness, tmp_path, monkeypatch):
    manifest = _three(tmp_path)
    monkeypatch.setenv(BUDGET, "off")
    prompt = _sized(harness, tmp_path, manifest, monkeypatch)

    assert all(f"# rules/{n}.md" in prompt for n in ("one", "two", "three"))
    assert "left out" not in prompt


@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_a_guideline_cut_at_its_own_length_is_said_to_be(harness, tmp_path, monkeypatch):
    _write(tmp_path, {"rules/long.md": "g" * 9_000})
    prompt = _sized(harness, tmp_path, _manifest("rules/long.md"), monkeypatch)

    assert "`rules/long.md` — inlined up to 8,000 of 9,000 characters" in prompt


# ── a guideline nobody can read ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_a_guideline_that_cannot_be_read_is_named_and_the_card_is_still_sized(
        harness, tmp_path, monkeypatch):
    root = _write(tmp_path / "clone", {"rules/money.md": MONEY})
    (root / "rules" / "latin.md").write_bytes(b"caf\xe9 \xff\xfe rule")
    (tmp_path / "outside.md").write_text("a secret of the worker")
    prompt = _sized(harness, root, _manifest("rules/latin.md", "rules/gone.md", "../outside.md",
                                             "rules/money.md"), monkeypatch)

    assert MONEY in prompt and "a secret of the worker" not in prompt
    unread = prompt[prompt.index(UNREAD_HEADING):]
    assert "- rules/latin.md (could not be read: not UTF-8)" in unread
    assert "- rules/gone.md (missing)" in unread
    assert "- ../outside.md (outside the repository)" in unread


@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_a_guideline_the_worker_cannot_open_is_named_and_the_card_is_still_sized(
        harness, tmp_path, monkeypatch, caplog):
    """A file that is there and that the worker may not open (a mode, a mount) is not a missing one:
    it is named as what it is, traced, and the card is sized on the rest."""
    root = _write(tmp_path, {"rules/money.md": MONEY, "rules/locked.md": "a rule nobody may read"})
    opened = Path.read_text

    def refuse(self, *args, **kwargs):
        if self.name == "locked.md":
            raise PermissionError(13, "Permission denied", str(self))
        return opened(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refuse)
    trace: list[ctx.Traced] = []
    with caplog.at_level(logging.WARNING):
        context = ctx.build_context(_manifest("rules/locked.md", "rules/money.md"), root, _card(),
                                    knowledge_map="", trace=trace)
        prompt = _sized(harness, root, _manifest("rules/locked.md", "rules/money.md"), monkeypatch)

    assert MONEY in prompt and "a rule nobody may read" not in prompt
    assert "- rules/locked.md (could not be read: PermissionError)" in prompt[
        prompt.index(UNREAD_HEADING):]
    assert context.guidelines_unread == ["rules/locked.md (could not be read: PermissionError)"]
    assert [(t.name, t.fate) for t in trace if t.name.startswith("rules/")] == [
        ("rules/locked.md", ctx.UNREADABLE), ("rules/money.md", ctx.KEPT)]
    assert any("rules/locked.md" in r.getMessage() and "readable by the worker" in r.getMessage()
               for r in caplog.records)


@pytest.mark.parametrize("harness", EVERY_HARNESS)
def test_a_guideline_whose_file_cannot_be_checked_is_named_and_the_card_is_still_sized(
        harness, tmp_path, monkeypatch):
    """A guideline under a directory the worker may not enter fails its stat: named as unread
    and the card is still sized."""
    root = _write(tmp_path, {"rules/money.md": MONEY, "rules/hidden.md": "a rule nobody may stat"})
    original = Path.is_file

    def refuse(self, *args, **kwargs):
        if self.resolve() == (root / "rules" / "hidden.md").resolve():
            raise PermissionError(13, "Permission denied", str(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "is_file", refuse)
    prompt = _sized(harness, root, _manifest("rules/hidden.md", "rules/money.md"), monkeypatch)

    assert MONEY in prompt and "a rule nobody may stat" not in prompt
    assert "- rules/hidden.md (could not be read: PermissionError)" in prompt[
        prompt.index(UNREAD_HEADING):]


def test_the_builders_brief_names_it_too_and_the_log_says_the_remedy(tmp_path, caplog):
    """One file saved in Latin-1 raised out of `build_context`: no card of the project was sized
    and no job had a context."""
    _write(tmp_path, {"rules/money.md": MONEY})
    (tmp_path / "rules" / "latin.md").write_bytes(b"caf\xe9 rule")
    trace: list[ctx.Traced] = []
    with caplog.at_level(logging.WARNING):
        context = ctx.build_context(_manifest("rules/latin.md", "rules/money.md"), tmp_path,
                                    _card(), knowledge_map="", trace=trace)

    brief = ticket_brief(context)
    assert MONEY in brief and "- rules/latin.md (could not be read: not UTF-8)" in brief
    assert [(t.name, t.fate) for t in trace if t.name.startswith("rules/")] == [
        ("rules/latin.md", ctx.UNREADABLE), ("rules/money.md", ctx.KEPT)]
    assert any("rules/latin.md" in r.getMessage() and "save it as UTF-8" in r.getMessage()
               for r in caplog.records)


# ── explain says an unreadable guideline in the reader's language ───────────────────────────────

@pytest.mark.parametrize("how,language,said", [
    ("latin", "en", "left out — not UTF-8 — save it as UTF-8"),
    ("latin", "pt-BR", "deixado de fora — não é UTF-8 — salve-o em UTF-8"),
    ("locked", "en", "left out — could not be read — save it as UTF-8, readable by the worker"),
    ("locked", "pt-BR", "deixado de fora — não pôde ser lido — salve-o em UTF-8, legível pelo "
                         "worker"),
])
def test_explain_names_an_unreadable_guideline_in_the_readers_language(
        how, language, said, tmp_path, monkeypatch):
    """The trace detail is a key `explain` translates: `not UTF-8` and `could not be read` were
    English-only under pt-BR and `why.could not be read` was never looked up."""
    import yaml

    from beeverforge.orchestrator import explain as ex

    repo = tmp_path / "repo"
    (repo / ".beeverforge").mkdir(parents=True)
    (repo / ".beeverforge" / "project.yaml").write_text(yaml.safe_dump(
        {"version": 1, "docs": {"guidelines": [f"rules/{how}.md"]}}))
    (repo / "rules").mkdir()
    target = repo / "rules" / f"{how}.md"
    if how == "latin":
        target.write_bytes(b"caf\xe9 rule")
    else:
        target.write_text("a rule nobody may read")
        opened = Path.read_text

        def refuse(self, *args, **kwargs):
            if self.resolve() == target.resolve():
                raise PermissionError(13, "Permission denied", str(self))
            return opened(self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", refuse)

    out = ex.explain(str(repo), language=language)

    line = next(row for row in out.splitlines() if f"rules/{how}.md" in row)
    assert said in line, line
