"""Without a knowledge source switched on, the product role reads and is asked exactly what it was
before the knowledge-source axis existed: the facts pack and the four prompts are, byte for byte,
the ones recorded under `tests/fixtures/the_product_role_as_recorded/` (ADR-0052 D15).

WHY RECORDED, AND NOT COMPARED WITH A RUN THAT PATCHES THE STEP OUT. A comparison inside one run
holds only what the patch takes out: a change that alters the pack or a prompt for everyone, and
the step with it, passes it. The files were written by the core before the axis was added
(2026-12-01, on the `main` the axis was built on), so this test says what that change must never
alter: the pack of a turn (every file, its manifest among them) and the prompts of an answer, a
draft, a breakdown into issues and a survey.

WHAT "OFF" IS. `BEEVERFORGE_KNOWLEDGE_SOURCE` unset, empty, `none`, or ` NONE `; and the service's
address, its time bound and a project's own token configured, with the row itself not named. Under
every one of them no HTTP request leaves this process: a transport that fails on any request is in
place, and it is never called.

WHEN A CHANGE MEANS TO ALTER THE PACK OR A PROMPT FOR EVERYONE, it records the files again — run
this file with `RECORD_THE_PRODUCT_ROLE_AS_IT_IS=1` — and the files' diff is read in its review
beside the change. A change to the knowledge source alone never needs to.
"""

from __future__ import annotations

import difflib
import os
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from beeverforge.product.module import ProductModule
from beeverforge.product.role import ProductRole
from tests import index_bed as bed

AS_RECORDED = Path(__file__).parent / "fixtures" / "the_product_role_as_recorded"
#: Set to `1` to write the recorded files again from this tree (see the module's docstring).
RECORD = "RECORD_THE_PRODUCT_ROLE_AS_IT_IS"

QUESTION = "What holds today about invoice numbering?"
REQUEST = "A credit note should name the invoice it corrects"
#: The pack's folder as the role's prompt names it: the pack's own name is random per turn.
FACTS = ".beeverforge-facts-0000"
#: The variable a project names for its own token, and a value no file may ever carry.
TOKEN_ENV, TOKEN = "KNOWLEDGE_TOKEN_TIDEWATER", "kn.role.tidewater.never-written-anywhere"

#: Every way a deployment leaves the knowledge source off: what each sets in the environment.
OFF = {
    "unset": {},
    "empty": {"BEEVERFORGE_KNOWLEDGE_SOURCE": ""},
    "none": {"BEEVERFORGE_KNOWLEDGE_SOURCE": "none"},
    "NONE, spaced": {"BEEVERFORGE_KNOWLEDGE_SOURCE": " NONE "},
    "everything but the row": {"BEEVERFORGE_KNOWLEDGE_URL": "https://knowledge.example",
                               "BEEVERFORGE_KNOWLEDGE_TIMEOUT_SECONDS": "8",
                               TOKEN_ENV: TOKEN},
}


# ── what is recorded ─────────────────────────────────────────────────────────────────────────────

def _project(tmp_path):
    """The fixture's project, naming its own token for the knowledge source: a registry entry a
    deployment with the axis off may well carry, and which changes nothing while it is off."""
    from beeverforge.contracts.product import ProductConfig

    made = bed.project(tmp_path)
    return made.model_copy(update={"product": ProductConfig.model_validate(
        {"docs_repo": "tidewater/context", "knowledge": {"token_env": TOKEN_ENV}})})


def the_pack(tmp_path) -> dict[str, bytes]:
    """Every file of the pack an answer's turn writes, by its path in the pack, with the pack's own
    random name stood in for."""
    project, _index = bed.build(tmp_path, project_=_project(tmp_path))
    root = tmp_path / "ws"
    root.mkdir()
    ctx = SimpleNamespace(available=True, corpus=bed.corpus(tmp_path / "context"),
                          requirements_dir="requirements", domain=None)
    module = SimpleNamespace(
        project=project, _combined=str(root), _turn_view=str(root), _workspace=lambda: None,
        _board_cards=lambda: bed.cards(), context=lambda: ctx, _facts_for="U1",
        _question=QUESTION, _said_before="", _conversation="person:U1",
        _documents_audience="internal", _product_model=None)
    into = ProductModule._write_facts(module)
    assert into is not None, "the pack was not written"
    return {f"pack/{path.relative_to(into).as_posix()}":
            path.read_bytes().replace(into.name.encode(), b"<pack>")
            for path in sorted(into.rglob("*")) if path.is_file()}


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


def the_prompts(tmp_path) -> dict[str, bytes]:
    """The prompts of an answer, a draft, a breakdown into issues and a survey, as the role writes
    them for the fixture's product."""
    corpus = bed.corpus(bed.context(tmp_path, into="prompts-context"))
    harness = _Recorded()
    role = ProductRole(harness, corpus=corpus, agent_name="Nina", cards=bed.cards(),
                       mounted={"docs": "docs", "code": "code", "facts": FACTS},
                       project_name="tidewater", language="en")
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

def _recorded() -> dict[str, bytes]:
    return {path.relative_to(AS_RECORDED).as_posix(): path.read_bytes()
            for path in sorted(AS_RECORDED.rglob("*")) if path.is_file()}


def _record(files: dict[str, bytes]) -> None:
    for name, body in files.items():
        where = AS_RECORDED / name
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_bytes(body)


def _same(now: dict[str, bytes], recorded: dict[str, bytes]) -> None:
    assert sorted(now) == sorted(recorded), "the files written are not the files recorded"
    for name in sorted(recorded):
        if now[name] != recorded[name]:
            diff = list(difflib.unified_diff(
                recorded[name].decode(errors="replace").splitlines(),
                now[name].decode(errors="replace").splitlines(),
                fromfile=f"recorded/{name}", tofile=f"now/{name}", lineterm="", n=1))
            pytest.fail(f"{name} is not the file recorded:\n" + "\n".join(diff[:60]))


@pytest.fixture
def no_request_leaves(monkeypatch):
    """A transport that fails on any request, in place of httpx's own: the list of what was asked
    stays empty, or the request fails the test where it was made."""
    sent: list[str] = []

    def refuse(self, request):
        sent.append(str(request.url))
        raise AssertionError(f"a request left this process while the add-on is off: {request.url}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    return sent


@pytest.mark.parametrize("how", sorted(OFF))
def test_off_the_pack_and_the_prompts_are_the_recorded_ones(how, tmp_path, monkeypatch,
                                                            no_request_leaves):
    for name, value in OFF[how].items():
        monkeypatch.setenv(name, value)

    now = {**the_pack(tmp_path / "pack"), **the_prompts(tmp_path / "prompts")}

    if os.environ.get(RECORD) == "1" and how == "unset":
        _record(now)
    _same(now, _recorded())
    assert no_request_leaves == []
    for body in now.values():
        assert TOKEN.encode() not in body
