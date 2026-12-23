"""`python -m beeverforge.roles.tools` writes `docs/TOOLS.md` from the folder (ADR-0067)."""

from __future__ import annotations

from pathlib import Path

from beeverforge.roles import tools
from beeverforge.roles.door import KINDS
from beeverforge.roles.tools.tell_nothing import silence


def page() -> str:
    """What the product role can do, made from the files of this folder and nothing else."""
    out = [
        "# What the product role can do",
        "",
        "Made from `beeverforge/roles/tools/` (`python -m beeverforge.roles.tools`): one file per "
        "act, and a test fails when this page is out of date or a tool is declared elsewhere "
        "(record 0067). The role calls a tool; code does the act, the same every time, and the "
        "receipt stands under the reply (record 0066).",
        "",
    ]
    for module in tools.MODULES:
        name = module.__name__.rsplit(".", 1)[-1]
        out += [f"## `{name}` (`roles/tools/{name}.py`)", ""]
        if module.GROUP:
            _name, intro, table = module.GROUP
            out += [intro, ""]
            extra = [module.PREPARE] if hasattr(module, "PREPARE") else []
            by = {part.name: part for part in (*module.PARTS, *extra)}
            for do, (legacy, blurb) in table.items():
                part = by.get(legacy)
                writes = "writes" if part is not None and part.writes else "reads"
                out.append(f"- `do: {do}` ({writes}): {blurb}")
        else:
            for part in module.PARTS:
                out.append(f"- `{part.name}` ({'writes' if part.writes else 'reads'}): "
                           f"{part.does.split('. ')[0].rstrip('.')}")
        out.append("")
    out += ["## Only in a turn that the factory begins (`roles/tools/tell_nothing.py`)", "",
            f"- `tell_nothing` (reads): {silence([]).does.rstrip('.')}", "",
            "## What is done at once, and what is shown first (`roles/door.py`)", ""]
    for when in ("at once", "shown"):
        kinds = ", ".join(f"`{k}`" for k, row in KINDS.items() if row.when == when)
        out.append(f"- **{when}**: {kinds}")
    out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    Path(__file__).resolve().parents[3].joinpath("docs", "TOOLS.md").write_text(
        page(), encoding="utf-8")
