"""The builder has the product's material, READ ONLY, beside the code (1).

WHAT HAPPENED (several cards of one product, over three days). Cards whose work is a design
document, an analysis or a mapping ended "the agent finished its pass and changed nothing", again
and again. Each card said where it came from — `Executes REQ-0011 in <context repository> —
requirements/0011-….md @ <commit>` — and the material it relied on lived in the product's context
repository. The builder's workspace held only the code repository, so the card could not be done.

What the theme pins, in the order it is built (each item comes with the change that builds it, and
its tests with it):

  1. a card's Source section is read back as the writer writes it: the requirement, the context
     repository, the path and the commit it pins;
  2. a run of a project with a context repository lends it to the builder at its head, with the
     requirement read at the commit the card pins (amended 2026-12-11); a pin the repository
     does not hold is said and the requirement read at the head;
  3. what is lent carries no `.git`, lies outside the code repository's tree, and a write to it
     fails; nothing of it is committed or pushed, and it is gone when the run ends;
  4. the brief names where it is and carries the requirement's text inline, inside a data fence —
     the path alone when the text is too long;
  5. a context repository that cannot be read, or a box that cannot lend it, is said in the run's
     log, in the journal and in the brief — never silently;
  6. the container box mounts it read only, outside `/workspace`, and answers its mount;
  7. readiness counts material that lives in the context repository as within the builder's
     reach, at the start, in the Tech Lead's view of the queue and when a card is written;
  8. the harness's own permissions let every pass that is told about the folder open it, and the
     folder is never made a place the harness loads anything from.
"""

from __future__ import annotations

import logging
import os
import pathlib
import subprocess

import pytest

from beeverforge import namespace
from beeverforge.runtime import product_material as pm
from beeverforge.runtime.repo_cache import RepoCache
from tests import the_git_bed
from tests.a_product_with_its_context import (
    DOCS_REPO,
    REQUIREMENT_AT_THE_PIN,
    REQUIREMENT_PATH,
    REWRITTEN,
    a_card,
    a_context_repository,
    a_project,
    the_forge_serves,
)

#: The worker's repository bed (`tests/the_git_bed.py`), this module's fixture as well.
git_bed = the_git_bed.git_bed

ROOT = pathlib.Path(__file__).resolve().parent.parent
AS_ROOT = os.geteuid() == 0


@pytest.fixture
def context(git_bed, tmp_path, monkeypatch):
    ctx = a_context_repository(git_bed, tmp_path / "context")
    the_forge_serves(monkeypatch, ctx.path)
    return ctx


@pytest.fixture
def cache(tmp_path):
    return RepoCache(root=tmp_path / "cache")


# ── 1. the card's Source section ─────────────────────────────────────────────────────────────────

def test_a_cards_source_names_its_requirement_its_repository_its_path_and_its_commit():
    card = a_card(pin="0123456789abcdef0123456789abcdef01234567")
    source = pm.card_source(card.raw)
    assert source == pm.CardSource(requirement=11, docs_repo=DOCS_REPO, path=REQUIREMENT_PATH,
                                   commit="0123456789ab")


def test_a_source_with_a_link_and_no_pin_is_read_too():
    raw = ("## Source\n\nExecutes **REQ-0003** in [acme/ctx](https://forge.example/acme/ctx) — "
           "`requirements/0003-x.md`.\n")
    assert pm.card_source(raw) == pm.CardSource(requirement=3, docs_repo="acme/ctx",
                                                path="requirements/0003-x.md", commit="")


def test_a_source_quoted_from_another_card_is_not_this_cards():
    # quoted exactly as the writer writes a Source line, so the reader would take it if it read
    # the first one
    quoted = ("Finish what the card that said Executes **REQ-0003** in `acme/ctx` — "
              "`requirements/0003-old.md` @ `ab12cd34ef56`. began.")
    assert pm.card_source(quoted) == pm.CardSource(requirement=3, docs_repo="acme/ctx",
                                                   path="requirements/0003-old.md",
                                                   commit="ab12cd34ef56")
    source = pm.card_source(a_card(pin="0123456789abcdef", objective=quoted).raw)

    assert source == pm.CardSource(requirement=11, docs_repo=DOCS_REPO, path=REQUIREMENT_PATH,
                                   commit="0123456789ab")


def test_a_card_that_cites_no_requirement_has_no_source():
    assert pm.card_source("## Objective\n\nFix the totals.\n") is None


# ── 2. the requirement, read from a tree ─────────────────────────────────────────────────────────

def _material(path: str = "") -> pm.ProductMaterial:
    return pm.ProductMaterial(docs_repo=DOCS_REPO, requirement_path=path)


def _tree(tmp_path, files: dict[str, str]) -> pathlib.Path:
    root = tmp_path / "lent"
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def test_the_requirement_is_read_at_the_path_the_card_names(tmp_path):
    # a file of the same number where requirements live, which sorts first: read only by number
    root = _tree(tmp_path, {REQUIREMENT_PATH: "the rules, mapped",
                            "requirements/0011-an-earlier-draft.md": "older"})
    material = _material(REQUIREMENT_PATH)

    pm._read_requirement(material, root, 11)

    assert (material.requirement_found, material.requirement_path, material.requirement_text,
            material.requirement_chars) == (True, REQUIREMENT_PATH, "the rules, mapped", 17)


def test_a_path_the_tree_lacks_is_found_by_the_requirements_number(tmp_path):
    root = _tree(tmp_path, {"requirements/0011-renamed.md": "the rules, mapped"})
    material = _material("requirements/0011-the-old-name.md")

    pm._read_requirement(material, root, 11)

    assert (material.requirement_found, material.requirement_path) == (
        True, "requirements/0011-renamed.md")


def test_a_requirement_nowhere_in_the_tree_is_not_found(tmp_path):
    root = _tree(tmp_path, {"requirements/0012-another.md": "another"})
    material = _material(REQUIREMENT_PATH)

    pm._read_requirement(material, root, 11)

    assert (material.requirement_found, material.requirement_text, material.requirement_chars) == (
        False, "", 0)


def test_a_requirement_too_long_to_carry_inline_is_counted_whole_and_kept_out(tmp_path):
    long = "x" * (pm.REQUIREMENT_INLINE_MAX + 1)
    root = _tree(tmp_path, {REQUIREMENT_PATH: long})
    material = _material(REQUIREMENT_PATH)

    pm._read_requirement(material, root, 11)

    assert (material.requirement_found, material.requirement_text, material.requirement_chars) == (
        True, "", pm.REQUIREMENT_INLINE_MAX + 1)


def test_a_name_that_leaves_the_tree_is_never_read(tmp_path):
    secret = tmp_path / "secret.md"
    secret.write_text("a file outside what was lent")
    root = _tree(tmp_path, {"documents/notes.md": "notes"})
    (root / "requirements").mkdir()
    (root / "requirements" / "0011-linked.md").symlink_to(secret)
    material = _material("../secret.md")

    pm._read_requirement(material, root, 11)

    assert (material.requirement_found, material.requirement_text) == (False, "")


# ── 2 and 3. what is lent ────────────────────────────────────────────────────────────────────────

def test_the_product_is_lent_at_its_head_and_the_requirement_at_the_cards_pin(context, cache,
                                                                              tmp_path):
    """AMENDED 2026-12-11: the pin fixes the requirement, not the library. The tree is the
    head as the run starts; the requirement the brief carries is the one the card pins."""
    material = pm.lend(a_project(tmp_path), a_card(pin=context.pin), cache=cache)
    try:
        assert material.unread == "" and material.host_dir is not None
        assert material.commit == context.head and material.at_the_pin
        lent = (material.host_dir / REQUIREMENT_PATH).read_text()
        assert REWRITTEN in lent, "the tree lent is the head's"
        assert material.requirement == "REQ-0011" and material.requirement_found
        assert material.requirement_text == REQUIREMENT_AT_THE_PIN
        assert material.requirement_moved
        assert (material.host_dir / "documents" / "decision-package.md").is_file()
    finally:
        pm.give_back(material)


def _with_peoples_words(context):
    """The context repository with what people SAID in it — a private conversation, the room's, and
    the distillation of one — committed on top."""
    repo = context.path
    for rel, text in (("conversations/direct/ab12cd34/2026-01.md", "what one person told the role"),
                      ("conversations/room/90ae/2026-01.md", "what the room said"),
                      (".distilled/room/90ae/gist.md", "the gist of what the room said")):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text + "\n")
    run = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
           "-c", "commit.gpgSign=false"]
    subprocess.run([*run, "add", "-A"], check=True, capture_output=True)
    subprocess.run([*run, "commit", "-qm", "what people said"], check=True, capture_output=True)


def test_what_people_said_to_the_role_is_never_lent_to_the_builder(context, cache, tmp_path):
    """THE PRODUCT'S DOCUMENTS ARE LENT; WHAT PEOPLE SAID IS NOT. A context repository also keeps
    the conversations people had with the product owner role — each person's own, and the room's —
    and their distillations. Those are people's words, held in confidence: a builder that could
    open them could quote one person's private conversation in a pull request."""
    _with_peoples_words(context)
    material = pm.lend(a_project(tmp_path), a_card(), cache=cache)      # no pin: the head
    try:
        assert material.unread == "" and material.host_dir is not None
        lent = sorted(p.relative_to(material.host_dir).as_posix()
                      for p in material.host_dir.rglob("*") if p.is_file())
        assert (material.host_dir / REQUIREMENT_PATH).is_file(), lent
        assert not [p for p in lent if p.startswith(("conversations/", ".distilled/"))], lent
        assert not (material.host_dir / "conversations").exists()
        assert not (material.host_dir / ".distilled").exists()
    finally:
        pm.give_back(material)


def _one_more_commit(context, files: dict[str, str | None], said: str) -> str:
    """`files` written on top of the context repository (None: removed), committed; the commit BEFORE
    it, which a card can pin."""
    repo = context.path
    run = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
           "-c", "commit.gpgSign=false"]
    before = subprocess.run([*run, "rev-parse", "HEAD"], check=True, capture_output=True,
                            text=True).stdout.strip()
    for rel, text in files.items():
        if text is None:
            (repo / rel).unlink()
            continue
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    subprocess.run([*run, "add", "-A"], check=True, capture_output=True)
    subprocess.run([*run, "commit", "-qm", said], check=True, capture_output=True)
    return before


@pytest.mark.parametrize("spelled", [
    "conversations/direct/ab12cd34/2026-01.md", "./conversations/direct/ab12cd34/2026-01.md",
    "requirements/../conversations/direct/ab12cd34/2026-01.md",
    "conversations\\direct\\ab12cd34\\2026-01.md", "Conversations/direct/ab12cd34/2026-01.md",
    "conversations/direct/ab12cd34", "conversations", ".distilled/room/90ae/gist.md"])
def test_a_card_that_names_a_conversation_as_its_source_is_never_handed_it(context, cache, tmp_path,
                                                                          spelled):
    """A card's text is data. The export leaves people's words out of the tree; the commit a card pins
    is another road to the same files, closed to every spelling of them, a folder's list included."""
    _with_peoples_words(context)
    pin = _one_more_commit(context, {"documents/later.md": "later\n"}, "so the pin is not the head")

    material = pm.lend(a_project(tmp_path), a_card(pin=pin, cites=None, requirement_path=spelled),
                       cache=cache)

    try:
        handed = material.for_the_brief()
        assert handed.requirement_text == "" and not handed.requirement_found, handed
        assert "not the product's material" in material.note, material.note
        assert handed.requirement_at_the_pin == ""
        assert pm._text_at(context.path, pin, spelled) is None
        assert pm._text_at(context.path, pin, f"./{REQUIREMENT_PATH}"), "a plain path is still read"
    finally:
        pm.give_back(material)


def test_a_requirement_renamed_since_the_pin_is_read_at_the_pin_and_no_record_stands_for_it(
        context, cache, tmp_path):
    """The product declares itself and numbers its design records as it numbers its requirements.
    The file the card names is gone from the head; the pin still holds it, and that text is the
    authority — never the head's, nor the record of the same number."""
    at_the_pin = (context.path / REQUIREMENT_PATH).read_text()
    pin = _one_more_commit(context, {
        REQUIREMENT_PATH: None, "requirements/0011-renamed.md": "# Reworded and renamed\n",
        "design-records/0011-a-record.md": "# A design record\n",
        f"{namespace.DIR}/product.yaml": "product: shop\nsources: [acme/shop]\n"}, "renamed")

    pinned = pm.lend(a_project(tmp_path), a_card(pin=pin), cache=cache)
    unpinned = pm.lend(a_project(tmp_path), a_card(), cache=cache)

    try:
        assert pinned.unread == "" and pinned.requirement_text == at_the_pin
        assert pinned.at_the_pin and pinned.requirement_moved
        assert unpinned.requirement_path == "requirements/0011-renamed.md"
        assert "Reworded" in unpinned.requirement_text
    finally:
        pm.give_back(pinned)
        pm.give_back(unpinned)


@pytest.mark.parametrize("breaks", ["the checkout", "the work directory", "the archive",
                                    "the sealing"])
def test_a_context_repository_that_cannot_be_lent_is_said_and_leaves_nothing_behind(
        context, cache, tmp_path, monkeypatch, caplog, breaks):
    """`lend` raises nothing: whatever stopped it is the material's `unread` and a line of the log, and
    no half-written export stays on the worker's disk."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(work))
    if breaks == "the checkout":
        monkeypatch.setattr(RepoCache, "sync", lambda self, *a, **kw: None)
    elif breaks == "the work directory":
        (tmp_path / "a-file").write_text("not a folder")
        monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "a-file"))
    elif breaks == "the archive":
        # git archive itself exits non-zero, after the directory was made under `work`
        monkeypatch.setattr(pm, "_tree_to_lend", lambda served: "0" * 40)
    else:
        def stops(root):
            raise ValueError("a failure nobody listed")
        monkeypatch.setattr(pm, "_seal", stops)

    with caplog.at_level(logging.WARNING):
        material = pm.lend(a_project(tmp_path), a_card(pin=context.pin), cache=cache)

    assert material.host_dir is None and material.unread
    assert "BEEVERFORGE_PRODUCT_MATERIAL_UNREAD" in caplog.text
    assert list(work.iterdir()) == [], "an export was left behind"
    if breaks in ("the archive", "the sealing"):
        assert "could not be exported" in material.unread, material.unread


def test_a_card_that_pins_nothing_is_lent_the_head(context, cache, tmp_path):
    material = pm.lend(a_project(tmp_path), a_card(pin=""), cache=cache)
    try:
        assert material.commit == context.head and not material.at_the_pin
        assert REWRITTEN in (material.host_dir / REQUIREMENT_PATH).read_text()
    finally:
        pm.give_back(material)


def test_a_pin_the_repository_does_not_hold_is_said_and_the_head_lent(context, cache, tmp_path,
                                                                     caplog):
    caplog.set_level(logging.WARNING, logger="beeverforge.product_material")
    material = pm.lend(a_project(tmp_path), a_card(pin="deadbeefdeadbeef"), cache=cache)
    try:
        assert material.commit == context.head and not material.at_the_pin
        assert "deadbeefdead" in material.note and "head" in material.note
        assert "BEEVERFORGE_PRODUCT_MATERIAL_UNPINNED" in caplog.text
    finally:
        pm.give_back(material)


def test_what_is_lent_has_no_git_and_a_write_to_it_fails_and_it_is_given_back(context, cache,
                                                                              tmp_path):
    material = pm.lend(a_project(tmp_path), a_card(pin=context.pin), cache=cache)
    lent = material.host_dir
    try:
        assert lent.name.startswith(pm.PREFIX)
        assert not (lent / ".git").exists(), "the export carries no credential and no history"
        assert not os.access(lent / REQUIREMENT_PATH, os.W_OK) or AS_ROOT
        if not AS_ROOT:
            with pytest.raises(PermissionError):
                (lent / REQUIREMENT_PATH).write_text("rewritten by the builder")
            with pytest.raises(PermissionError):
                (lent / "planted.md").write_text("added by the builder")
    finally:
        pm.give_back(material)
    assert not lent.exists() and material.host_dir is None
    pm.give_back(material)  # idempotent


def test_a_file_past_the_bound_is_left_out_and_named(context, cache, tmp_path, monkeypatch,
                                                     caplog):
    caplog.set_level(logging.WARNING, logger="beeverforge.product_material")
    monkeypatch.setattr(pm, "FILE_MAX_BYTES", 150)
    material = pm.lend(a_project(tmp_path), a_card(pin=context.pin), cache=cache)
    try:
        assert material.left_out_count >= 1 and REQUIREMENT_PATH in material.left_out
        assert not (material.host_dir / REQUIREMENT_PATH).exists()
        assert "were left out by the bounds" in caplog.text, caplog.text
        assert "BEEVERFORGE_PRODUCT_MATERIAL_BOUNDED project=" in caplog.text
    finally:
        pm.give_back(material)


def test_a_pinned_requirement_past_the_bound_is_neither_carried_nor_written(context, cache,
                                                                             tmp_path, monkeypatch):
    """The commit a card pins is another road to a file: the bound of one lent file holds there
    too, in memory and on disk."""
    monkeypatch.setattr(pm, "FILE_MAX_BYTES", 150)
    monkeypatch.setattr(pm, "REQUIREMENT_INLINE_MAX", 100)
    material = pm.lend(a_project(tmp_path), a_card(pin=context.pin), cache=cache)
    try:
        assert material.unread == "" and not material.at_the_pin
        assert material.requirement_text == "" and material.requirement_at_the_pin == ""
        assert "past the bound" in material.note, material.note
        assert not (material.host_dir / pm.AT_THE_PIN).exists()
        assert pm._text_at(context.path, context.pin, REQUIREMENT_PATH) is None
    finally:
        pm.give_back(material)


def test_a_moved_requirement_too_long_to_inline_is_lent_at_the_pin_beside_the_tree(
        context, cache, tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "REQUIREMENT_INLINE_MAX", 10)
    material = pm.lend(a_project(tmp_path), a_card(pin=context.pin), cache=cache)
    try:
        assert material.at_the_pin and material.requirement_moved
        assert material.requirement_text == ""
        assert material.requirement_at_the_pin == f"{pm.AT_THE_PIN}/{REQUIREMENT_PATH}"
        copy = material.host_dir / material.requirement_at_the_pin
        assert copy.read_text() == REQUIREMENT_AT_THE_PIN
        assert not os.access(copy, os.W_OK) or AS_ROOT, "the copy is sealed with the tree"
    finally:
        pm.give_back(material)


def test_a_pin_that_does_not_hold_the_named_path_is_said(context, cache, tmp_path):
    card = a_card(pin=context.pin, requirement_path="requirements/0099-never-written.md",
                  cites=None)
    material = pm.lend(a_project(tmp_path), card, cache=cache)
    try:
        assert not material.at_the_pin and material.requirement_text == ""
        assert "does not hold `requirements/0099-never-written.md`" in material.note
    finally:
        pm.give_back(material)


def test_a_project_without_a_context_repository_is_lent_nothing_and_nothing_is_asked(tmp_path):
    class _Untouchable:
        def sync(self, *args, **kwargs):
            raise AssertionError("the repository cache was asked for a project with none")

    assert pm.lend(a_project(tmp_path, docs_repo=""), a_card(), cache=_Untouchable()) is None


def test_give_back_never_deletes_a_directory_it_did_not_lend(tmp_path, caplog):
    caplog.set_level(logging.ERROR, logger="beeverforge.product_material")
    other = tmp_path / "somebody-elses"
    other.mkdir()
    (other / "kept.md").write_text("kept\n")

    pm.give_back(pm.ProductMaterial(docs_repo=DOCS_REPO, host_dir=other))

    assert (other / "kept.md").is_file()
    assert "BEEVERFORGE_PRODUCT_MATERIAL_NOT_REMOVED" in caplog.text


@pytest.mark.parametrize("bound", ["FILES_MAX", "TOTAL_MAX_BYTES"])
def test_the_count_and_the_total_bound_what_is_lent(context, cache, tmp_path, monkeypatch, bound):
    monkeypatch.setattr(pm, bound, 1 if bound == "FILES_MAX" else 200)
    material = pm.lend(a_project(tmp_path), a_card(), cache=cache)
    try:
        lent = [p for p in material.host_dir.rglob("*") if p.is_file()]
        assert material.left_out_count >= 1 and material.left_out
        if bound == "FILES_MAX":
            assert len(lent) == 1, lent
        else:
            assert sum(p.stat().st_size for p in lent) <= 200
    finally:
        pm.give_back(material)


# ── 6. the boxes ─────────────────────────────────────────────────────────────────────────────────

class _Daemon:
    """Records argv; every docker call succeeds."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, args, timeout=None, env=None):
        self.calls.append(list(args))
        if args[:2] == ["docker", "inspect"]:
            return 1, "No such object"
        return 0, ""

    def run_cmd(self) -> list[str]:
        return next(a for a in self.calls if a[:2] == ["docker", "run"])


@pytest.fixture
def daemon(monkeypatch):
    import beeverforge.adapters.sandbox.container as mod

    d = _Daemon()
    monkeypatch.setattr(mod, "_host", d)
    return d


def test_a_container_mounts_what_it_is_lent_READ_ONLY_outside_the_workspace(daemon, tmp_path):
    from beeverforge.adapters.sandbox.container import PRODUCT_MOUNT, ContainerSandbox

    box = ContainerSandbox(image="img", project="shop")
    assert box.lend_read_only(tmp_path) == PRODUCT_MOUNT
    box.prepare(repo_path=ROOT, base_branch="main", branch="beeverforge/21")
    cmd = daemon.run_cmd()
    assert f"{tmp_path}:{PRODUCT_MOUNT}:ro" in cmd, cmd
    assert f"{tmp_path}:{PRODUCT_MOUNT}" not in cmd, "read only is the claim"
    assert not PRODUCT_MOUNT.startswith("/workspace"), "the job commits /workspace with git add -A"


def test_a_container_that_was_lent_nothing_mounts_nothing(daemon):
    from beeverforge.adapters.sandbox.container import PRODUCT_MOUNT, ContainerSandbox

    ContainerSandbox(image="img", project="shop").prepare(
        repo_path=ROOT, base_branch="main", branch="beeverforge/21")
    assert not any(PRODUCT_MOUNT in part for part in daemon.run_cmd())


def test_a_container_already_running_cannot_be_lent_anything(daemon, tmp_path):
    from beeverforge.adapters.sandbox.container import ContainerSandbox

    box = ContainerSandbox(image="img", project="shop")
    box.prepare(repo_path=ROOT, base_branch="main", branch="beeverforge/21")
    assert box.lend_read_only(tmp_path) is None


def test_the_worktree_box_opens_it_where_it_is(tmp_path):
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

    assert WorktreeSandbox(root=tmp_path / "wt").lend_read_only(tmp_path) == str(
        tmp_path.resolve())


# ── 8. the harness's own permissions let the pass open what it was lent ──────────────────────────

@pytest.mark.parametrize("role, tools", [
    ("the planner", ["Read", "Grep", "Glob"]),
    ("the builder", ["Read", "Edit", "Write", "Bash", "Grep", "Glob"]),
])
def test_the_claude_harness_may_read_a_folder_outside_its_working_directory(role, tools):
    """THE LENT FOLDER IS OUTSIDE THE HARNESS'S WORKING DIRECTORY in both boxes: a host path beside
    the worktrees, `/opt/beeverforge-product` beside `/workspace`. A headless run has nobody to
    approve a read there, so the read must be allowed by the command line itself.

    MEASURED (Claude Code 2.1.345, 2026-12-10) with the argv this adapter builds, from a working
    directory beside a folder sealed as the lender seals it (files 0o440, folders 0o550): Read,
    Glob and Grep of the folder answered, with no permission denial, for the planner's tools and
    for the builder's. What allows it is the read tools named WHOLE in `--allowedTools`: a rule
    with no path is a rule for every path.

    AND NEVER `--add-dir`: a directory added that way is also one the harness loads skills from
    (`.claude/skills`), and the product's documents are data somebody wrote, never instructions."""
    from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter

    argv = ClaudeCodeAdapter()._cli("p", harness="claude", tools=tools, model="m")

    allowed = argv.split("--allowedTools", 1)[1].split()[0].strip("'\"").split(",")
    for reads in ("Read", "Grep", "Glob"):
        assert reads in allowed, f"{role} cannot open the product's documents with {reads}"
    assert not any("(" in rule for rule in allowed), (
        "a rule narrowed to a path no longer covers the lent folder")
    assert "--add-dir" not in argv
    assert "--permission-mode acceptEdits" in argv, (
        "another mode reads the allow rules differently: measure the read again before changing it")
