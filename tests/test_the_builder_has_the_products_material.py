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

import os
import pathlib

from beeverforge.runtime import product_material as pm
from tests import the_git_bed
from tests.a_product_with_its_context import (
    DOCS_REPO,
    REQUIREMENT_PATH,
    a_card,
)

#: The worker's repository bed (`tests/the_git_bed.py`), this module's fixture as well.
git_bed = the_git_bed.git_bed

ROOT = pathlib.Path(__file__).resolve().parent.parent
AS_ROOT = os.geteuid() == 0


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
    root = _tree(tmp_path, {REQUIREMENT_PATH: "the rules, mapped", "old/0011-earlier.md": "older"})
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
