"""The product role's facts pack and its four prompts for a fixed fixture — what
`tests/fixtures/the_product_role_as_recorded/` holds as the core wrote them before the
knowledge-source axis existed (ADR-0052 D15), and what a test writes now to compare with them.

A BED, NOT A TEST: both the test that holds the core to those bytes with the axis off and the
test of the axis switched on read the same builders, so "on" is measured against the very pack
"off" is held to (`test_without_a_knowledge_source_the_product_role_is_byte_for_byte_as_recorded.py`,
`test_the_product_role_reads_beeverforge_knowledge_when_switched_on.py`).
"""

from __future__ import annotations

import difflib
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.product.module import ProductModule
from beeverforge.product.role import ProductRole
from tests import index_bed as bed

AS_RECORDED = Path(__file__).parent / "fixtures" / "the_product_role_as_recorded"

QUESTION = "What holds today about invoice numbering?"
REQUEST = "A credit note should name the invoice it corrects"
#: The pack's folder as the role's prompt names it: the pack's own name is random per turn.
FACTS = ".beeverforge-facts-0000"
#: The variable the fixture's project names for its own token, and a value no file may carry.
TOKEN_ENV, TOKEN = "KNOWLEDGE_TOKEN_TIDEWATER", "kn.role.tidewater.never-written-anywhere"


# ── what is written ─────────────────────────────────────────────────────────────────────────────

def a_project(tmp_path, *, name: str = "tidewater", docs_repo: str = "tidewater/context",
              knowledge: dict | None = None):
    """The fixture's project, naming its own token for the knowledge source by default: a registry
    entry a deployment with the axis off may well carry, and which changes nothing while it is
    off. `knowledge` stands in for the whole `product.knowledge` section ({} for none)."""
    from beeverforge.contracts.product import ProductConfig

    made = bed.project(tmp_path, name=name, docs_repo=docs_repo)
    section = {"token_env": TOKEN_ENV} if knowledge is None else knowledge
    return made.model_copy(update={"product": ProductConfig.model_validate(
        {"docs_repo": docs_repo, **({"knowledge": section} if section else {})})})


def built(tmp_path, project=None):
    """The fixture read and indexed for `project` (the fixture's own by default), as a turn's sync
    would leave it — once per test, however many packs it writes."""
    made, _index = bed.build(tmp_path, project_=project or a_project(tmp_path))
    return made


def a_module(tmp_path, project, *, question: str = QUESTION, ws: str = "ws", **more):
    """An answer's turn of `project`, as far as writing its facts goes: the fixture's corpus and
    board, one person asking in private. `more` adds what a test needs the module to say."""
    root = tmp_path / ws
    root.mkdir(exist_ok=True)
    context = more.pop("context", {})
    ctx = SimpleNamespace(available=True, corpus=bed.corpus(tmp_path / "context"),
                          requirements_dir="requirements", domain=None, **context)
    return SimpleNamespace(**{
        "project": project, "_combined": str(root), "_turn_view": str(root),
        "_workspace": lambda: None, "_board_cards": lambda: bed.cards(), "context": lambda: ctx,
        "_facts_for": "U1", "_question": question, "_said_before": "",
        "_conversation": "person:U1", "_documents_audience": "internal", "_product_model": None,
        **more})


def pack_of(module) -> dict[str, bytes]:
    """Every file of the pack the module writes, by its path in the pack, with the pack's own
    random name stood in for."""
    into = ProductModule._write_facts(module)
    assert into is not None, "the pack was not written"
    return {f"pack/{path.relative_to(into).as_posix()}":
            path.read_bytes().replace(into.name.encode(), b"<pack>")
            for path in sorted(into.rglob("*")) if path.is_file()}


def the_pack(tmp_path, *, knowledge: dict | None = None) -> dict[str, bytes]:
    """The pack the fixture's answer writes, as recorded — for the fixture's project, or for one
    whose `product.knowledge` section is `knowledge` ({} for none)."""
    project = a_project(tmp_path, knowledge=knowledge)
    return pack_of(a_module(tmp_path, built(tmp_path, project)))


def the_registry(tmp_path) -> dict[str, bytes]:
    """The registry the platform writes for the fixture's project — one that never named the
    knowledge source — at a fixed place, so the file is the same on every machine."""
    from beeverforge.registry import ProjectRegistry

    written = tmp_path / "registry.yaml"
    ProjectRegistry(written).add(bed.project(Path("/srv/products")))
    return {"registry/registry.yaml": written.read_bytes()}


class _Recorded:
    """A harness that records the prompt it is handed and answers nothing."""

    name = "recorded"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def ask(self, *, sandbox, workspace, prompt: str, phase: str):
        self.prompts.append(prompt)
        return SimpleNamespace(ok=False, raw_output="", summary="recorded, not answered",
                               harness="recorded", pause_reason=None, structured=None,
                               input_tokens=0, output_tokens=0, cost_usd=0.0)


def the_prompts(tmp_path, *, knowledge_in_pack: bool = False) -> dict[str, bytes]:
    """The prompts of an answer, a draft, a breakdown into issues and a survey, as the role writes
    them for the fixture's product — for a pack that holds what a knowledge source found (or the
    line saying it could not be searched) when `knowledge_in_pack`, as `module.mounted` says it."""
    corpus = bed.corpus(bed.context(tmp_path, into="prompts-context"))
    harness = _Recorded()
    mounted = {"docs": "docs", "code": "code", "facts": FACTS,
               **({"knowledge": f"{FACTS}/found/knowledge.md"} if knowledge_in_pack else {})}
    role = ProductRole(harness, corpus=corpus, agent_name="Nina", cards=bed.cards(),
                       mounted=mounted, project_name="tidewater", language="en")
    # WHAT THE MODULE SAYS once `add_lookup` has written the lookup files beside the pack
    role.lookup_written = True
    asked = {
        "answer": lambda: role.answer(sandbox=None, workspace=None, question=QUESTION),
        "draft": lambda: role.draft(sandbox=None, workspace=None, request=REQUEST),
        "issues": lambda: role.issues_for(sandbox=None, workspace=None,
                                          requirement=corpus.by_number(9),
                                          sources=["tidewater/tidewater"]),
        "survey": lambda: role.survey(sandbox=None, workspace=None, areas=["billing"]),
    }
    prompts: dict[str, bytes] = {}
    for name, ask in asked.items():
        ask()
        prompts[f"prompts/{name}.txt"] = harness.prompts[-1].encode()
    return prompts


# ── the comparison ───────────────────────────────────────────────────────────────────────────────

def recorded() -> dict[str, bytes]:
    return {path.relative_to(AS_RECORDED).as_posix(): path.read_bytes()
            for path in sorted(AS_RECORDED.rglob("*")) if path.is_file()}


def record(files: dict[str, bytes]) -> None:
    for name, body in files.items():
        where = AS_RECORDED / name
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_bytes(body)


def same(now: dict[str, bytes], recorded: dict[str, bytes]) -> None:
    assert sorted(now) == sorted(recorded), "the files written are not the files recorded"
    for name in sorted(recorded):
        if now[name] != recorded[name]:
            diff = list(difflib.unified_diff(
                recorded[name].decode(errors="replace").splitlines(),
                now[name].decode(errors="replace").splitlines(),
                fromfile=f"recorded/{name}", tofile=f"now/{name}", lineterm="", n=1))
            pytest.fail(f"{name} is not the file recorded:\n" + "\n".join(diff[:60]))
