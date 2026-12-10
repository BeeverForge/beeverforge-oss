"""A large product and the PO's answer prompt built over it, block by block (lot 6, slice 2).

A BED, NOT A TEST. The golden fixture is six requirements and a handful of cards; the prompt the
real PO was handed on a real product was 120 to 190 KB. This builds the same SHAPE at that scale — a big
requirements index, a board, a glossary, three mounted sources with maps, a bundle and a system
map, blind spots, capabilities, a briefing and a conversation — with the role's own collaborators,
so the test measures the prompt the role writes and not an estimate of it.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from beeverforge.product.corpus import load_corpus
from beeverforge.product.domain import Domain, Fact
from beeverforge.product.role import ProductRole
from beeverforge.product.sight import Sight
from beeverforge.product.sources import Mount
from beeverforge.product.triage import Ticket

FACTS = ".beeverforge-facts-product"
REQUIREMENTS = 160
CARDS = 260
GLOSSARY = 90

_REQ = """# REQ-{n:04d} — {title}

- **Status:** {status}
- **Asked by:** helena
- **Date:** 2024-0{m}-1{d}
- **Supersedes:** —

## Why

Finance needs {title} so the monthly close does not depend on a spreadsheet.

## What must be true

- [ ] {title} is available to every cost centre
- [ ] a change to it is recorded with who made it

## Out of scope

- anything about the legacy ledger

## Affects

- `finance/module_{k}.py`
- `finance/ui/screen_{k}.tsx`

## Open questions

## Decisions taken during execution

| date | decision | who decided, and where |
"""


class _Silent:
    """A harness that answers nothing: the bed measures the prompt, not a reply."""

    name = "recorded"

    def ask(self, *, sandbox, workspace, prompt: str, phase: str):
        return SimpleNamespace(ok=False, raw_output="", summary="", harness="recorded",
                               pause_reason=None, structured=None, input_tokens=0,
                               output_tokens=0, cost_usd=0.0)


def corpus(root: Path):
    folder = root / "requirements"
    folder.mkdir(parents=True, exist_ok=True)
    for n in range(1, REQUIREMENTS + 1):
        status = "accepted" if n % 4 else "proposed"
        title = f"Cost centre allocation rule number {n} for the group consolidation"
        (folder / f"{n:04d}-allocation-rule-{n}.md").write_text(
            _REQ.format(n=n, title=title, status=status, m=1 + n % 9, d=n % 9, k=n % 17),
            encoding="utf-8")
    return load_corpus(folder)


def cards() -> list:
    columns = ["Backlog", "To Do", "In Progress", "Review", "Done"]
    return [Ticket(number=str(1000 + n),
                   title=f"Allocation screen {n}: show the consolidated balance per cost centre",
                   state="closed" if n % 5 == 4 else "open",
                   state_reason="completed" if n % 5 == 4 else "", column=columns[n % 5])
            for n in range(CARDS)]


def domain() -> Domain:
    return Domain(facts=[Fact(term=f"term {n}", body="what it means in this business " * 3,
                              status="confirmado" if n % 3 == 0 else "aprendido")
                         for n in range(GLOSSARY)])


def sight() -> Sight:
    return Sight(
        blind=[f"`finance/service_{n}` — no concept describes it yet; the code is not mapped"
               for n in range(25)],
        capabilities=["", "# The product's capabilities", ""] + [
            f"- capability {n}: Consolidate the group's balances per period (confirmed) — "
            f"served by `finance/module_{n}.py`" for n in range(40)])


def mounts() -> list:
    return [Mount(repo=f"tar/service-{n}", path=f"code/tar--service-{n}", own=n == 0,
                  map=f"code/tar--service-{n}/MODULE_MAP.md") for n in range(3)]


def briefing():
    return SimpleNamespace(
        lines=tuple(f"Card #{1000 + n} is waiting on a product admin since {n + 1} days; its "
                    f"change is built and its preview is ready (now.md, 2 hours ago)"
                    for n in range(24)), left_out=0, raw=False)


def conversation(turns: int = 6) -> str:
    return "\n".join(f"[2026-12-0{1 + n % 8} 10:0{n % 6}] person:U1: message {n} about the "
                     f"allocation rule and what the close needs this month" for n in range(turns))


def role(tmp_path, *, harness=None, facts: bool = True, lookup_written: bool | None = True,
         **more) -> ProductRole:
    """The PO over a large product, with the pack mounted (or not). `lookup_written` is what
    the module says after `add_lookup` wrote the lookup files beside the pack: True here (the
    default), False when it could not, None to leave the role as it is built."""
    root = Path(tmp_path)
    mounted = {"docs": "docs", "code": "code/tar--service-0", "okf": "docs/.okf",
               "system": "docs/.okf/system", "flows": "docs/.okf/flows"}
    if facts:
        mounted["facts"] = FACTS
    built = ProductRole(harness or _Silent(),
                       corpus=corpus(root), agent_name="Nina", cards=cards(), domain=domain(),
                       mounted=mounted, mounts=mounts(), sight=sight(), briefing=briefing(),
                       onboarding=[(f"docs/onboarding/{n}.md", "what the onboarding wrote")
                                   for n in range(8)],
                       project_name="tar", language="en", spoken="en", **more)
    if lookup_written is not None:
        built.lookup_written = bool(lookup_written and facts)
    return built


def blocks(tmp_path, *, lean: bool, conversation: str | None = None) -> dict[str, int]:
    """Characters of each block of the answer prompt, as the role wrote them (`ProductRole.blocks`),
    for the lean prompt or for the one it replaced (`BEEVERFORGE_PRODUCT_LEAN=off`)."""
    import os

    before = os.environ.get("BEEVERFORGE_PRODUCT_LEAN")
    os.environ["BEEVERFORGE_PRODUCT_LEAN"] = "on" if lean else "off"
    try:
        r = role(tmp_path)
        r.answer(sandbox=None, workspace=None, question="What holds today?",
                 conversation=CONVERSATION_TEXT if conversation is None else conversation,
                 now="## When\nTuesday 9 December 2026, 10:00")
        return dict(r.blocks)
    finally:
        if before is None:
            os.environ.pop("BEEVERFORGE_PRODUCT_LEAN", None)
        else:
            os.environ["BEEVERFORGE_PRODUCT_LEAN"] = before


CONVERSATION_TEXT = conversation(6)


def role_source() -> str:
    """The text of the role's rulebook as it is written in the tree: the role's own module and the
    acts' (`product/acts.py`), where the paragraphs of the old answer instruction moved. A guard
    that pins a sentence of an act follows the sentence here."""
    root = Path(__file__).resolve().parents[1] / "beeverforge" / "product"
    return (root / "role.py").read_text(encoding="utf-8") + (root / "acts.py").read_text(
        encoding="utf-8")
