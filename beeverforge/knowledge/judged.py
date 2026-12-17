"""Whether the code map a refresh left is one its readers will be given, and if not, why — in words.

A REFRESH THAT PUBLISHED WAS COUNTED AS ONE THAT WORKED. Its readers never take a map on its word:
the builder, the gate and the product owner each give it only when `staleness.is_trustworthy` says
it matches the code they have — the files it was made from are the files there, byte for byte, and
every file it links resolves. On a deployment a refresh published, the map it left was one no
reader was given, and the round said "published" all the same; the next rounds did too, and nobody
heard until a person looked.

So at the end of a round, against its checkout, the refresh reads what is live after the publish
and asks the readers' own question. A map they will not be given is a failure of the round, with
its cause said the way a person can act on it: which files moved since it was made, which links do
not resolve, an older generator, a map over the ceiling its readers read to and by how much, or no
map at all. It then goes the way any failed refresh goes — tried again, and the operators told once
every try is spent (`KnowledgeRefreshWorkflow`).
"""

from __future__ import annotations

from pathlib import Path

from beeverforge.knowledge.bundle import MODULES_FILE, BundleOverCeiling, read_bundle_dir
from beeverforge.knowledge.generator import canonical_source_files
from beeverforge.knowledge.staleness import generator_is_older, is_trustworthy, orphan_links

#: How many files of one kind a sentence names before it says how many more.
NAMED = 5


def why_not_served(bundle_dir: Path | None, checkout: Path, *,
                   over: BundleOverCeiling | None = None) -> str:
    """"" when the map at `bundle_dir` is one its readers will be given against the code at
    `checkout`; otherwise why not, in one sentence. `over`: this round's map of the tree was
    refused by the ceiling, which is said first."""
    said = []
    if over is not None:
        said.append(f"the map of this tree is {over.over:,} bytes over the ceiling its readers "
                    f"read to, so it was not published")
    bundle = read_bundle_dir(Path(bundle_dir)) if bundle_dir is not None else None
    if bundle is None:
        there = bundle_dir is not None and (Path(bundle_dir) / MODULES_FILE).is_file()
        said.append("the map that is live cannot be read" if there
                    else "no map is published for it")
        return "; ".join(said)
    if is_trustworthy(bundle, checkout):
        return ""
    said.append(f"the map that is live does not match the code it was refreshed from: "
                f"{_drift(bundle, Path(checkout))}")
    return "; ".join(said)


def _drift(bundle, checkout: Path) -> str:
    """What moved between the map and the code, as a reader would find it."""
    parts = []
    if generator_is_older(bundle.manifest):
        parts.append(f"it was made by an older generator ({bundle.manifest.generator_version})")
    try:
        tracked = {c.file: c.sha256 for c in bundle.manifest.checksums}
        current = {p.as_posix() for p in canonical_source_files(checkout)}
        changed = sorted(f for f in tracked.keys() & current if _sha(checkout / f) != tracked[f])
        added, gone = sorted(current - tracked.keys()), sorted(tracked.keys() - current)
        orphans = orphan_links(bundle, checkout)
    except OSError as exc:
        return f"the code could not be read to say what moved ({exc})"
    moved = [f"{len(names)} {what} ({_named(names)})" for what, names in (
        ("changed", changed), ("added", added), ("gone", gone)) if names]
    if moved:
        noun = "file" if len(changed or added or gone) == 1 else "files"
        moved[0] = moved[0].replace(" ", f" {noun} ", 1)
        parts.append("since it was made, " + ", ".join(moved))
    if orphans:
        parts.append(f"links that do not resolve: {_named(orphans)}")
    return "; ".join(parts) or "it could not be checked against the code"


def _sha(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _named(names: list[str]) -> str:
    shown = ", ".join(f"`{n}`" for n in names[:NAMED])
    return shown + (f" and {len(names) - NAMED} more" if len(names) > NAMED else "")


__all__ = ["why_not_served"]
