"""A fixed fixture of the product role for the knowledge source's tests (ADR-0052 D15): its
project, its index, and a module that stands in for a turn; and the registry the platform writes
for a project that never named the source, recorded under
`tests/fixtures/the_product_role_as_recorded/`.

A BED, NOT A TEST."""

from __future__ import annotations

import difflib
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import index_bed as bed

AS_RECORDED = Path(__file__).parent / "fixtures" / "the_product_role_as_recorded"

QUESTION = "What holds today about invoice numbering?"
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


def the_registry(tmp_path) -> dict[str, bytes]:
    """The registry the platform writes for the fixture's project — one that never named the
    knowledge source — at a fixed place, so the file is the same on every machine."""
    from beeverforge.registry import ProjectRegistry

    written = tmp_path / "registry.yaml"
    ProjectRegistry(written).add(bed.project(Path("/srv/products")))
    return {"registry/registry.yaml": written.read_bytes()}


# ── the comparison ───────────────────────────────────────────────────────────────────────────────

def recorded() -> dict[str, bytes]:
    return {path.relative_to(AS_RECORDED).as_posix(): path.read_bytes()
            for path in sorted(AS_RECORDED.rglob("*")) if path.is_file()}


def same(now: dict[str, bytes], recorded: dict[str, bytes]) -> None:
    assert sorted(now) == sorted(recorded), "the files written are not the files recorded"
    for name in sorted(recorded):
        if now[name] != recorded[name]:
            diff = list(difflib.unified_diff(
                recorded[name].decode(errors="replace").splitlines(),
                now[name].decode(errors="replace").splitlines(),
                fromfile=f"recorded/{name}", tofile=f"now/{name}", lineterm="", n=1))
            pytest.fail(f"{name} is not the file recorded:\n" + "\n".join(diff[:60]))
