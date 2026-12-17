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
from beeverforge.adapters.agent.base import AgentContext, ticket_brief
from beeverforge.contracts import AcceptanceCriterion, AgentRunResult, JobState, Manifest, Ticket
from beeverforge.observability import InMemoryEventSink
from beeverforge.runtime import product_material as pm
from beeverforge.runtime.repo_cache import RepoCache
from tests import the_git_bed
from tests.a_product_with_its_context import (
    DOCS_REPO,
    REQUIREMENT_AT_THE_PIN,
    REQUIREMENT_PATH,
    REWRITTEN,
    a_card,
    a_code_repository,
    a_context_repository,
    a_project,
    a_runner,
    pushed_paths,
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


def test_what_people_said_is_not_material_a_card_can_be_said_to_reach(context, cache, tmp_path):
    """The start check asks the same tree the builder is lent: a card that cites a conversation's
    file cites nothing the builder will have."""
    _with_peoples_words(context)
    reach = pm.reach_for(a_project(tmp_path), a_card(), cache=cache)
    assert reach is not None
    assert reach(REQUIREMENT_PATH)
    assert not reach("conversations/direct/ab12cd34/2026-01.md")
    assert not reach("conversations/room/90ae/2026-01.md")
    assert not reach(".distilled/room/90ae/gist.md")
    listed = pm.reach_in(context.path)
    assert listed(REQUIREMENT_PATH) and not listed("conversations/room/90ae/2026-01.md")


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


def test_a_requirement_too_long_to_inline_is_named_by_its_path(context, cache, tmp_path,
                                                               monkeypatch):
    monkeypatch.setattr(pm, "REQUIREMENT_INLINE_MAX", 50)
    material = pm.lend(a_project(tmp_path), a_card(pin=context.pin), cache=cache)
    try:
        assert material.requirement_found and material.requirement_text == ""
        assert material.requirement_chars == len(REQUIREMENT_AT_THE_PIN)
        material.in_box = "/opt/beeverforge-product"
        brief = ticket_brief(AgentContext(ticket=a_card(pin=context.pin),
                                          product=material.for_the_brief()))
        # the tree's file moved on since the pin: the pinned text is lent beside the tree (K5)
        assert f"/opt/beeverforge-product/{material.requirement_at_the_pin}" in brief
        assert "too long to inline" in brief and "Every rule of the rule catalogue" not in brief
    finally:
        pm.give_back(material)


def test_a_requirement_too_long_to_inline_that_did_not_move_is_named_by_its_path_in_the_tree(
        context, cache, tmp_path, monkeypatch):
    """A card that pins the head: the requirement in the tree IS the pinned one, and when it is too
    long to inline the brief names its path in the tree (K5 keeps the bound for both)."""
    monkeypatch.setattr(pm, "REQUIREMENT_INLINE_MAX", 50)
    material = pm.lend(a_project(tmp_path), a_card(pin=context.head), cache=cache)
    try:
        assert material.requirement_found and material.requirement_text == ""
        assert not material.requirement_moved and material.requirement_at_the_pin == ""
        material.in_box = "/opt/beeverforge-product"
        brief = ticket_brief(AgentContext(ticket=a_card(pin=context.head),
                                          product=material.for_the_brief()))
        assert f"/opt/beeverforge-product/{REQUIREMENT_PATH}" in brief
        assert "too long to inline" in brief
    finally:
        pm.give_back(material)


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


def test_a_project_without_a_context_repository_lends_nothing_and_asks_nothing(tmp_path):
    class _Explode:
        def sync(self, *a, **k):
            raise AssertionError("a project with no context repository must not clone anything")

    assert pm.lend(a_project(tmp_path, docs_repo=""), a_card(), cache=_Explode()) is None
    assert pm.reach_for(a_project(tmp_path, docs_repo=""), cache=_Explode()) is None


# ── 4. the brief ─────────────────────────────────────────────────────────────────────────────────

def test_the_brief_names_the_path_and_carries_the_requirement_inside_a_data_fence(context, cache,
                                                                                tmp_path):
    card = a_card(pin=context.pin)
    material = pm.lend(a_project(tmp_path), card, cache=cache)
    try:
        material.in_box = "/opt/beeverforge-product"
        brief = ticket_brief(AgentContext(ticket=card, product=material.for_the_brief()))
    finally:
        pm.give_back(material)
    assert "checked out READ ONLY at `/opt/beeverforge-product`" in brief
    # AMENDED 2026-12-11 (K5): the tree is the head; the requirement is the one the card pins
    assert "the head of its branch as this run started" in brief
    assert f"(`{context.pin[:12]}`)" in brief and "has moved on" in brief
    section = brief[brief.index("### The requirement this card executes — REQ-0011"):]
    opened = section.index("<<<data ")
    closed = section.index("<<<end data ")
    assert "Every rule of the rule catalogue" in section[opened:closed], (
        "the requirement's text is not inside the brief's data fence")
    assert REWRITTEN not in brief


# ── 5. what cannot be read is said ───────────────────────────────────────────────────────────────

def test_a_context_repository_that_cannot_be_read_is_said_in_the_log_and_in_the_brief(
        tmp_path, cache, monkeypatch, caplog):
    caplog.set_level(logging.WARNING, logger="beeverforge.product_material")
    the_forge_serves(monkeypatch, tmp_path / "no-such-repository")
    card = a_card(pin="0123456789ab")
    material = pm.lend(a_project(tmp_path), card, cache=cache)
    assert material is not None and material.host_dir is None
    assert "could not be checked out" in material.unread
    assert "BEEVERFORGE_PRODUCT_MATERIAL_UNREAD" in caplog.text
    brief = ticket_brief(AgentContext(ticket=card, product=material.for_the_brief()))
    assert "The product's documents could not be read this run" in brief
    assert "could not be checked out" in brief and "missing-material block" in brief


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


# ── 2–5, on a real run ───────────────────────────────────────────────────────────────────────────

class _ReadsTheProduct:
    """A builder that reads the requirement where the brief says it is, tries to write there, and
    writes its deliverable in the code repository."""

    def __init__(self) -> None:
        self.saw: dict = {}

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        product = context.product
        self.saw = {"product": product, "brief": ticket_brief(context),
                    "workspace": workspace.path}
        if product is not None and product.root:
            root = pathlib.Path(product.root)
            self.saw["requirement"] = (root / REQUIREMENT_PATH).read_text()
            try:
                (root / REQUIREMENT_PATH).write_text("rewritten by the builder")
                self.saw["wrote"] = True
            except PermissionError:
                self.saw["wrote"] = False
        (workspace.path / "mapping.py").write_text("RULES = {'R1': 'age'}\n")
        return AgentRunResult(ok=True, summary="mapped the rules", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return AgentRunResult(ok=True)


def test_a_run_lends_the_product_and_commits_none_of_it(git_bed, context, tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _ReadsTheProduct()
    events = InMemoryEventSink()
    runner = a_runner(repo, a_card(pin=context.pin), agent, tmp_path,
                      project=a_project(tmp_path), events=events)

    result = runner.run("#21")

    assert result.state is JobState.PR_OPEN, result.note
    product = agent.saw["product"]
    assert product is not None and product.root, "the builder was lent nothing"
    root = pathlib.Path(product.root)
    # AMENDED 2026-12-11 (K5): the tree is the head's; the brief carries the pinned requirement
    assert REWRITTEN in agent.saw["requirement"], "not lent the documents as they are now"
    assert REQUIREMENT_AT_THE_PIN.strip().splitlines()[-1] in agent.saw["brief"]
    assert not root.is_relative_to(agent.saw["workspace"]), "lent inside the code repository"
    assert agent.saw["wrote"] is False or AS_ROOT, "a write to the product's documents succeeded"
    assert "checked out READ ONLY at" in agent.saw["brief"]
    assert "Every rule of the rule catalogue" in agent.saw["brief"]
    assert pushed_paths(repo, result.branch) == ["mapping.py"], "the product's files were pushed"
    assert root.parent == tmp_path / "work", "not lent where a box's daemon can mount it from"
    assert not root.exists(), "the lent directory outlived the run"
    assert any("lent read only" in e.message for e in events.events), "the journal says nothing"


def test_a_run_whose_box_cannot_lend_says_so_in_the_brief(git_bed, context, tmp_path,
                                                          monkeypatch, caplog):
    """A box from outside this tree that never heard of the capability lends nothing, and the
    brief, the journal and the log say the product's documents could not be read this run."""
    from beeverforge.adapters.sandbox import WorktreeSandbox

    class _Plain(WorktreeSandbox):
        lend_read_only = None

    caplog.set_level(logging.WARNING)
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _ReadsTheProduct()
    events = InMemoryEventSink()
    runner = a_runner(repo, a_card(pin=context.pin), agent, tmp_path,
                      project=a_project(tmp_path), sandbox=_Plain(root=tmp_path / "wt"),
                      events=events)

    runner.run("#21")

    assert agent.saw["product"] is not None and agent.saw["product"].root == ""
    assert "The product's documents could not be read this run" in agent.saw["brief"]
    # THE REASON IS THE BOX'S OWN, said as that: the run also reads what it was lent from inside
    # the box before it says it is there, and that second net must not be what says this one
    assert "cannot open a directory read only beside the code" in agent.saw["brief"]
    # …AND THE REQUIREMENT THE PLATFORM ALREADY READ STILL REACHES THE BUILDER: it is the source of
    # truth for the card, it travels in the brief and not in the folder, and a box that cannot open
    # the folder loses nothing of it
    assert "Every rule of the rule catalogue" in agent.saw["brief"], (
        "the requirement's text was dropped with the folder the box could not open")
    assert "### The requirement this card executes — REQ-0011" in agent.saw["brief"]
    assert "BEEVERFORGE_PRODUCT_MATERIAL_UNREAD" in caplog.text
    assert any(e.kind == "warning" and "could not be read this run" in e.message
               for e in events.events), "the journal does not say it"
    assert list((tmp_path / "work").glob(f"{pm.PREFIX}*")) == [], "the export was not given back"


class _RepairsAndReads(_ReadsTheProduct):
    """The CI repair's builder: records what its brief was handed."""

    def __init__(self) -> None:
        super().__init__()
        self.repaired: dict = {}

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        product = context.product
        self.repaired = {"product": product}
        if product is not None and product.root:
            self.repaired["requirement"] = (pathlib.Path(product.root) / REQUIREMENT_PATH
                                            ).read_text()
        (workspace.path / "mapping.py").write_text("RULES = {'R1': 'age', 'R2': 'residence'}\n")
        return AgentRunResult(ok=True, summary="fixed the check", cost_usd=0.01)


def test_a_ci_repair_is_lent_the_product_too(git_bed, context, tmp_path, monkeypatch):
    """A repair of the open pull request is a builder's pass: its box is lent the product's
    documents as they are now (K5), and they are given back when it ends."""
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    card = a_card(pin=context.pin)
    first = a_runner(repo, card, _ReadsTheProduct(), tmp_path, project=a_project(tmp_path))
    assert first.run("#21").state is JobState.PR_OPEN

    agent = _RepairsAndReads()
    again = a_runner(repo, card, agent, tmp_path, project=a_project(tmp_path))
    again.repair_ci("#21", "FAILED test_mapping.py::test_r2 - KeyError: 'R2'", "https://forge/pr/1")

    product = agent.repaired.get("product")
    assert product is not None and product.root, "the repair was lent nothing"
    assert REWRITTEN in agent.repaired["requirement"]
    assert list((tmp_path / "work").glob(f"{pm.PREFIX}*")) == [], "the export outlived the repair"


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


# ── 7. readiness: what lives in the context repository is within reach ───────────────────────────

def _citing(text: str) -> Ticket:
    return Ticket(id="#5", title="Map the rules", objective="Map each rule to its inputs.",
                  repo="acme/shop", acceptance_criteria=[AcceptanceCriterion(text=text)])


@pytest.mark.parametrize("cites", [
    "Each rule reads the input given in table B8 of the decision package.",
    "The mapping is as written in the questionnaire.",
    "The mapping is as described in documents/rule-catalogue.md.",
    "The mapping follows REQ-0011 as written in REQ-0011.",
])
def test_material_that_lives_in_the_context_repository_is_within_reach(context, cites):
    from beeverforge.product.readiness import UNCITED_MATERIAL, readiness

    reach = pm.reach_in(context.path)
    refused = [p.kind for p in readiness(_citing(cites), builder_reach=lambda _p: False)]
    allowed = [p.kind for p in readiness(_citing(cites), builder_reach=lambda _p: False,
                                         product_reach=reach)]
    assert UNCITED_MATERIAL in refused, "this citation was never refused; it proves nothing"
    assert UNCITED_MATERIAL not in allowed, cites


def test_material_the_context_repository_does_not_hold_is_still_refused(context):
    from beeverforge.product.readiness import UNCITED_MATERIAL, readiness

    card = _citing("Each rule reads the input given in table C4 of the pricing workbook.")
    found = readiness(card, builder_reach=lambda _p: False,
                      product_reach=pm.reach_in(context.path))
    assert [p.kind for p in found] == [UNCITED_MATERIAL]
    assert "product's documents" in found[0].text


def test_the_start_check_asks_the_context_repository(context, tmp_path, monkeypatch):
    from beeverforge.runtime.temporal.activities import _what_stops_it

    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    card = _citing("Each rule reads the input given in table B8 of the decision package.")
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    manifest = Manifest(validate={"test": "pytest"})
    with_documents: dict = {}
    assert _what_stops_it(a_project(tmp_path), card, manifest, checkout,
                          found=with_documents) == []
    assert with_documents["contract"].suspected == (), "the context repository holds the table"
    # WITHOUT THE DOCUMENTS the pattern still reads a pointer to material off the card — and at a
    # start door that is a SUSPICION: nothing is refused for it, the card is not born ready, and
    # the rehearsal, with the trees open, says whether anything is missing
    without: dict = {}
    assert _what_stops_it(a_project(tmp_path, docs_repo=""), card, manifest, checkout,
                          found=without) == []
    assert [p.kind for p in without["contract"].suspected] == ["uncited_material"]
    assert not without["contract"].complete


def test_the_tech_leads_view_of_the_queue_asks_the_same(context, tmp_path, monkeypatch):
    from beeverforge.techlead import sight

    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(sight, "_manifest_of",
                        lambda project: Manifest(validate={"test": "pytest"}))
    card = _citing("Each rule reads the input given in table B8 of the decision package.")
    verdicts, asked = sight.judge(a_project(tmp_path), [card])
    assert asked and verdicts == {"5": None}, verdicts


def test_a_context_repository_that_cannot_be_read_refuses_nothing_at_the_start_check(
        tmp_path, monkeypatch, caplog):
    """THE START CHECK'S OWN RULE: a failure to ASK is not a verdict. The forge answering 5xx, or
    an expired token, is not the card citing material nobody can open: the card goes on, the run
    says the documents could not be read, and the log names it."""
    from beeverforge.runtime.temporal.activities import _what_stops_it

    caplog.set_level(logging.WARNING, logger="beeverforge.product_material")
    the_forge_serves(monkeypatch, tmp_path / "no-such-repository")
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    card = _citing("Each rule reads the input given in table B8 of the decision package.")
    checkout = tmp_path / "checkout"
    checkout.mkdir()

    stops = _what_stops_it(a_project(tmp_path), card, Manifest(validate={"test": "pytest"}),
                           checkout)

    assert [p.kind for p in stops] == [], stops
    assert "BEEVERFORGE_PRODUCT_MATERIAL_UNREAD" in caplog.text


def test_a_context_repository_that_cannot_be_read_does_not_turn_the_tech_leads_view_red(
        tmp_path, monkeypatch):
    from beeverforge.techlead import sight

    the_forge_serves(monkeypatch, tmp_path / "no-such-repository")
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(sight, "_manifest_of",
                        lambda project: Manifest(validate={"test": "pytest"}))
    card = _citing("Each rule reads the input given in table B8 of the decision package.")

    verdicts, asked = sight.judge(a_project(tmp_path), [card])

    assert asked and verdicts == {"5": None}, (verdicts, asked)


def test_a_view_that_could_not_ask_the_context_repository_judges_nothing_it_cites(
        context, tmp_path, monkeypatch, caplog):
    """`reaches` raising is a failure to ASK, never a verdict: the view says so in the log and
    reads everything the repository names as within reach."""
    from beeverforge.techlead import sight

    def _raises(project):
        raise OSError("the checkout vanished")

    monkeypatch.setattr(pm, "reaches", _raises)
    monkeypatch.setattr(sight, "_manifest_of",
                        lambda project: Manifest(validate={"test": "pytest"}))
    card = _citing("Each rule reads the input given in table B8 of the decision package.")

    with caplog.at_level(logging.WARNING):
        verdicts, asked = sight.judge(a_project(tmp_path), [card])

    assert asked and verdicts == {"5": None}, (verdicts, asked)
    assert "BEEVERFORGE_PRODUCT_REACH_UNREAD" in caplog.text


def test_a_card_written_citing_the_context_repository_passes_the_floor(context):
    from beeverforge.product import cards

    draft = cards.CardDraft(title="Map the rules", objective="Map each rule to its inputs.",
                            done_when=["Each rule reads the input given in table B8 of the "
                                       "decision package."])
    body = ("## Objective\n\nMap each rule to its inputs.\n\n## Acceptance criteria\n\n"
            "- [ ] Each rule reads the input given in table B8 of the decision package.\n")
    refused = cards.floor(draft, body, request="r", conversation="c", described=False,
                          ready=True)
    allowed = cards.floor(draft, body, request="r", conversation="c", described=False,
                          ready=True, product_reach=pm.reach_in(context.path))
    assert any("uncited_material" in p or "cannot open" in p for p in refused), refused
    assert not any("cannot open" in p for p in allowed), allowed


@pytest.mark.parametrize("held, filed", [(True, True), (False, False)],
                         ids=["the-document-is-there", "the-document-is-not"])
def test_the_writer_of_a_requirements_cards_is_handed_the_product_reach(tmp_path, held, filed):
    """Through the module's real vetter: a card of a requirement that cites what the context
    repository holds is filed, and one citing what it does not hold is still refused."""
    from types import SimpleNamespace

    from beeverforge.product import cards
    from tests.test_the_product_owner_opens_a_card_as_described import _module, _Tracker

    if held:
        (tmp_path / "documents").mkdir()
        (tmp_path / "documents" / "decision-package.md").write_text("table B8\n")
    tracker = _Tracker()
    module = _module(tmp_path, tracker)
    requirement = SimpleNamespace(number=66, title="Rules", body="b")
    draft = cards.CardDraft(title="Map the rules", objective="Map each rule to its inputs.",
                            done_when=["Each rule reads the input given in table B8 of the "
                                       "decision package."])
    from beeverforge.product.role import IssueDraft

    issue = IssueDraft(title=draft.title, objective=draft.objective, cites=66,
                       acceptance_criteria=list(draft.done_when), proves_with=["test"],
                       depends_on=[])

    kept, why = module._vetter(requirement, tracker)(issue)

    assert (kept is not None) is filed, (kept, why)
