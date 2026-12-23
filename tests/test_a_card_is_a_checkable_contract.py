"""The card is a checkable contract, and a card the factory writes is born ready
(ready-before-the-lane §2).

WHAT WAS MEASURED (one project, 144 cards, 12 stops for a person): seven were the builder unable to
READ the material a card cited — a questionnaire, rule definitions, a table, in the product's
documents or pasted in a comment — and each was found by a run that had already taken the lane.

THE RULE THIS FILE HOLDS:
  * each criterion carries what it relies on (`needs`) as RESOLVABLE REFERENCES, and the platform
    resolves every one in what the builder will have — the code tree, the product's documents at
    the commit a run is lent (and at the commit the writer cites), the requirement's text, the
    card's own body; never a comment thread;
  * every check a criterion names must be one the project can execute; the document a card writes
    must have a place; another card's delivery is a wait, decided on the card;
  * ONE deterministic function (`product/contract.py::validate`), the same at writing — the
    breakdown's floor — and at every start door;
  * a breakdown card that cannot be made valid is not filed, and the writer is told exactly which
    reference does not resolve;
  * material a person pasted in a card's thread is filed as a document of the product and cited
    on the card, never left in the thread.

On real parts: a context repository and a code tree from the bed, the product's documents read
through the repository cache, the card's body written by the breakdown's own writer and read back
by the tracker's parser. Generic examples only.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts import refinement
from beeverforge.contracts.manifest import Manifest
from beeverforge.product import contract, readiness
from beeverforge.product.authoring import issue_body
from beeverforge.product.role import IssueDraft
from tests import the_git_bed
from tests.a_product_with_its_context import (
    DOCS_REPO,
    REQUIREMENT_PATH,
    a_context_repository,
    a_project,
    the_forge_serves,
)

pytestmark = pytest.mark.the_door
git_bed = the_git_bed.git_bed

GATES = {"test": "pytest -q", "lint": "ruff check ."}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


@pytest.fixture
def context(git_bed, tmp_path, monkeypatch):
    """The product's documents: the requirement and three documents at the commit a card pins, the
    requirement reworded at the head after it, and one more document — a late annex — filed after
    that. The forge serves this repository for every clone the platform makes."""
    found = a_context_repository(git_bed, tmp_path / "context")
    (found.path / "documents" / "late-annex.md").write_text("# A late annex\n\nB8.4 pays never.\n")
    _git(found.path, "add", "-A")
    _git(found.path, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgSign=false",
         "commit", "-qm", "a late annex")
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    the_forge_serves(monkeypatch, found.path)
    return SimpleNamespace(path=found.path, pin=found.pin, head=_git(found.path, "rev-parse",
                                                                     "HEAD"))


@pytest.fixture
def code(tmp_path) -> Path:
    """The code tree a run checks out: a source folder, a tests folder, a docs folder."""
    root = tmp_path / "code"
    for path, text in {"src/rules/engine.py": "RULES = []\n", "tests/test_engine.py": "",
                       "docs/README.md": "# docs\n"}.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return root


def written(*criteria, needs=(), proves=(), pin: str = "", depends_on=(),
            deliverable_path: str = "", decided: bool = True):
    """A card as the breakdown writes it (`authoring.issue_body`), read back by the parser."""
    draft = IssueDraft(title="Map the rules to the inputs", cites=11,
                       objective="The pricing team sees which input each rule reads.",
                       acceptance_criteria=list(criteria), needs=[list(n) for n in needs],
                       proves_with=list(proves), depends_on=list(depends_on),
                       deliverable_path=deliverable_path)
    body = issue_body(draft, requirement_path=REQUIREMENT_PATH, docs_repo=DOCS_REPO, commit=pin,
                      waits_by="tech-lead" if decided else "")
    return parse_ticket_body(id="#21", title=draft.title, body=body, repo="acme/shop")


def reach_of(project, card, code: Path):
    """What a run of `card` would have, read exactly as the door reads it."""
    from beeverforge.runtime.temporal.activities import _the_builders_reach

    return _the_builders_reach(project, card, Manifest(validate=GATES), code)


def missing_of(project, card, code: Path):
    return contract.validate(card, reach_of(project, card, code)).missing


# ── the references resolve in what the builder will have ──────────────────────────────────────

def test_a_need_on_a_document_of_the_context_repository_at_a_commit_resolves(context, code,
                                                                             tmp_path):
    card = written("Every rule of the decision package is mapped to its inputs.",
                   needs=[[f"context:documents/decision-package.md@{context.pin}",
                           "requirement", "code:src/rules"]],
                   proves=["new test: tests/test_mapping.py"], pin=context.pin)

    found = contract.validate(card, reach_of(a_project(tmp_path), card, code))

    assert found.missing == ()
    assert found.complete, "every criterion says what it relies on and names its check"


def test_a_need_that_names_a_comment_does_not_resolve_and_says_to_file_it(context, code,
                                                                          tmp_path):
    card = written("Every rule reads the input the table says.",
                   needs=[["comment:the table pasted on the card"]],
                   proves=["new test: tests/test_mapping.py"], pin=context.pin)

    [item] = missing_of(a_project(tmp_path), card, code)

    assert item.kind == contract.NEED_IN_A_COMMENT and item.criterion == 1
    assert item.who == contract.REQUESTER and item.cause == refinement.CARD_CONTENT
    assert "comment" in item.needed and "File the material as a document" in item.proposed


def test_a_path_in_neither_tree_does_not_resolve_and_names_both_places_looked(context, code,
                                                                              tmp_path):
    card = written("Every rule reads its input.", needs=[["rules/eligibility-v2.md"]],
                   proves=["new test: tests/test_mapping.py"], pin=context.pin)

    [item] = missing_of(a_project(tmp_path), card, code)

    assert item.kind == contract.NEED_UNRESOLVED and "rules/eligibility-v2.md" in item.needed
    assert any("code repository" in place for place in item.looked)
    assert any("product's documents" in place for place in item.looked)


def test_a_document_at_a_commit_that_lacks_it_does_not_resolve(context, code, tmp_path):
    """The late annex was filed after the commit the card pins: cited AT THE PIN, it is not there
    — the card's own claim, held to that commit. Cited bare, it resolves: THE PIN FIXES THE
    REQUIREMENT, NOT THE LIBRARY — a run is lent the documents' head as it starts, so a document
    filed after the card was written is one its builder can open, and the door reads the same
    tree."""
    at_the_pin = written("B8.4 is honoured.",
                         needs=[[f"context:documents/late-annex.md@{context.pin}"]],
                         proves=["new test: tests/test_mapping.py"], pin=context.pin)
    [item] = missing_of(a_project(tmp_path), at_the_pin, code)
    assert context.pin[:12] in item.needed and item.who == contract.REQUIREMENT_AUTHOR

    filed_since = written("B8.4 is honoured.", needs=[["context:documents/late-annex.md"]],
                          proves=["new test: tests/test_mapping.py"], pin=context.pin)
    assert missing_of(a_project(tmp_path), filed_since, code) == (), (
        "filed after the card was written, and in the tree its run is lent")
    never_filed = written("B8.4 is honoured.", needs=[["context:documents/no-such-annex.md"]],
                          proves=["new test: tests/test_mapping.py"], pin=context.pin)
    [item] = missing_of(a_project(tmp_path), never_filed, code)
    assert "neither the product's documents a run is lent nor the code repository" in item.needed

    at_the_head = written("B8.4 is honoured.",
                          needs=[[f"context:documents/late-annex.md@{context.head}"]],
                          proves=["new test: tests/test_mapping.py"], pin=context.head)
    assert missing_of(a_project(tmp_path), at_the_head, code) == ()


def test_the_requirement_and_a_section_it_has_resolve_and_one_it_lacks_does_not(context, code,
                                                                               tmp_path):
    from tests.a_product_with_its_context import REQUIREMENT_AT_THE_PIN

    heading = next(line.lstrip("# ").strip() for line in REQUIREMENT_AT_THE_PIN.splitlines()
                   if line.startswith("## "))
    good = written("Every rule is mapped.", needs=[["requirement", f"requirement:{heading}"]],
                   proves=["new test: tests/test_mapping.py"], pin=context.pin)
    assert missing_of(a_project(tmp_path), good, code) == ()

    lacking = written("Every rule is mapped.", needs=[["requirement:The rounding policy"]],
                      proves=["new test: tests/test_mapping.py"], pin=context.pin)
    reach = reach_of(a_project(tmp_path), lacking, code)
    [item] = contract.validate(lacking, reach, writing=True).missing
    assert "The rounding policy" in item.needed and item.who == contract.REQUIREMENT_AUTHOR, (
        "the WRITER is told which section does not match, and fixes it in a sentence")
    assert contract.validate(lacking, reach).missing == (), (
        "at a start door a section is a locator inside a requirement the builder is handed whole")


def test_a_section_named_with_a_note_of_where_in_it_is_the_section(context, code, tmp_path):
    """MEASURED: a rehearsal cited sections as "<heading> (the rule about X, lines 17 and 19)", and
    a literal reading called every one of them missing from a requirement that had the heading.
    What is added after the name to say where in it is not part of the name."""
    from tests.a_product_with_its_context import REQUIREMENT_AT_THE_PIN

    heading = next(line.lstrip("# ").strip() for line in REQUIREMENT_AT_THE_PIN.splitlines()
                   if line.startswith("## "))
    for said in (f"{heading} (every rule and its inputs, lines 17, 19 and 22)",
                 f"{heading} — lines 3-9", f"{heading}, line 4", f"`{heading}`"):
        card = written("Every rule is mapped.", needs=[[f"requirement:{said}"]],
                       proves=["new test: tests/test_mapping.py"], pin=context.pin)
        reach = reach_of(a_project(tmp_path), card, code)
        assert contract.validate(card, reach, writing=True).missing == (), said


def test_a_file_resolves_in_whichever_tree_holds_it_whatever_word_it_was_cited_with(
        context, code, tmp_path):
    """MEASURED: seven decision records of the code repository were cited as `context:` — every one
    was there — and three delivered cards were refused for it. The scheme says where its writer
    thought the file lives; a file under the other tree is a file the builder can open."""
    card = written("Every rule is mapped.",
                   needs=[["context:src/rules", "code:documents/decision-package.md",
                           "documents/decision-package.md", "src/rules"]],
                   proves=["new test: tests/test_mapping.py"], pin=context.pin)
    reach = reach_of(a_project(tmp_path), card, code)
    assert contract.validate(card, reach).missing == ()
    for cited in ("context:src/rules", "code:documents/decision-package.md"):
        assert contract.resolve(cited, card, reach).ok is True, cited

    nowhere = written("Every rule is mapped.", needs=[["code:documents/never-filed.md"]],
                      proves=["new test: tests/test_mapping.py"], pin=context.pin)
    [item] = missing_of(a_project(tmp_path), nowhere, code)
    assert "neither the code repository nor the product's documents" in item.needed
    assert len(item.looked) == 2, "it says both places it looked"


def test_a_passage_of_the_card_is_a_locator_and_a_writer_is_still_told(context, code, tmp_path):
    """The card's body is handed to the builder whole: at a door a passage of it cannot be
    missing. A WRITER who cites a passage the card does not carry is told — and markup around the
    words (backticks, bold, the other spelling of a quote) is not a difference."""
    card = written("`POST /rules` answers **201** with the “mapped” rule.",
                   needs=[["body:POST /rules answers 201 with the \"mapped\" rule",
                           "body:a sentence the card never says"]],
                   proves=["new test: tests/test_mapping.py"], pin=context.pin)
    reach = reach_of(a_project(tmp_path), card, code)
    assert contract.validate(card, reach).missing == ()
    [item] = contract.validate(card, reach, writing=True).missing
    assert "a sentence the card never says" in item.needed


def test_a_card_that_executes_a_requirement_the_run_would_not_be_handed_is_missing_it(
        context, code, tmp_path):
    """Declared by the card (its Source line), contradicted by the tree: the requirement it
    executes is not in the product's documents at the commit its run is lent. Missing at the door,
    whatever a plan cites — the builder's brief would carry no requirement."""
    card = written("Every rule is mapped.", proves=["new test: tests/test_mapping.py"],
                   pin=context.pin)
    reach = reach_of(a_project(tmp_path), card, code)
    assert contract.validate(card, reach).missing == ()
    unhanded = type(reach)(**{**reach.__dict__, "requirement": ""})
    [item] = contract.validate(card, unhanded).missing
    assert "REQ-0011" in item.needed and item.who == contract.REQUIREMENT_AUTHOR
    unread = type(reach)(**{**reach.__dict__, "requirement": None})
    assert contract.validate(card, unread).missing == (), "not read is not missing"


def test_the_requirement_lent_at_the_pin_is_the_requirement(context, code, tmp_path):
    """MEASURED ON THE MERGED DOOR: a run is lent the documents' head, and — when the requirement's
    file there has moved on from the text the card pins and that text is too long to inline — the
    pinned text BESIDE the tree, under a folder no context repository has. A rehearsal that opened
    it cited it by that path, the door looked for the path in the repository's tree, and ten
    delivered cards were refused for the very requirement their builder is handed. A reference
    under that folder is the requirement the card executes: a locator inside what the builder is
    handed, resolved as `requirement` is — and missing only when the run would be handed none."""
    from beeverforge.runtime import product_material

    lent_beside = (f"context:{product_material.AT_THE_PIN}/requirements/"
                   f"0011-map-the-rules-to-the-inputs.md")
    card = written("Every rule is mapped.", needs=[[lent_beside]],
                   proves=["new test: tests/test_mapping.py"], pin=context.pin)
    reach = reach_of(a_project(tmp_path), card, code)

    assert contract.read_reference(lent_beside).scheme == "requirement"
    assert contract.read_reference(f"{product_material.AT_THE_PIN}/requirements/x.md").scheme == (
        "requirement"), "cited bare, too"
    assert contract.resolve(lent_beside, card, reach).ok is True
    assert contract.validate(card, reach).missing == ()
    unhanded = type(reach)(**{**reach.__dict__, "requirement": ""})
    assert contract.resolve(lent_beside, card, unhanded).missing is not None, (
        "a requirement the run would not be handed is missing, at whatever path it is cited")
    assert contract.resolve("context:requirements/never-filed.md", card, reach).ok is False, (
        "a file of the documents nobody filed is still looked for in the tree")


def test_another_cards_delivery_is_a_wait_decided_on_the_card(context, code, tmp_path):
    undecided = written("Shows what #12 stores.", needs=[["card:#12"]],
                        proves=["new test: tests/test_mapping.py"], pin=context.pin,
                        decided=False)
    [item] = missing_of(a_project(tmp_path), undecided, code)
    assert item.cause == refinement.WAIT and item.card == "#12"
    assert item.kind == contract.WAIT_UNDECIDED

    waits = written("Shows what #12 stores.", needs=[["card:#12"]], depends_on=["#12"],
                    proves=["new test: tests/test_mapping.py"], pin=context.pin)
    assert missing_of(a_project(tmp_path), waits, code) == ()

    contradicted = written("Shows what #12 stores.", needs=[["card:#12"]],
                           proves=["new test: tests/test_mapping.py"], pin=context.pin)
    [item] = missing_of(a_project(tmp_path), contradicted, code)
    assert item.kind == contract.WAIT_CONTRADICTED


def test_a_check_must_be_one_the_project_can_execute(context, code, tmp_path):
    project = a_project(tmp_path)
    for outside in ("new test: ../elsewhere/test_mapping.py",
                    "new test: .github/workflows/test_mapping.py"):
        nowhere = written("Every rule is mapped.", needs=[[]], proves=[outside], pin=context.pin)
        [item] = missing_of(project, nowhere, code)
        assert item.kind == contract.CHECK_NOT_EXECUTABLE and item.who == contract.TECH_LEAD

    browser = written("The two panels are aligned on the screen.", needs=[[]],
                      proves=["gate:browser"], pin=context.pin)
    assert [m.kind for m in missing_of(project, browser, code)] == [readiness.NO_CHECK]

    gated = written("Every rule is mapped.", needs=[[]], proves=["gate:test"], pin=context.pin)
    assert missing_of(project, gated, code) == ()


def test_a_test_the_card_adds_needs_a_place_and_its_folder_is_the_cards_work(context, code,
                                                                            tmp_path):
    """MEASURED: a card that created a module was refused because the folder of its tests did not
    exist yet — the folder it was about to create. A test the card adds needs a place a run may
    write; a test named by its path alone must be there."""
    project = a_project(tmp_path)
    new_module = written("Every rule is mapped.", needs=[[]],
                         proves=["new test: src/mapping/wizard/steps.test.ts"], pin=context.pin)
    found = contract.validate(new_module, reach_of(project, new_module, code))
    assert found.missing == () and found.complete, "born ready: the folder is the card's work"

    reach = reach_of(project, new_module, code)
    assert contract.executable("tests/test_not_there.py", new_module, reach) is False
    assert contract.executable("tests/test_not_there.py", new_module, reach,
                               creates=["tests/test_not_there.py"]) is True
    named_only = written("Every rule is mapped.", needs=[[]], proves=["tests/test_not_there.py"],
                         pin=context.pin)
    at_the_door = contract.validate(named_only, reach_of(project, named_only, code))
    assert at_the_door.missing == () and not at_the_door.complete, (
        "a test that is not there, on a card that does not say it adds it: rehearsed, not refused")


def test_a_criterion_about_a_document_is_proven_by_reading_it(context, code, tmp_path):
    """MEASURED: every criterion a rehearsal marked for a person's verification was a property of
    a document or of the change itself — a decision record says X, no test was removed — and the
    door had no word for "proven by reading". `read: <path>` is that word: the file the card
    writes or changes, or one that is there, read against the criterion; `read: the change`."""
    project = a_project(tmp_path)
    card = written("The record says who owns the rule.", "No test is removed.",
                   needs=[[], []], proves=["read: docs/adr/0009-rule-owner.md", "read: the change"],
                   pin=context.pin, deliverable_path="docs/adr/0009-rule-owner.md")
    reach = reach_of(project, card, code)
    found = contract.validate(card, reach)
    assert found.missing == () and found.complete, "born ready, with no person asked"
    assert contract.executable("read: src/rules", card, reach) is True, "a file that is there"
    assert contract.executable("read: docs/never-written.md", card, reach) is False
    assert contract.executable("read: docs/never-written.md", card, reach,
                               creates=["docs/never-written.md"]) is True
    assert contract.executable("read: ../outside.md", card, reach,
                               creates=["../outside.md"]) is False
    assert not contract.is_manual("read: docs/manual.md")
    assert not contract.is_manual("new test: tests/test_manual_export.py")
    assert contract.is_manual("manual-verify") and contract.is_manual("verified manually")
    # IN THE PROJECT'S OWN LANGUAGE TOO: a card written in Portuguese says "manualmente", and a
    # rule that read only the English adverb started it without the person's acceptance
    for by_hand in ("verificar manualmente", "Verificação manual pelo requisitante",
                    "verificado manualmente no ecrã"):
        assert contract.is_manual(by_hand), by_hand


def test_a_check_names_its_file_and_what_follows_the_path_says_where_in_it(context, code,
                                                                          tmp_path):
    """The file is what is verified. A test's id after its path, a note in brackets, a second file
    after a comma, the word a file was cited with: locators, as a section is inside a requirement
    — a check is not "nothing this project can run" for carrying one."""
    project = a_project(tmp_path)
    card = written("Every rule is mapped.", needs=[[]], proves=["gate:test"], pin=context.pin)
    reach = reach_of(project, card, code)

    for check in ("new test: tests/test_mapping.py::test_every_rule_is_mapped",
                  "new test: `src/mapping/steps.test.ts` (covers the three refusals)",
                  "new test: tests/test_mapping.py, tests/test_rules.py",
                  "read: code:src/rules", "read: `src/rules` — the mapping table",
                  "read: the change (no test file is deleted)"):
        assert contract.executable(check, card, reach) is True, check
    assert contract.checked_file("new test: tests/test_mapping.py::test_one") == (
        "tests/test_mapping.py")
    assert contract.checked_file("read: code:docs/x.md (the Decision section)") == "docs/x.md"
    assert contract.checked_file("read: the change") == "" == contract.checked_file("gate:test")
    for check in ("new test: ../elsewhere/test_mapping.py::test_one",
                  "read: docs/never-written.md (the Decision section)",
                  "test the mapping.py module by hand", "the reviewer will look at it"):
        assert contract.executable(check, card, reach) is False, check


def test_a_test_named_by_its_path_keeps_its_folder_whatever_follows_the_path(context, code,
                                                                            tmp_path):
    """A TEST THAT EXISTS, NAMED AS THE RUNNER NAMES IT — `tests/test_engine.py::test_rounds`, the
    id a person copies from the test run — is that file. Read as "test, then a path" it lost its
    folder: `test_engine.py`, at the root, where nothing is — and a card that named a real test
    was told its check "names nothing this project can run"."""
    project = a_project(tmp_path)
    card = written("Every rule is mapped.", needs=[[]], proves=["gate:test"], pin=context.pin)
    reach = reach_of(project, card, code)

    for check in ("tests/test_engine.py", "tests/test_engine.py::test_rounds",
                  "`tests/test_engine.py` (the rounding case)",
                  "tests/test_engine.py — the half-up case"):
        assert contract.executable(check, card, reach) is True, check
        assert contract.checked_file(check) == "tests/test_engine.py", check
    for check in ("tests/test_never_written.py::test_rounds", "test_engine.py::test_rounds"):
        assert contract.executable(check, card, reach) is False, check
    assert contract.checked_file("tests/unit/test_d.py::TestRounding::test_it") == (
        "tests/unit/test_d.py")


def test_a_criterion_declared_a_reading_names_its_proof_and_a_bare_check_names_none(
        context, code, tmp_path):
    """A CRITERION'S KIND IS THE CORE'S (`contracts/criteria.py`): its writer may declare it a
    READING — proven by the review reading what the card delivers — and the start check writes
    `reading` or `check` for the ones nobody declared. A reading asks for nothing that must run:
    it is not "nothing this project can run", at writing or at a door. A bare `check` says the
    kind and names no check: not known, so the card is rehearsed and its plan names one — never
    refused, at writing either (the start check itself wrote that word)."""
    from beeverforge.contracts import criteria

    project = a_project(tmp_path)
    card = written("The record says who owns the rule.", "Every rule is mapped.",
                   needs=[[], []], proves=["reading", "new test: tests/test_mapping.py"],
                   pin=context.pin)
    reach = reach_of(project, card, code)

    for declared in ("reading", "Reading", "document read against it",
                     "reviewed against the requirement"):
        assert criteria.proof_is_reading(declared) is True
        assert contract.executable(declared, card, reach) is True, declared
    assert contract.executable("check", card, reach) is None, "a kind, and no check named"
    assert contract.executable("the reviewer will look at it", card, reach) is False
    assert contract.executable("read: docs/never-written.md", card, reach) is False, (
        "a reading that NAMES a file is still held to the file")

    at_the_door = contract.validate(card, reach)
    assert at_the_door.missing == () and at_the_door.complete, "born ready: a reading and a test"
    assert contract.validate(card, reach, writing=True).missing == (), (
        "a writer who declares a reading is not told it names nothing the project can run")
    decided = written("The record says who owns the rule.", "Every rule is mapped.",
                      needs=[[], []], proves=["reading", "check"], pin=context.pin)
    for writing in (False, True):
        found = contract.validate(decided, reach_of(project, decided, code), writing=writing)
        assert found.missing == () and not found.complete, (
            "the start check wrote `check`: the card is rehearsed, and its plan names the check")


def test_the_document_a_card_writes_needs_a_place_in_the_repository(context, code, tmp_path):
    project = a_project(tmp_path)
    for place in ("../outside.md", "/etc/rules.md", ".github/workflows/rules.md"):
        card = written("The analysis lists every rule.", needs=[[]], proves=["gate:test"],
                       pin=context.pin, deliverable_path=place)
        [item] = missing_of(project, card, code)
        assert item.kind == contract.DELIVERABLE_NO_PLACE, place
    # A FOLDER THAT DOES NOT EXIST YET IS THE CARD'S WORK, as the document is: a card told to
    # write `docs/analysis/rules.md` creates `docs/analysis/`
    for place in ("docs/rules-analysis.md", "docs/analysis/rules.md"):
        fine = written("The analysis lists every rule.", needs=[[]], proves=["gate:test"],
                       pin=context.pin, deliverable_path=place)
        assert missing_of(project, fine, code) == (), place


def test_a_project_with_no_context_repository_cannot_give_what_a_card_needs_from_one(
        context, code, tmp_path):
    card = written("Every rule is mapped.", needs=[["context:documents/decision-package.md"]],
                   proves=["gate:test"], pin=context.pin)

    [item] = missing_of(a_project(tmp_path, docs_repo=""), card, code)

    assert item.cause == refinement.PLATFORM_CAPABILITY and item.who == contract.OPERATORS


def test_a_card_written_by_hand_declares_nothing_and_is_not_complete(context, code, tmp_path):
    by_hand = parse_ticket_body(id="#30", title="Map the rules", repo="acme/shop",
                                body="## Objective\n\nMap them.\n\n## Acceptance criteria\n\n"
                                     "- Every rule is mapped.\n")
    found = contract.validate(by_hand, reach_of(a_project(tmp_path), by_hand, code))
    assert found.missing == () and not found.complete, "it is rehearsed, not refused"


# ── one function, deterministic, at writing and at the door ─────────────────────────────────────

def test_the_one_function_is_deterministic_and_asked_at_writing_and_at_the_door(
        context, code, tmp_path, monkeypatch):
    from beeverforge.product import cards
    from beeverforge.runtime.temporal import activities as acts

    project = a_project(tmp_path)
    card = written("Every rule is mapped.", needs=[["context:documents/nowhere.md"]],
                   proves=["gate:test"], pin=context.pin)
    reach = reach_of(project, card, code)
    assert contract.validate(card, reach) == contract.validate(card, reach)

    asked: list[str] = []
    real = contract.validate

    def spy(ticket, reach, **kw):
        asked.append("writing" if kw.get("writing") else "door")
        return real(ticket, reach, **kw)

    monkeypatch.setattr(contract, "validate", spy)
    cards.floor(cards.CardDraft(title=card.title, objective=card.objective,
                                done_when=["Every rule is mapped."]), card.raw,
                request="Break the requirement into cards.", conversation="", described=False,
                ready=True, gates=["test: pytest -q"])
    acts._what_stops_it(project, card, Manifest(validate=GATES), code)
    assert asked == ["writing", "door"]


# ── written through the contract: born ready, or not filed ──────────────────────────────────────

def test_the_breakdown_writes_each_criterions_needs_and_the_documents_place(context):
    card = written("Every rule is mapped.", "Every input is named.",
                   needs=[["requirement"], ["context:documents/rule-catalogue.md"]],
                   proves=["gate:test", "new test: tests/test_inputs.py"], pin=context.pin,
                   deliverable_path="docs/rules-analysis.md")

    assert [c.needs for c in card.acceptance_criteria] == [
        ["requirement"], ["context:documents/rule-catalogue.md"]]
    assert card.deliverable_path == "docs/rules-analysis.md"
    assert card.waits_decided is not None


def test_the_floor_of_a_written_card_names_the_reference_that_does_not_resolve(context):
    from beeverforge.product import cards
    from beeverforge.runtime import product_material as pm

    card = written("Every rule is mapped.", needs=[["context:documents/unfiled-rules.md"]],
                   proves=["gate:test"], pin=context.pin)

    problems = cards.floor(cards.CardDraft(title=card.title, objective=card.objective,
                                           done_when=["Every rule is mapped."]), card.raw,
                           request="Break the requirement into cards.", conversation="",
                           described=False, ready=True, gates=["test: pytest -q"],
                           product_reach=pm.reach_in(context.path))

    [problem] = [p for p in problems if p.kind == contract.NEED_UNRESOLVED]
    assert "documents/unfiled-rules.md" in problem and "criterion 1" in problem


def test_a_breakdown_card_that_cannot_be_made_valid_is_not_filed_and_says_which(context):
    """The redraft is bounded: the writer is told which reference does not resolve, and a card that
    still cites it is not filed — the breakdown says which front and why."""
    from beeverforge.product import cards
    from beeverforge.runtime import product_material as pm

    fields = {"title": "Map the rules to the inputs", "objective": "Map them.",
              "acceptance_criteria": ["Every rule is mapped."], "out_of_scope": [],
              "proves_with": ["gate:test"], "needs": [["context:documents/unfiled-rules.md"]],
              "depends_on": [], "cites": 11}
    told: list[str] = []

    def redraft(prompt: str):
        told.append(prompt)
        return dict(fields)   # the writer could not find the document either

    def body_of(f: dict) -> str:
        draft = IssueDraft(**{k: v for k, v in f.items() if k in IssueDraft.model_fields})
        return issue_body(draft, requirement_path=REQUIREMENT_PATH, docs_repo=DOCS_REPO,
                          commit=context.pin, waits_by="tech-lead")

    kept, why = cards.vet_issue(fields, body_of=body_of, source="REQ-0011",
                                rubric=cards.load_rubric(),
                                judge=None, redraft=redraft, gates=["test: pytest -q"],
                                product_reach=pm.reach_in(context.path))

    assert kept is None, "a card whose reference does not resolve is never filed"
    assert told and "documents/unfiled-rules.md" in told[0], "the writer is told which"
    assert "documents/unfiled-rules.md" in why


# ── material pasted in a thread is filed as a document and cited ───────────────────────────────

TABLE = ("The rates, as agreed:\n\n| region | rate |\n|---|---|\n| north | 21% |\n"
         "| south | 13% |\n| islands | 7% |\n")


def test_material_pasted_in_a_comment_is_told_apart_from_a_remark():
    thread = [SimpleNamespace(author="ana", body="Looks good to me.", created_at="2026-11-01"),
              SimpleNamespace(author="ana", body=TABLE, created_at="2026-11-02"),
              SimpleNamespace(author="the-bot", body="_Not started:_ " + TABLE,
                              created_at="2026-11-03")]

    found = contract.pasted(thread, by_the_platform=lambda c: c.author == "the-bot")

    assert [(p.author, p.kind) for p in found] == [("ana", "table")]


def test_a_pasted_table_becomes_a_filed_document_and_a_citation(git_bed, tmp_path, monkeypatch):
    """The requester pasted the rates in a comment, where no run can read them: they are committed
    to the product's documents, and the card cites them by path — through the card's door — so its
    next door finds them in the builder's reach. A comment by anybody else is not their material."""
    from beeverforge.product.authoring import file_document
    from beeverforge.runtime import ready
    from tests.a_product_with_its_context import CONTEXT

    origin = the_git_bed.a_bare_origin(git_bed, CONTEXT, tmp_path / "documents-forge")
    card = parse_ticket_body(id="#31", title="Apply the regional tax rates", repo="acme/shop",
                             body="## Objective\n\nTax each line for its region.\n\n"
                                  "## Acceptance criteria\n\n- Each line is taxed at its "
                                  "region's rate.\n").model_copy(update={"author": "ana"})
    thread = [SimpleNamespace(author="ana", body=TABLE, created_at="2026-11-02T10:00:00+00:00"),
              SimpleNamespace(author="someone-else", body=TABLE.replace("21%", "99%"),
                              created_at="2026-11-02T11:00:00+00:00")]
    edits: list[tuple] = []

    class _Tracker:
        def comments(self, ref):
            return thread

        def get_ticket(self, ref):
            return card

        def update_body(self, ref, body):
            edits.append((ref, body))

    def transition(project, ref, event, *, by="", facts=None, act=None, **kw):
        edits.append(("door", event.name, (facts or {}).get("note", "")))
        if act is not None:
            act()
        return SimpleNamespace(refused="")

    monkeypatch.setattr("beeverforge.lifecycle.transition", transition)

    def filed(label: str, data: bytes, author: str) -> str:
        result = file_document(docs_repo=DOCS_REPO, clone_url=str(origin), name=label, data=data,
                               message=f"pasted by {author}", day="2026-11-02")
        assert result.ok, result.detail
        return result.ref

    monkeypatch.setattr(ready, "_filer", lambda project: filed)   # the documents' own filing,
    paths = ready.file_what_was_pasted(a_project(tmp_path), _Tracker(), card)  # into this origin

    [path] = paths
    assert "21%" in _git(origin, "show", f"main:{path}") and "99%" not in _git(
        origin, "show", f"main:{path}")
    [door, body] = edits
    assert door[:2] == ("door", "EDITED") and "now a document of the product" in door[2]
    assert f"`context:{path}`" in body[1], "the card cites it by its path"
