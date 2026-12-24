"""One product of three repositories on one machine, over the local rows and real git: what a test
about a card of ANOTHER repository of the product stands on.

`books` is the project whose board holds the cards and whose own repository is `books`; `books-api`
and `books-lib` are the product's others, each registered where its code is — in directories whose
names do not spell the repositories, because a path is wherever a person put it. The context
repository lists the three in `sources:`. Everything a job reads is real: `board.db`, the registry,
the repositories, the context repository's checkout."""

from __future__ import annotations

import asyncio
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from beeverforge import namespace
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from tests import the_git_bed

OWN, API, LIB = "books", "books-api", "books-lib"
CONTEXT = "books-context"

#: Where each repository's code is: never a place its name could be read from.
_WHERE = {OWN: "work/books", API: "elsewhere/backend", LIB: "elsewhere/shared-code"}

MANIFEST = "version: 1\nbase_branch: main\npreflight:\n  enabled: true\n  code_check: true\n"

#: A card whose text alone the start check accepts.
BODY = ("## Objective\n\nList the books.\n\n## Acceptance criteria\n\n"
        "- the list answers every book\n")


def git(where, *args) -> str:
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0, f"git {' '.join(args)} in {where}: {done.stderr}"
    return done.stdout.strip()


def _repository(bed: the_git_bed.Bed, where: Path, files: dict[str, str]) -> Path:
    the_git_bed.a_repository_with_files(bed, where, files)
    git(where, "config", "user.email", "person@example.invalid")
    git(where, "config", "user.name", "A Person")
    return where


def commit(where: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        (where / name).parent.mkdir(parents=True, exist_ok=True)
        (where / name).write_text(text, encoding="utf-8")
    git(where, "add", "-A")
    git(where, "commit", "-qm", message)
    return git(where, "rev-parse", "HEAD")


@dataclass
class Shelf:
    """The product, its repositories and its board."""

    root: Path
    paths: dict[str, Path] = field(default_factory=dict)

    @property
    def project(self) -> Project:
        return self.registered(OWN)

    def registered(self, name: str) -> Project:
        from beeverforge.registry import ProjectRegistry

        return ProjectRegistry().get(name)

    def tracker(self, name: str = OWN):
        from beeverforge.adapters.tracker.registry import build_tracker

        return build_tracker(self.registered(name))

    def board(self, name: str = OWN):
        from beeverforge.adapters.board import build_board

        return build_board(self.registered(name))

    def card(self, title: str, *, belongs_to: str = "", column: str = "backlog", body: str = BODY,
             name: str = OWN) -> str:
        """A card as a breakdown wrote it before the board recorded a card's repository: the
        repository is in its front matter and nowhere else. Its bare number."""
        fence = f'---\nbelongs_to: "{belongs_to}"\n---\n' if belongs_to else ""
        return self.tracker(name).create_ticket(title=title, body=fence + body,
                                                column=column).lstrip("#")

    def declares(self, *sources: str) -> None:
        """The product's `sources:` from now on."""
        _declare(self.paths[CONTEXT], sources)

    def queued(self) -> list[str]:
        """What the poller's scan admits now."""
        from beeverforge.runtime.temporal import activities as acts
        from beeverforge.runtime.temporal.io import ScanInput

        return asyncio.run(acts.scan_todo(ScanInput(project=OWN, board_owner="", board_number="",
                                                    pickup_status="TO-DO")))


def _declare(context: Path, sources) -> None:
    from beeverforge.product import sources as declared

    commit(context, {namespace.PRODUCT_MANIFEST: f"product: {OWN}\nsources:\n" + "".join(
        f"  - {s}\n" for s in sources)}, "the product's repositories")
    declared._DECLARED_AT.clear()


def shelf(tmp_path: Path, monkeypatch, bed: the_git_bed.Bed) -> Shelf:
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    # what this process already said on a card of this name and number, on another test's board
    from beeverforge.runtime.temporal import activities as acts

    acts._WAITS_SAID.clear()
    out = Shelf(root=tmp_path)
    for name, where in _WHERE.items():
        out.paths[name] = _repository(bed, tmp_path / where, {
            "README.md": f"the code of {name}\n", namespace.MANIFEST: MANIFEST})
        ref = ProviderRef(kind="local", repo=name)
        ProjectRegistry().add(Project(
            name=name, repo_path=str(out.paths[name]), tracker=ref, forge=ref,
            product=ProductConfig(docs_repo=CONTEXT)))
        LocalBoardSetup().create(project=ProjectRegistry().get(name), owner="", title=name,
                                 token=None)
    # the context repository, where the local forge keeps the ones the installation owns
    out.paths[CONTEXT] = _repository(bed, namespace.operator_path(f"context/{CONTEXT}.git"),
                                     {"README.md": "what the product promises\n"})
    out.declares(OWN, API, LIB)
    return out
