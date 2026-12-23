"""A requirement is marked replaced from its STATUS LINE, never from the words in its text.

`_mark_superseded` used to skip a requirement when "superseded by" appeared anywhere in the file.
On 2026-12-17 a proposed requirement's own "Conflicts raised while drafting" section said another
requirement "is marked as superseded by" a third; the search matched that sentence, the stamp was
skipped in silence, and the new file went in saying `Supersedes: REQ-<old>` while the old one stayed
`proposed` — two live requirements for one scope, and no act left that could set the status.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import pytest

from beeverforge.product.authoring import (
    _mark_superseded,
    _set_status_dropped,
    propose_requirement,
    render_requirement,
)
from beeverforge.product.corpus import SUPERSEDED, load_corpus
from beeverforge.product.role import RequirementDraft
from tests import the_git_bed
from tests.test_product_authoring import DOCS, _Forge

git_bed = the_git_bed.git_bed


def _git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch):
    for key, value in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                       ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(key, value)


def _old(prose: str = "", *, status: str = "proposed") -> str:
    """Requirement 1 as the platform writes it, with `prose` added under its own section."""
    draft = RequirementDraft(title="Monthly close pack", why="finance must close the month",
                             must_be_true=["the close produces the full pack"])
    text = render_requirement(draft, number=1, asked_by="Alice", date="2026-12-01")
    text = text.replace("- **Status:** proposed", f"- **Status:** {status}")
    return text.rstrip("\n") + (f"\n\n## Notes\n\n{prose}\n" if prose else "\n")


def _origin(bed, tmp_path: Path, text: str, *, name: str = "0001-monthly-close-pack.md") -> Path:
    """The documentation repository with requirement 1 in it, from the bed, taking a push to the
    branch it has checked out as the platform's writer makes one."""
    src = the_git_bed.a_repository_with_files(bed, tmp_path / "docs-origin",
                                              {f"requirements/{name}": text})
    _git("config", "receive.denyCurrentBranch", "ignore", cwd=src)
    return src


def _supersede(origin: Path, *, supersedes=(1,)):
    draft = RequirementDraft(title="Month-end pack, revised", why="the close changed",
                             must_be_true=["the close produces the revised pack"],
                             supersedes=list(supersedes))
    return propose_requirement(language="pt-BR", docs_repo=DOCS, clone_url=str(origin),
                               draft=draft, number=2, asked_by="Alice", date="2026-12-17",
                               forge=_Forge())


PROSE = [
    "Requirement 7 is marked as superseded by requirement 9.",
    "The old rule was superseded-by the new one last quarter.",
    "| Item | State |\n|---|---|\n| REQ-7 | Superseded By REQ-9 |",
    '> "this is superseded by the 2027 policy", said the client',
]


@pytest.mark.parametrize("prose", PROSE)
def test_prose_saying_superseded_by_does_not_stop_the_stamp(git_bed, tmp_path, prose):
    origin = _origin(git_bed, tmp_path, _old(prose, status="accepted"))

    res = _supersede(origin)

    assert res.ok, res.detail
    old = _git("show", "main:requirements/0001-monthly-close-pack.md", cwd=origin).stdout
    assert "- **Status:** superseded-by 0002" in old
    assert prose.splitlines()[0] in old, "the person's own sentence was rewritten"
    changed = _git("show", "--name-only", "--format=", "main", cwd=origin).stdout.split()
    assert sorted(changed) == ["requirements/0001-monthly-close-pack.md",
                               "requirements/0002-month-end-pack-revised.md"]
    _git("reset", "-q", "--hard", "main", cwd=origin)  # the push left the work tree behind
    corpus = load_corpus(origin / "requirements")
    assert corpus.by_number(1).status == SUPERSEDED and not corpus.by_number(1).is_live
    assert corpus.by_number(2).is_live
    assert not [f for f in corpus.errors if f.code == "supersede-not-mutual"]


def test_a_requirement_already_replaced_keeps_its_first_stamp(tmp_path):
    folder = tmp_path / "requirements"
    folder.mkdir()
    target = folder / "0001-monthly-close-pack.md"
    target.write_text(_old("it is superseded by something said in prose",
                           status="superseded-by 0003"))

    changed, failed = _mark_superseded(tmp_path, "requirements", [1], by=9)

    assert changed == [] and failed == []
    assert "- **Status:** superseded-by 0003" in target.read_text()
    assert "0009" not in target.read_text()


def test_a_hand_written_status_line_with_a_missing_asterisk_is_read_both_ways(tmp_path):
    folder = tmp_path / "requirements"
    folder.mkdir()
    target = folder / "0001-monthly-close-pack.md"
    target.write_text(_old("superseded by prose").replace("- **Status:** proposed",
                                                          "- Status: accepted"))

    changed, failed = _mark_superseded(tmp_path, "requirements", [1], by=2)

    assert failed == [] and changed == ["requirements/0001-monthly-close-pack.md"]
    assert "- **Status:** superseded-by 0002 (was accepted)" in target.read_text()


def test_a_requirement_named_twice_is_stamped_once_and_not_failed(tmp_path):
    folder = tmp_path / "requirements"
    folder.mkdir()
    target = folder / "0001-monthly-close-pack.md"
    target.write_text(_old("superseded by prose"))

    changed, failed = _mark_superseded(tmp_path, "requirements", [1, 1], by=2)

    assert failed == []
    assert changed == ["requirements/0001-monthly-close-pack.md"]
    assert target.read_text().count("superseded-by 0002") == 1


def test_a_dropped_requirement_is_still_skipped_and_keeps_who_and_why(tmp_path):
    folder = tmp_path / "requirements"
    folder.mkdir()
    dropped, _ = _set_status_dropped(_old("it is superseded by prose"), dropped_by="Alice",
                                     day="2026-12-10", reason="the client left")
    target = folder / "0001-monthly-close-pack.md"
    target.write_text(dropped)

    changed, failed = _mark_superseded(tmp_path, "requirements", [1], by=2)

    assert changed == [] and failed == []
    after = target.read_text()
    assert "- **Status:** dropped" in after
    assert "Alice on 2026-12-10 — the client left" in after
    assert "- **Status:** superseded-by" not in after


def test_a_requirement_with_no_status_line_refuses_the_whole_commit(git_bed, tmp_path, caplog):
    """Prose that says "superseded by" used to turn this into a silent skip; now it is a failure
    the caller can see, and nothing lands."""
    text = "# REQ-0001 — Monthly close pack\n\nIt is marked as superseded by 0009 in prose.\n"
    origin = _origin(git_bed, tmp_path, text)
    before = _git("rev-parse", "main", cwd=origin).stdout

    with caplog.at_level(logging.WARNING, logger="beeverforge.product"):
        res = _supersede(origin)

    assert res.ok is False
    assert _git("rev-parse", "main", cwd=origin).stdout == before
    assert not (origin / "requirements" / "0002-month-end-pack-revised.md").exists()
    assert any("BEEVERFORGE_PRODUCT_SUPERSEDE_NO_STATUS" in r.getMessage() for r in caplog.records)


def test_a_pair_left_half_superseded_is_an_error_naming_both(tmp_path):
    """The state the old skip produced: B's head says `Supersedes: REQ-1`, A's status is still
    `proposed`. The corpus must say so as an error, naming both numbers."""
    folder = tmp_path / "requirements"
    folder.mkdir()
    (folder / "0001-monthly-close-pack.md").write_text(_old("superseded by prose"))
    new = RequirementDraft(title="Month-end pack, revised", why="w", must_be_true=["m"],
                           supersedes=[1])
    (folder / "0002-month-end-pack-revised.md").write_text(render_requirement(new, number=2))

    found = [f for f in load_corpus(folder).errors if f.code == "supersede-not-mutual"]

    assert len(found) == 1 and found[0].level == "error"
    assert "REQ-0001" in found[0].message and "0002" in found[0].message
    assert found[0].path.endswith("0002-month-end-pack-revised.md")


def test_a_bare_superseded_status_names_no_replacement_and_is_stamped(tmp_path):
    """`superseded` with no target is not "already stamped": the reader flags it as an error, and
    the writer gives it the pointer it lacks."""
    folder = tmp_path / "requirements"
    folder.mkdir()
    target = folder / "0001-monthly-close-pack.md"
    target.write_text(_old("a note", status="superseded"))

    changed, failed = _mark_superseded(tmp_path, "requirements", [1], by=4)

    assert failed == [] and changed == ["requirements/0001-monthly-close-pack.md"]
    assert "- **Status:** superseded-by 0004" in target.read_text()
