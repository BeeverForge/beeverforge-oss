"""A description written today can be checked against the code it cites, whatever kind of file.

MEASURED ON A LIVE REFRESH: the renewal described 3 modules afresh, and all 3 came out
`unverifiable` at once. Each cited ONE file with no fingerprint — a migration template, a shell
script and the project's build file. The writer took fingerprints only from the module map's own
source files (`compute_checksums`), while the anchorer accepts a citation to ANY file of the
repository, so every other cited file was recorded with an empty fingerprint. The check reports such
a source as unverifiable for ever (`knowledge/check.py`), and the renewal never describes it again.
A description written that day could not be checked against the code.

THE RULE, held here:
  (a) every cited file that resolved is fingerprinted when the description is written, whatever
      its type: the bytes the citation was read from (`_Anchorer.fingerprint`). This holds for the
      backfill, the renewal and the gate's covering pass, which all author through
      `propose_concepts`; a person's answer the gate records hashed any file already;
  (b) a source that records the commit it was read at, but no fingerprint, gets one from that
      commit's bytes (`git show <commit>:<path>`). The refresh does this before it checks
      (`knowledge/check.py::fingerprint_from_its_commit`), so the check compares with today's bytes
      as usual: unchanged is fresh, moved is stale, and stale is described afresh. A source with no
      commit, or a commit the checkout does not hold, stays unverifiable, and the log says so.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from beeverforge.knowledge.bundle import compute_checksums
from beeverforge.knowledge.check import (
    FRESH,
    STALE,
    UNVERIFIABLE,
    check_concepts,
    fingerprint_from_its_commit,
)
from beeverforge.knowledge.contracts import Concept, ConceptSource, OkfManifest
from beeverforge.knowledge.inventory import take_inventory, write_inventory
from beeverforge.knowledge.okf import read_concepts, write_okf
from beeverforge.onboarding.concepts import propose_concepts
from beeverforge.onboarding.context import RepoSurvey, SurveyedModule
from beeverforge.onboarding.renew import renew_concepts
from tests import the_git_bed
from tests.test_a_module_has_one_description import _NOW, _PROJECT, _harness

git_bed = the_git_bed.git_bed

#: files a module's description may cite that the module map does not read
OTHERS = {"migrations/script.py.mako": "revision = ${up_revision}\n",
          "scripts/e2e.sh": "#!/bin/sh\nset -e\npytest -q\n",
          "pyproject.toml": "[project]\nname = \"acme\"\n",
          "billing/rates.bin": None}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                           "-c", "commit.gpgSign=false", *args], capture_output=True, text=True,
                          check=True).stdout.strip()


def _repo(bed, tmp_path: Path) -> Path:
    """The code below as a repository of one commit, from the bed (`the_git_bed.a_served_tree`)."""
    src = tmp_path / "plain"
    (src / "billing").mkdir(parents=True)
    (src / "billing" / "__init__.py").write_text('"""billing."""\n', encoding="utf-8")
    (src / "billing" / "rules.py").write_text("def charge():\n    return 1\n", encoding="utf-8")
    for rel, text in OTHERS.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            (src / rel).write_bytes(b"\x00\x01\xff rates")
        else:
            (src / rel).write_text(text, encoding="utf-8")
    return the_git_bed.a_served_tree(bed, src, tmp_path / "src")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _survey(repo: Path) -> RepoSurvey:
    return RepoSurvey(repo=str(repo), modules=[SurveyedModule(
        name="billing", path="billing", purpose="billing", purpose_is_folder_name=True, files=2)])


def _answer(*cites: str) -> str:
    return json.dumps({"type": "service", "title": "Billing", "what_it_does": "Charges.",
                       "business_rules": [{"text": "it is built and tested",
                                           "cites": list(cites)}]})


def test_the_cited_files_are_none_of_the_maps_own(git_bed, tmp_path):
    """The premise: none of these is a file the module map fingerprints."""
    mapped = {c.file for c in compute_checksums(_repo(git_bed, tmp_path))}
    assert not set(OTHERS) & mapped, mapped


@pytest.mark.parametrize("cited", ["migrations/script.py.mako:1", "scripts/e2e.sh:3",
                                   "pyproject.toml:2", "billing/rates.bin"])
def test_THE_MEASUREMENT_a_cited_file_of_any_kind_is_fingerprinted_when_written(git_bed, tmp_path, cited):
    repo = _repo(git_bed, tmp_path)
    [concept], _ = propose_concepts(_survey(repo), ask=lambda _p: _answer(cited), budget=1,
                                    commit="c2")
    path = cited.split(":")[0]
    [source] = concept.sources
    assert (source.path, source.fingerprint) == (path, _sha(repo / path))

    bundle = tmp_path / "bundle"
    write_okf(bundle, manifest=OkfManifest(source_commit="c2"), concepts=[concept])
    assert [c.verdict for c in check_concepts(bundle, repo).concepts] == [FRESH]
    (repo / path).write_bytes((repo / path).read_bytes() + b"# moved\n")
    assert [c.verdict for c in check_concepts(bundle, repo).concepts] == [STALE]


def test_a_module_of_one_file_cited_by_nothing_is_fingerprinted_too(git_bed, tmp_path):
    """No citation survived, so the module's own path is the source: a file is hashed, and a
    directory stays what it was (no bytes to hash)."""
    repo = _repo(git_bed, tmp_path)
    one = RepoSurvey(repo=str(repo), modules=[SurveyedModule(
        name="e2e", path="scripts/e2e.sh", purpose="e2e", purpose_is_folder_name=True, files=1)])
    [concept], _ = propose_concepts(one, ask=lambda _p: _answer("scripts/e2e.sh:99"), budget=1,
                                    commit="c2")
    [source] = concept.sources
    assert (source.path, source.fingerprint) == ("scripts/e2e.sh", _sha(repo / "scripts/e2e.sh"))
    [folder], _ = propose_concepts(_survey(repo), ask=lambda _p: _answer("billing/rules.py:99"),
                                   budget=1, commit="c2")
    assert [(s.path, s.fingerprint) for s in folder.sources] == [("billing", "")]


def test_the_renewal_writes_descriptions_it_can_check(git_bed, tmp_path, monkeypatch):
    """The live refresh's own case, through the renewal: what it writes is fresh, not
    unverifiable."""
    repo = _repo(git_bed, tmp_path)
    bundle = tmp_path / "bundle"
    old = Concept(type="service", title="Billing, before", status="draft",
                  generated_by="machine:backfill", generated_at="2026-01-01T00:00:00+00:00",
                  module="billing", what_it_does="as it was",
                  sources=[ConceptSource(path="billing/rules.py", fingerprint="0" * 64,
                                         commit="c1")])
    write_okf(bundle, manifest=OkfManifest(source_commit="c1"), concepts=[old])
    _harness(monkeypatch, {"billing": json.loads(_answer("scripts/e2e.sh:3"))})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    report = check_concepts(bundle, repo)
    assert [(c.title, c.verdict) for c in report.concepts] == [("Billing", FRESH)], report.summary()


# ── (b) a source that names its commit is fingerprinted from that commit ─────────────────────────

def _unfingerprinted(tmp_path: Path, repo: Path, commit: str, *paths: str,
                     module: str = "scripts", name: str = "bundle") -> Path:
    bundle = tmp_path / name
    concept = Concept(type="service", title="Build", status="draft",
                      generated_by="machine:renewal", generated_at="2026-12-15T00:00:00+00:00",
                      module=module, what_it_does="Builds and tests.",
                      sources=[ConceptSource(path=p, commit=commit) for p in paths])
    write_okf(bundle, manifest=OkfManifest(source_commit=commit), concepts=[concept])
    return bundle


def test_a_source_read_at_a_commit_is_fingerprinted_from_that_commits_bytes(git_bed, tmp_path):
    repo = _repo(git_bed, tmp_path)
    head = _git(repo, "rev-parse", "HEAD")
    bundle = _unfingerprinted(tmp_path, repo, head, "scripts/e2e.sh", "pyproject.toml")
    [file] = list((bundle / "concepts").rglob("*.md"))
    body = file.read_text(encoding="utf-8").split("---", 2)[2]
    assert [c.verdict for c in check_concepts(bundle, repo).concepts] == [UNVERIFIABLE]

    assert fingerprint_from_its_commit(bundle, repo) == 2

    [concept] = read_concepts(bundle)
    assert [s.fingerprint for s in concept.sources] == [
        _sha(repo / "scripts/e2e.sh"), _sha(repo / "pyproject.toml")]
    assert file.read_text(encoding="utf-8").split("---", 2)[2] == body, "the prose was touched"
    assert [c.verdict for c in check_concepts(bundle, repo).concepts] == [FRESH]
    assert fingerprint_from_its_commit(bundle, repo) == 0, "done once"


def test_a_file_that_moved_since_that_commit_is_stale_once_fingerprinted(git_bed, tmp_path):
    repo = _repo(git_bed, tmp_path)
    head = _git(repo, "rev-parse", "HEAD")
    bundle = _unfingerprinted(tmp_path, repo, head, "scripts/e2e.sh")
    (repo / "scripts" / "e2e.sh").write_text("#!/bin/sh\npytest -x\n", encoding="utf-8")

    fingerprint_from_its_commit(bundle, repo)

    assert [c.verdict for c in check_concepts(bundle, repo).concepts] == [STALE]


def test_a_source_with_no_commit_or_one_the_checkout_lacks_stays_unverifiable(git_bed, tmp_path, caplog):
    repo = _repo(git_bed, tmp_path)
    for commit in ("", "f" * 40):
        bundle = _unfingerprinted(tmp_path, repo, commit, "scripts/e2e.sh", name=commit or "none")
        with caplog.at_level("INFO"):
            assert fingerprint_from_its_commit(bundle, repo) == 0
        assert [c.verdict for c in check_concepts(bundle, repo).concepts] == [UNVERIFIABLE]
    assert "BEEVERFORGE_OKF_NO_BYTES_AT_ITS_COMMIT" in caplog.text


def test_the_refresh_fingerprints_from_the_commit_before_it_checks(git_bed, tmp_path, monkeypatch):
    """A description the platform wrote, read at a commit, whose file moved since: the refresh
    finds it stale and describes it afresh — where before it was unverifiable, and, written by the
    platform's own pass, owed nothing ever again."""
    repo = _repo(git_bed, tmp_path)
    head = _git(repo, "rev-parse", "HEAD")
    bundle = _unfingerprinted(tmp_path, repo, head, "billing/rules.py", module="billing")
    (repo / "billing" / "rules.py").write_text("def charge():\n    return 2\n", encoding="utf-8")
    asked = _harness(monkeypatch, {"billing": {
        "type": "service", "title": "Billing, read today", "what_it_does": "Charges.",
        "business_rules": [{"text": "it charges twice", "cites": ["billing/rules.py:2"]}]}})

    renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert len(asked) == 1 and "`billing`" in asked[0], asked
    assert [(c.title, c.verdict) for c in check_concepts(bundle, repo).concepts] == [
        ("Billing, read today", FRESH)]


def test_a_round_that_only_fingerprinted_publishes_it(git_bed, tmp_path, monkeypatch):
    """Every description fresh once fingerprinted: the round writes no description, and still
    publishes, or every other reader of the bundle could still not check it."""
    repo = _repo(git_bed, tmp_path)
    head = _git(repo, "rev-parse", "HEAD")
    bundle = _unfingerprinted(tmp_path, repo, head, "billing/rules.py", module="billing")
    write_inventory(bundle, take_inventory(repo, commit="c2", generated_at=_NOW, exclude=bundle))
    asked = _harness(monkeypatch, {})

    got = renew_concepts(_PROJECT, bundle, repo, commit="c2", generated_at=_NOW)

    assert not got.inventoried, "the inventory was already the tree's: only the fingerprint moved"
    assert asked == [] and got.fingerprinted == 1 and got.wrote, got
    assert [c.verdict for c in check_concepts(bundle, repo).concepts] == [FRESH]
