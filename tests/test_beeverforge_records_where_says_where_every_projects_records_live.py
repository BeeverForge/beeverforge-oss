"""`beeverforge records where` — where each registered project's design records live, read only.

Design records belong in the product's context repository. `records move <project>` takes an
existing project's there, one project at a time, and an operator with a dozen projects had no way
to see which still hold theirs in the code repository. This lists them all, writes nothing, and
for each project that still holds records in its code repository prints the dry run to read.

What is held, with real repositories behind the forge's clone URLs, and the registry as the
command reads it:

- a project whose manifest says `docs.records: context`: IN THE CONTEXT REPOSITORY, how many;
- a project whose manifest declares records in its code repository: IN THE CODE REPOSITORY, how
  many, and the `records move <project>` dry-run command to run — never `--apply`;
- a project whose manifest declares none: NONE;
- a project that could not be read — the code repository does not clone, the manifest does not
  load, the context repository does not clone — is said as that, NEVER as "none";
- a project with records in its code repository and no context repository has nothing to move, and
  the line says so instead of printing a command that refuses;
- nothing is written anywhere: no commit, no card, no branch;
- a project whose records are in BOTH repositories — moved, with the card that takes them out of
  the code not yet delivered — is HALF DONE, named with that card, and no move command is printed
  for it. THE CHECK (a sandbox project, 2026-12-13): after `records move --apply` this said "in the
  code repository (46 records)" and printed the dry run of the move that had just been made.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests import the_git_bed
from tests.the_git_bed import a_served_tree

git_bed = the_git_bed.git_bed

IN_CODE = ("version: 1\nbase_branch: main\ndocs:\n  constraints: docs/adr/**\n"
            "validate:\n  test: \"true\"\n")
IN_CONTEXT = "version: 1\nbase_branch: main\ndocs:\n  records: context\nvalidate:\n  test: \"true\"\n"
NO_RECORDS = "version: 1\nbase_branch: main\nvalidate:\n  test: \"true\"\n"
PRODUCT = "product: {name}\nsources:\n  - acme/{name}\n"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


def _served(bed, root: Path, slug: str, files: dict[str, str], *, bare: bool = False) -> Path:
    name = slug.replace("/", "--")
    src = root / f"{name}-src"
    for rel, text in files.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text, encoding="utf-8")
    if bare:
        return the_git_bed.a_bare_origin(bed, src, root / f"{name}.git")
    return a_served_tree(bed, src, root / f"{name}.git")


def _records(folder: str, *names: str) -> dict[str, str]:
    return {f"{folder}/{n}": f"# {n}\n" for n in names}


@pytest.fixture
def factory(tmp_path, monkeypatch, git_bed):
    """A registry of projects registered by URL, each repository a real served one."""
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    from beeverforge.adapters.forge import registry as forge_registry
    from beeverforge.cli import app
    from beeverforge.registry import ProjectRegistry

    remotes: dict[str, Path] = {}
    monkeypatch.setattr(
        forge_registry, "clone_url_for",
        lambda project, repo="", **kw: str(remotes.get(repo, tmp_path / "nowhere.git")))
    monkeypatch.setattr(forge_registry, "build_forge", lambda *a, **kw: pytest.fail(
        "`records where` reads; it asked the forge for something that is not a clone"))

    def add(name: str, *, manifest: str | None, code: dict[str, str] | None = None,
            context: dict[str, str] | None = None, serve_code: bool = True) -> None:
        if serve_code:
            files = {**(code or {})}
            if manifest is not None:
                files[".beeverforge/project.yaml"] = manifest
            remotes[f"acme/{name}"] = _served(git_bed, tmp_path / "forge", f"acme/{name}", files)
        out = CliRunner().invoke(app, ["project", "add", name,
                                       f"https://github.com/acme/{name}.git"])
        assert out.exit_code == 0, out.output
        if context is not None:
            remotes[f"acme/{name}-docs"] = _served(
                git_bed, tmp_path / "forge", f"acme/{name}-docs",
                {".beeverforge/product.yaml": PRODUCT.format(name=name), **context}, bare=True)
            ProjectRegistry().set_docs_repo(name, f"acme/{name}-docs")

    def where(*args: str):
        return CliRunner().invoke(app, ["records", "where", *args])

    return add, where, remotes


def _line(output: str, name: str) -> str:
    found = [ln for ln in output.splitlines() if ln.lstrip().startswith(name)]
    assert len(found) == 1, (name, output)
    return found[0]


def test_a_project_whose_records_moved_is_said_to_keep_them_in_the_context_repository(factory):
    add, where, _ = factory
    add("moved", manifest=IN_CONTEXT, context=_records("design-records", "0001-a.md", "0002-b.md",
                                                       "README.md"))

    out = where()

    assert out.exit_code == 0, out.output
    said = _line(out.output, "moved")
    assert "context repository" in said and "2 records" in said, said
    assert "records move" not in out.output


def test_a_project_that_still_holds_records_in_its_code_is_counted_and_its_dry_run_printed(factory):
    add, where, _ = factory
    add("held", manifest=IN_CODE, context={},
        code=_records("docs/adr", "0001-a.md", "0002-b.md", "0003-c.md", "README.md"))

    out = where()

    said = _line(out.output, "held")
    assert "code repository" in said and "3 records" in said, said
    assert "beeverforge records move held" in out.output
    assert "--apply" not in out.output, "a read-only listing printed a command that writes"


def test_a_project_that_declares_no_records_is_said_to_have_none(factory):
    add, where, _ = factory
    add("bare", manifest=NO_RECORDS, context={})

    said = _line(where().output, "bare")

    assert "none" in said and "could not" not in said, said


def test_a_declared_folder_with_no_record_in_it_is_none_not_the_code_repository(factory):
    add, where, _ = factory
    add("empty", manifest=IN_CODE, context={}, code={"docs/adr/README.md": "# the index\n"})

    out = where()

    assert "none" in _line(out.output, "empty") and "records move empty" not in out.output


def test_a_code_repository_that_does_not_clone_is_could_not_be_read_never_none(factory):
    add, where, _ = factory
    add("lost", manifest=IN_CODE, context={}, serve_code=False)

    out = where()

    said = _line(out.output, "lost")
    assert "could not be read" in said and "none" not in said, said
    assert out.exit_code != 0, "an unreadable project must not read as a clean listing"


def test_a_manifest_that_does_not_load_is_could_not_be_read_never_none(factory):
    add, where, _ = factory
    add("broken", manifest="version: 1\ndocs: [this, is, not, a, mapping]\n", context={})

    said = _line(where().output, "broken")

    assert "could not be read" in said and "manifest" in said and "none" not in said, said


def test_a_repository_with_no_manifest_is_could_not_be_read_never_none(factory):
    add, where, _ = factory
    add("nomanifest", manifest=None, context={}, code={"README.md": "# code\n"})

    said = _line(where().output, "nomanifest")

    assert "could not be read" in said and "none" not in said, said


def test_a_context_repository_that_does_not_clone_is_could_not_be_read_when_it_decides(factory):
    add, where, remotes = factory
    add("nodocs", manifest=IN_CONTEXT, context={})
    remotes.pop("acme/nodocs-docs")

    said = _line(where().output, "nodocs")

    assert "context repository" in said, said
    assert "could not" in said, "the count of a repository nobody could read was said as 0"


def test_records_in_the_code_of_a_project_with_no_context_repository_say_there_is_nothing_to_move(
        factory):
    add, where, _ = factory
    add("alone", manifest=IN_CODE, context=None, code=_records("docs/adr", "0001-a.md"))

    out = where()

    said = _line(out.output, "alone")
    assert "code repository" in said and "1 record" in said and "no context repository" in said
    assert "records move alone" not in out.output, "a command that refuses was printed"


def test_one_project_is_listed_alone_and_an_unknown_one_is_refused(factory):
    add, where, _ = factory
    add("one", manifest=NO_RECORDS, context={})
    add("two", manifest=IN_CODE, context={}, code=_records("docs/adr", "0001-a.md"))

    out = where("one")

    assert "one" in out.output and "two" not in out.output
    assert where("ghost").exit_code != 0


def test_nothing_is_written_anywhere_by_the_listing(factory):
    add, where, remotes = factory
    add("held", manifest=IN_CODE, context={}, code=_records("docs/adr", "0001-a.md"))
    add("moved", manifest=IN_CONTEXT, context=_records("design-records", "0001-a.md"))
    heads = {k: _git(v, "rev-parse", "--all") for k, v in remotes.items()}

    out = where()

    assert out.exit_code == 0, out.output
    assert {k: _git(v, "rev-parse", "--all") for k, v in remotes.items()} == heads


def test_the_list_summarises_how_many_projects_hold_records_in_their_code(factory):
    add, where, _ = factory
    add("a", manifest=IN_CODE, context={}, code=_records("docs/adr", "0001-x.md"))
    add("b", manifest=IN_CODE, context={}, code=_records("docs/adr", "0001-x.md"))
    add("c", manifest=IN_CONTEXT, context=_records("design-records", "0001-x.md"))

    out = where()

    assert "2 of 3" in out.output, out.output


def test_a_manifest_that_says_context_wins_over_a_glob_it_still_carries(factory):
    """The conformance check reads `docs.records: context` first; so does this."""
    add, where, _ = factory
    both = "version: 1\nbase_branch: main\ndocs:\n  constraints: docs/adr/**\n  records: context\n"
    add("both", manifest=both, context=_records("design-records", "0001-a.md"),
        code=_records("docs/adr", "0001-a.md", "0002-b.md"))

    out = where()

    said = _line(out.output, "both")
    assert "context repository" in said and "1 record" in said, said
    assert "records move both" not in out.output


# ── a move half done ───────────────────────────────────────────────────────────────────────────

class _Tracker:
    """The project's tracker, asked for the card that finishes the move."""

    def __init__(self, card: str = "52", *, down: bool = False) -> None:
        self.card, self.down, self.asked = card, down, 0

    def find_ticket(self, *, title: str):
        self.asked += 1
        if self.down:
            raise OSError("the tracker did not answer")
        return self.card

    def ticket_url(self, ref: str) -> str:
        return f"https://tracker.example/{ref}"


@pytest.fixture
def half_done(factory, monkeypatch):
    """`half_done(tracker)`: a project whose three records are in both repositories, and what the
    listing printed."""
    from beeverforge.onboarding import move_records

    add, where, remotes = factory

    def run(tracker, *, why: str = ""):
        add("halved", manifest=IN_CODE, code=_records("docs/adr", "0001-a.md", "0002-b.md",
                                                      "0003-c.md"),
            context=_records("design-records", "0001-a.md", "0002-b.md", "0003-c.md"))
        monkeypatch.setattr(move_records, "_tracker_and_board",
                            lambda project: (tracker, None, why))
        return where("halved"), remotes

    return run


def test_THE_CHECK_a_project_whose_records_are_in_both_places_is_said_to_be_half_moved(half_done):
    out, _ = half_done(_Tracker())

    said = _line(out.output, "halved")
    assert out.exit_code == 0, out.output
    assert "half done" in said and "3 records" in said and "both" in said, said
    assert "52" in said and "https://tracker.example/52" in said, "the card is not named"
    assert "records move halved" not in out.output, "a command for a move already made was printed"
    assert "1 of 1" in out.output, "its code repository still holds them, and it is counted"


def test_a_half_move_with_no_card_filed_says_so(half_done):
    out, _ = half_done(_Tracker(card=""))

    said = _line(out.output, "halved")
    assert "half done" in said and "no card" in said, said
    assert "records move halved" not in out.output


@pytest.mark.parametrize("tracker", [_Tracker(down=True), None])
def test_a_half_move_whose_tracker_cannot_be_asked_says_the_card_could_not_be_read(half_done,
                                                                                   tracker):
    out, _ = half_done(tracker, why="" if tracker else "no credential")

    said = _line(out.output, "halved")
    assert "half done" in said and "could not say" in said and "no card" not in said, said


def test_a_record_the_context_holds_with_other_words_is_no_half_move(factory, monkeypatch):
    """The dry run of the move finds the conflict, and is what an operator reads next."""
    from beeverforge.onboarding import move_records

    add, where, _ = factory
    add("differs", manifest=IN_CODE, code=_records("docs/adr", "0001-a.md"),
        context={"design-records/0001-a.md": "# other words\n"})
    monkeypatch.setattr(move_records, "_tracker_and_board",
                        lambda project: pytest.fail("the tracker was asked about no half move"))

    out = where("differs")

    assert "in the code repository (1 record)" in _line(out.output, "differs")
    assert "beeverforge records move differs" in out.output


def test_records_written_after_the_move_are_still_to_move(factory, monkeypatch):
    """A record added to the code repository since: the move has something left to take."""
    add, where, _ = factory
    add("grew", manifest=IN_CODE, code=_records("docs/adr", "0001-a.md", "0002-b.md"),
        context=_records("design-records", "0001-a.md"))

    out = where("grew")

    assert "in the code repository (2 records)" in _line(out.output, "grew")
    assert "beeverforge records move grew" in out.output


def test_the_listing_of_a_half_move_writes_nothing(half_done):
    out, remotes = half_done(_Tracker())

    assert out.exit_code == 0
    assert _git(remotes["acme/halved-docs"], "rev-list", "--count", "--all").strip() == "1"
