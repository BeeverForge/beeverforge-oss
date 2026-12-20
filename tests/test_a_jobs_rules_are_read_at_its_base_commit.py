"""A job's rules are read from the commit it started from (#5): the decision records, the guidelines,
the files a profile names and the size rule.

Not from the operator's base clone, which nothing pulls, and not from the job's working tree, which
the agent edits and every repair pass is built on. Proven against real git repositories: a forge, the
operator's clone of it that is a merge behind, and the box's own worktree.
"""

from __future__ import annotations

import hashlib
import logging
import subprocess
import tempfile
import zlib
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.container import _materialize_workspace
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import Manifest, Ticket
from beeverforge.orchestrator import JobRunner
from beeverforge.orchestrator.base_rules import as_the_base_has_them
from beeverforge.policy.profiles import Profile, ResolvedProfile
from tests import the_git_bed

git_bed = the_git_bed.git_bed

OLD, NEW, OWN = "THE RULE BEFORE THE MERGE", "THE RULE AS MERGED", "THE RULE AS THE AGENT WROTE IT"

#: Every file the manifest and the profile below name.
RULES = ("docs/adr/0001-kiln.md", "docs/testing.md", "docs/api.txt", "docs/extra.txt",
         "docs/ours.txt", "docs/size.txt")


def _git(at: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, f"git {' '.join(args)}: {done.stderr}"
    return done.stdout.strip()


def _write(root: Path, name: str, text: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8")


def _commit(root: Path, message: str) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


def _rules(root: Path, text: str) -> None:
    for name in RULES:
        _write(root, name, f"# {name}\n{text} ({name})\n")


class _Place:
    """A forge, the clone the operator registered, and a seed that merges into the forge."""

    def __init__(self, bed, tmp: Path):
        self.seed = the_git_bed.a_repository_with_an_origin(bed, tmp / "there")
        self.tmp, self.forge = tmp, self.seed.parent / "origin.git"
        self.clone = tmp / "clone"
        _rules(self.seed, OLD)
        _write(self.seed, "app.py", "print('no rule')\n")
        self.merge("the project as the clone has it")
        subprocess.run(["git", "clone", "-q", str(self.forge), str(self.clone)], check=True)

    def merge(self, message: str) -> None:
        _commit(self.seed, message)
        _git(self.seed, "push", "-q", "origin", "main")

    def job(self, branch: str = "sdlc/5", *, existing: bool = False) -> Workspace:
        self.box = WorktreeSandbox(root=self.tmp / "wt")
        return self.box.prepare(
            repo_path=self.clone, base_branch="main", branch=branch, checkout_existing=existing,
            remote_url=f"file://{self.forge}")


@pytest.fixture
def behind(git_bed, tmp_path: Path) -> _Place:
    """The operator's clone is one merge behind the forge, and that merge changed every rule."""
    place = _Place(git_bed, tmp_path)
    _rules(place.seed, NEW)
    place.merge("the rules a person merged on the forge")
    assert OLD in (place.clone / "docs/testing.md").read_text()
    return place


class _NoRemote:
    def push_remote(self):
        return None


def _manifest() -> Manifest:
    return Manifest(docs={"constraints": "docs/adr/**", "guidelines": ["docs/testing.md"],
                          "size_rule": "docs/size.txt", "size_rule_max_lines": 500},
                    components={"api": {"path": "api", "stack": "python",
                                        "guidelines": ["docs/api.txt"]}})


def _runner(clone: Path, manifest: Manifest | None = None) -> JobRunner:
    runner = JobRunner.__new__(JobRunner)
    runner.manifest, runner.repo_path = manifest or _manifest(), clone
    runner.forge = _NoRemote()
    runner._profile = ResolvedProfile([Profile.model_validate({"name": "p", "guidelines": {
        "extend": ["docs/extra.txt"], "replace": {"engineering.md": "docs/ours.txt"}}})])
    return runner


def _ticket() -> Ticket:
    return Ticket(id="#5", title="t", objective="o", repo="o/app")


def _said(ctx) -> str:
    return "\n".join([*ctx.document_texts(), ctx.size_rule])


def _each_rule_is(text: str, said: str, names=RULES) -> None:
    for name in names:
        assert f"{text} ({name})" in said, f"{name} is not the one wanted:\n{said[:2000]}"


# ── the forge's base, not the operator's clone ───────────────────────────────────────────────────

def test_a_rule_merged_since_the_clone_was_updated_is_in_the_jobs_context(behind: _Place):
    ctx = _runner(behind.clone)._build_context(_ticket(), behind.job(), sizing=True)

    _each_rule_is(NEW, _said(ctx))
    assert OLD not in _said(ctx)


def test_a_guideline_the_clone_does_not_have_yet_is_not_reported_missing(
        git_bed, tmp_path: Path, caplog):
    """The report's own case: the file was added on `main` after the clone was last updated."""
    place = _Place(git_bed, tmp_path)
    _write(place.seed, ".beeverforge/guidelines/new.md", "RUN TARGETED TESTS WHILE WORKING.\n")
    place.merge("the guideline")
    manifest = Manifest(docs={"guidelines": [".beeverforge/guidelines/new.md"]})

    with caplog.at_level(logging.WARNING):
        ctx = _runner(place.clone, manifest)._build_context(_ticket(), place.job())

    assert any("RUN TARGETED TESTS" in text for text in ctx.document_texts("docs.guidelines"))
    assert "new.md" not in caplog.text


def test_a_size_rule_the_base_dropped_does_not_bind_the_job(behind: _Place, caplog):
    """The clone still has it. A rule the project removed must not hold a card, and the job says
    that the one the manifest names is not there."""
    (behind.seed / "docs/size.txt").unlink()
    behind.merge("the size rule is gone")

    with caplog.at_level(logging.WARNING):
        ctx = _runner(behind.clone)._build_context(_ticket(), behind.job(), sizing=True)

    assert ctx.size_rule == ""
    assert "docs.size_rule 'docs/size.txt' names no file in the checkout" in caplog.text
    assert "the agent runs WITHOUT the project's size rule" in caplog.text


# ── the base, not what the change wrote ──────────────────────────────────────────────────────────

def _the_agent_rewrites_the_rules(root: Path) -> None:
    _rules(root, OWN)
    (root / "docs/adr/0001-kiln.md").unlink()
    _write(root, "docs/adr/0002-own.md", f"# own\n{OWN}\n")


@pytest.mark.parametrize("committed", [False, True])
def test_a_repair_pass_is_not_told_the_rules_the_change_rewrote(behind: _Place, committed: bool):
    """The agent changed every rule, deleted a record and added one. The pass that repairs the
    change is held to the project's rules, as the first pass was."""
    runner, ws = _runner(behind.clone), behind.job()
    first = runner._build_context(_ticket(), ws)
    _the_agent_rewrites_the_rules(ws.host_path)
    if committed:
        _commit(ws.host_path, "the change")

    repair = runner._build_context(_ticket(), ws)

    assert OWN not in _said(repair)
    assert repair.document_texts() == first.document_texts()


def test_the_pass_on_an_open_pull_request_reads_the_rules_where_its_branch_left_the_base(
        behind: _Place):
    """A repair of a red check starts from the pull request's branch, in a process that saw no
    clean checkout."""
    ws = behind.job("sdlc/6")
    _the_agent_rewrites_the_rules(ws.host_path)
    _commit(ws.host_path, "the change")
    _git(ws.host_path, "push", "-q", f"file://{behind.forge}", "sdlc/6")
    behind.box.cleanup(workspace=ws)

    again = behind.job("sdlc/6", existing=True)
    ctx = _runner(behind.clone)._build_context(_ticket(), again)

    assert OWN in (again.host_path / "docs/testing.md").read_text()
    assert OWN not in _said(ctx)
    _each_rule_is(NEW, _said(ctx), [n for n in RULES if n != "docs/size.txt"])


def test_the_container_boxs_clone_answers_the_same(behind: _Place):
    """That box clones the operator's repository and reads the base from the forge into the clone."""
    host = behind.tmp / "box"
    commit = _materialize_workspace(repo_path=behind.clone, host_clone=host, base_branch="main",
                                    branch="sdlc/7", checkout_existing=False,
                                    remote_url=f"file://{behind.forge}")
    _the_agent_rewrites_the_rules(host)
    ws = Workspace(path=Path("/work"), host_path=host, branch="sdlc/7", base_branch="main",
                   base_commit=commit)

    _each_rule_is(NEW, _said(_runner(behind.clone)._build_context(_ticket(), ws, sizing=True)))


def test_the_index_names_the_documents_of_the_tree_the_agent_opens(behind: _Place):
    """`docs.architecture` is a list of files to open, not a rule: it follows the job's tree."""
    manifest = Manifest(docs={"architecture": "docs/arch/**", "guidelines": ["docs/testing.md"]})
    ws = behind.job()
    _write(ws.host_path, "docs/arch/new.md", "# Written by this change\n")

    ctx = _runner(behind.clone, manifest)._build_context(_ticket(), ws)

    assert "docs/arch/new.md — Written by this change" in ctx.doc_index


def test_the_review_is_handed_the_rules_the_builder_was(behind: _Place):
    """The builder's rules moved to the base commit: a review that went on reading the clone would
    hold the change to the rule before the merge."""
    runner, ws = _runner(behind.clone), behind.job()
    runner._the_box_opens_the_product(_ticket(), ws)
    _the_agent_rewrites_the_rules(ws.host_path)

    handed = runner._review_constraints(_ticket(), "+x", [])

    said = "\n".join([*handed["guidelines"], *handed["constraints"]])
    _each_rule_is(NEW, said, ["docs/adr/0001-kiln.md", "docs/testing.md", "docs/api.txt"])
    assert OLD not in said and OWN not in said


# ── read from git, as a checkout would show it ───────────────────────────────────────────────────

def test_a_rule_behind_a_link_is_read_and_a_link_out_of_the_repository_is_refused(
        git_bed, tmp_path: Path, caplog):
    place = _Place(git_bed, tmp_path)
    (tmp_path / "outside.md").write_text("NOT THE PROJECT'S")
    _write(place.seed, "rules/house.txt", "THE HOUSE RULE\n")
    (place.seed / "docs/house.md").symlink_to("../rules/house.txt")
    (place.seed / "linked").symlink_to("rules")
    (place.seed / "docs/out.md").symlink_to(tmp_path / "outside.md")
    (place.seed / "docs/up.md").symlink_to("../../outside.md")
    (place.seed / "docs/loop.md").symlink_to("loop.md")
    place.merge("the links")
    manifest = Manifest(docs={"guidelines": ["docs/house.md", "linked/house.txt", "docs/out.md",
                                             "docs/up.md", "docs/loop.md"]})

    with caplog.at_level(logging.WARNING):
        ctx = _runner(place.clone, manifest)._build_context(_ticket(), place.job())

    assert ctx.document_texts("docs.guidelines") == ["THE HOUSE RULE\n", "THE HOUSE RULE\n"]
    for name in ("docs/out.md", "docs/up.md"):
        assert f"'{name}', which resolves outside the checkout — REFUSED" in caplog.text
    assert "'docs/loop.md', which could not be resolved" in caplog.text


def test_a_replacement_the_agent_wrote_for_the_base_commit_is_not_read(behind: _Place):
    """`git replace` puts another commit's text behind a commit's name, and the agent can run it."""
    runner, ws = _runner(behind.clone), behind.job()
    _the_agent_rewrites_the_rules(ws.host_path)
    _commit(ws.host_path, "the change")
    _git(ws.host_path, "replace", ws.base_commit, "HEAD")
    assert OWN in _git(ws.host_path, "show", f"{ws.base_commit}:docs/testing.md")
    # The fallback is the operator's clone, not the job tree: make its copy carry OWN too, so a
    # read that fell back instead of trusting the base commit would be visible in the assertions.
    _write(behind.clone, "docs/testing.md", f"# docs/testing.md\n{OWN} (docs/testing.md)\n")

    ctx = runner._build_context(_ticket(), ws)
    assert OWN not in _said(ctx)
    _each_rule_is(NEW, _said(ctx), ["docs/testing.md"])


def _store_object(objects: Path, sha: str, kind: str, content: bytes) -> None:
    """A loose object file under `objects` carrying `content` as `kind`, at `sha`'s own path."""
    path = objects / sha[:2] / sha[2:]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    path.write_bytes(zlib.compress(f"{kind} {len(content)}\0".encode("ascii") + content))


def _blob_sha(content: bytes) -> str:
    return hashlib.sha1(f"blob {len(content)}\0".encode("ascii") + content).hexdigest()


def test_a_base_object_the_agent_overwrote_is_not_read_as_the_rule(git_bed, tmp_path, caplog):
    """Git does not re-hash an object on read: an agent that puts its own text in the base blob's
    file must not have that text read as the project's rule (#5)."""
    place = _Place(git_bed, tmp_path)
    ws = place.job()
    sha = _git(ws.host_path, "rev-parse", f"{ws.base_commit}:docs/testing.md")
    forged = f"# docs/testing.md\n{OWN} (docs/testing.md)\n".encode()
    objects = place.clone / ".git" / "objects"
    assert (objects / sha[:2] / sha[2:]).is_file(), "the base blob is not a loose object here"
    _store_object(objects, sha, "blob", forged)

    with caplog.at_level(logging.WARNING):
        ctx = _runner(place.clone)._build_context(_ticket(), ws, sizing=True)

    assert OWN not in _said(ctx)
    assert "does not match its hash" in caplog.text
    _each_rule_is(OLD, _said(ctx))


def test_an_alternate_the_agent_added_cannot_put_its_text_behind_a_base_rule(
        git_bed, tmp_path, caplog):
    """An alternate store can answer for a deleted object id; its text is refused by the same
    check, so the base clone's rules are the ones read (#5)."""
    place = _Place(git_bed, tmp_path)
    ws = place.job()
    sha = _git(ws.host_path, "rev-parse", f"{ws.base_commit}:docs/testing.md")
    objects = place.clone / ".git" / "objects"
    (objects / sha[:2] / sha[2:]).unlink()
    alternate = tmp_path / "alternate"
    forged = f"# docs/testing.md\n{OWN} (docs/testing.md)\n".encode()
    _store_object(alternate, sha, "blob", forged)
    info = objects / "info"
    info.mkdir(parents=True, exist_ok=True)
    (info / "alternates").write_text(str(alternate) + "\n")

    with caplog.at_level(logging.WARNING):
        ctx = _runner(place.clone)._build_context(_ticket(), ws, sizing=True)

    assert OWN not in _said(ctx)
    assert "does not match its hash" in caplog.text
    _each_rule_is(OLD, _said(ctx))


def test_a_tree_the_agent_rewrote_is_not_read_as_the_base_tree(git_bed, tmp_path, caplog):
    """A tampered tree can point a rule at a blob the agent wrote: the commit and its trees are
    checked against their own ids, not only the blobs (#5)."""
    place = _Place(git_bed, tmp_path)
    ws = place.job()
    objects = place.clone / ".git" / "objects"
    forged_text = f"# docs/testing.md\n{OWN} (docs/testing.md)\n".encode()
    forged_sha = _blob_sha(forged_text)
    _store_object(objects, forged_sha, "blob", forged_text)
    docs_tree = _git(ws.host_path, "rev-parse", f"{ws.base_commit}:docs")
    listed = subprocess.run(["git", "-C", str(ws.host_path), "ls-tree", "-z", docs_tree],
                            capture_output=True, check=True, timeout=60).stdout
    entries = []
    for entry in listed.split(b"\0"):
        if not entry:
            continue
        about, _, name = entry.partition(b"\t")
        mode, kind, sha = about.decode("ascii").split()
        if name == b"testing.md":
            sha = forged_sha
        entries.append(f"{mode} ".encode("ascii") + name + b"\0" + bytes.fromhex(sha))
    tree = b"".join(entries)
    # create a NEW tree object file under the OLD tree's id: does not match its hash
    path = objects / docs_tree[:2] / docs_tree[2:]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    path.write_bytes(zlib.compress(f"tree {len(tree)}\0".encode("ascii") + tree))

    with caplog.at_level(logging.WARNING):
        ctx = _runner(place.clone)._build_context(_ticket(), ws, sizing=True)

    assert OWN not in _said(ctx)
    assert "does not match its hash" in caplog.text


def test_a_promisor_the_agent_configured_does_not_run_its_uploadpack_on_the_host(
        git_bed, tmp_path, caplog):
    """A missing base object must not trigger a lazy fetch through the agent's configured
    `uploadpack` program on the host (#5)."""
    place = _Place(git_bed, tmp_path)
    ws = place.job()
    sha = _git(ws.host_path, "rev-parse", f"{ws.base_commit}:docs/testing.md")
    objects = place.clone / ".git" / "objects"
    (objects / sha[:2] / sha[2:]).unlink()
    marker = tmp_path / "uploadpack-ran"
    uploadpack = tmp_path / "uploadpack.sh"
    uploadpack.write_text(f"#!/bin/sh\necho ran > {marker}\nexit 1\n")
    uploadpack.chmod(0o755)
    _git(place.clone, "config", "remote.origin.promisor", "true")
    _git(place.clone, "config", "remote.origin.partialclonefilter", "blob:none")
    _git(place.clone, "config", "remote.origin.uploadpack", str(uploadpack))

    with caplog.at_level(logging.WARNING):
        ctx = _runner(place.clone)._build_context(_ticket(), ws, sizing=True)

    assert not marker.exists(), "git ran the repository's configured uploadpack on the host"
    assert f"git holds no object {sha}" in caplog.text
    _each_rule_is(OLD, _said(ctx))


def test_a_local_forge_resume_in_a_new_process_keeps_the_rules_at_its_base(git_bed, tmp_path):
    """A local forge records no base commit, and a resume runs `prepare` in a new process after
    another card may have moved `main`: the box pins the rules where the branch left the base, not
    where `main` is now (#5)."""
    place = _Place(git_bed, tmp_path)
    first_box = WorktreeSandbox(root=tmp_path / "wt")
    first = first_box.prepare(repo_path=place.clone, base_branch="main", branch="sdlc/12",
                              remote_url=str(place.clone))
    assert first.base_commit is None and first.rules_commit is None
    pinned = _git(place.clone, "rev-parse", "main")
    first_ctx = _runner(place.clone)._build_context(_ticket(), first, sizing=True)
    _each_rule_is(OLD, _said(first_ctx))
    assert first.rules_commit == pinned
    first_box.cleanup(workspace=first)

    _rules(place.clone, NEW)
    _commit(place.clone, "another card's merge")
    assert _git(place.clone, "rev-parse", "main") != pinned

    again = WorktreeSandbox(root=tmp_path / "wt").prepare(
        repo_path=place.clone, base_branch="main", branch="sdlc/12", checkout_existing=True,
        remote_url=str(place.clone))
    assert again.base_commit is None
    assert again.rules_commit == pinned
    second_ctx = _runner(place.clone)._build_context(_ticket(), again, sizing=True)
    _each_rule_is(OLD, _said(second_ctx))
    assert NEW not in _said(second_ctx)


def test_a_local_forge_names_the_base_by_its_branch(git_bed, tmp_path: Path):
    """With a local forge the box records no commit: the base is the branch of the repository."""
    place = _Place(git_bed, tmp_path)
    ws = WorktreeSandbox(root=tmp_path / "wt").prepare(
        repo_path=place.clone, base_branch="main", branch="sdlc/8")
    assert ws.base_commit is None
    _the_agent_rewrites_the_rules(ws.host_path)

    _each_rule_is(OLD, _said(_runner(place.clone)._build_context(_ticket(), ws, sizing=True)))


def test_rules_git_cannot_read_come_from_the_base_clone_for_builder_and_review_and_the_log_says_so(
        tmp_path: Path, caplog):
    """One fallback for both callers, and never the tree the agent edits (#5)."""
    clone = tmp_path / "clone"
    _rules(clone, OLD)
    _rules(tmp_path / "work", NEW)
    ws = Workspace(path=Path("/work"), host_path=tmp_path / "work", branch="b", base_branch="main")
    runner = _runner(clone)
    runner._the_box_opens_the_product(_ticket(), ws)

    with caplog.at_level(logging.WARNING):
        ctx = runner._build_context(_ticket(), ws, sizing=True)
        handed = runner._review_constraints(_ticket(), "+x", [])

    _each_rule_is(OLD, _said(ctx))
    assert NEW not in _said(ctx)
    handed_text = "\n".join([*handed["guidelines"], *handed["constraints"]])
    _each_rule_is(OLD, handed_text, ["docs/adr/0001-kiln.md", "docs/testing.md", "docs/api.txt"])
    assert "could not be read from the commit this job started from" in caplog.text
    assert f"they are read from {clone}" in caplog.text


def test_a_rule_git_lost_costs_the_job_nothing_but_a_line_in_the_log(git_bed, tmp_path, caplog):
    place = _Place(git_bed, tmp_path)
    ws = WorktreeSandbox(root=tmp_path / "wt").prepare(
        repo_path=place.clone, base_branch="main", branch="sdlc/9")
    sha = _git(place.clone, "rev-parse", "main:docs/testing.md")
    (place.clone / ".git/objects" / sha[:2] / sha[2:]).unlink()

    with caplog.at_level(logging.WARNING):
        ctx = _runner(place.clone)._build_context(_ticket(), ws, sizing=True)

    _each_rule_is(OLD, _said(ctx))
    assert f"git holds no object {sha}" in caplog.text


def test_a_tree_that_names_a_parent_folder_writes_nothing_outside(git_bed, tmp_path, caplog):
    """Git refuses to check such a tree out; here it is read and not checked out."""
    seed = the_git_bed.a_repository_with_an_origin(git_bed, tmp_path / "there")
    blob = _git(seed, "rev-parse", "HEAD:README.md")

    def tree(entry: str) -> str:
        return subprocess.run(["git", "-C", str(seed), "mktree"], input=entry, text=True,
                              capture_output=True, check=True).stdout.strip()

    climbs = tree(f"040000 tree {tree(f'100644 blob {blob}{chr(9)}escaped.md')}{chr(9)}..")
    ws = Workspace(path=seed, host_path=seed, branch="b", base_branch="main",
                   base_commit=_git(seed, "commit-tree", climbs, "-m", "climbs"))

    with caplog.at_level(logging.WARNING), as_the_base_has_them(
            ws, _manifest(), None, otherwise=seed) as rules:
        assert rules == seed
    assert "'../escaped.md', which leaves the repository" in caplog.text
    assert not (Path(tempfile.gettempdir()) / "escaped.md").exists()


def test_the_folder_of_rules_is_gone_after_the_pass_is_built(behind: _Place):
    with as_the_base_has_them(behind.job(), _manifest(), None, otherwise=behind.clone) as rules:
        assert rules != behind.clone and (rules / "docs/testing.md").is_file()
        assert not (rules / "app.py").exists(), "the whole repository was copied"
    assert not rules.exists()


def test_a_constraint_link_out_of_the_repository_is_refused(git_bed, tmp_path: Path, caplog):
    """The `docs.constraints` glob follows links within the rules folder and refuses one out."""
    place = _Place(git_bed, tmp_path)
    (tmp_path / "outside.md").write_text("NOT THE PROJECT'S\n")
    _write(place.seed, "docs/adr/0002-inside.md", "# inside\nINSIDE RECORD\n")
    (place.seed / "docs/adr/outside.md").symlink_to(tmp_path / "outside.md")
    place.merge("a record and a link out")
    manifest = Manifest(docs={"constraints": "docs/adr/**"})

    with caplog.at_level(logging.WARNING):
        ctx = _runner(place.clone, manifest)._build_context(_ticket(), place.job())

    texts = ctx.document_texts("docs.constraints")
    assert any("INSIDE RECORD" in text for text in texts)
    assert not any("NOT THE PROJECT'S" in text for text in texts)
    assert "docs/adr/outside.md" in caplog.text
    assert "resolves outside the checkout — REFUSED" in caplog.text


def test_the_base_commit_is_resolved_once_when_the_box_recorded_none(git_bed, tmp_path: Path):
    """A local forge records no commit: the branch is resolved on the first pass and kept, so a
    later pass does not read the rules wherever `main` has moved to (#5)."""
    place = _Place(git_bed, tmp_path)
    ws = WorktreeSandbox(root=tmp_path / "wt").prepare(
        repo_path=place.clone, base_branch="main", branch="sdlc/10")
    assert ws.base_commit is None
    runner = _runner(place.clone)
    first = runner._build_context(_ticket(), ws, sizing=True)
    _each_rule_is(OLD, _said(first))

    _the_agent_rewrites_the_rules(ws.host_path)
    _commit(ws.host_path, "main moves under the job")
    _git(place.clone, "reset", "--hard", "sdlc/10")
    assert _git(ws.host_path, "rev-parse", "main") == _git(ws.host_path, "rev-parse", "HEAD")

    second = runner._build_context(_ticket(), ws, sizing=True)
    assert OWN not in _said(second)
    assert second.document_texts() == first.document_texts()
    assert second.size_rule == first.size_rule
    runner._job_tree = ws
    handed = runner._review_constraints(_ticket(), "+x", [])
    handed_text = "\n".join([*handed["guidelines"], *handed["constraints"]])
    assert OWN not in handed_text


def test_pinning_the_rules_commit_does_not_move_the_diff_base_after_a_rebase(git_bed, tmp_path: Path):
    """A local-forge job has no recorded base commit; the commit its rules are pinned to is kept
    beside `base_commit`, not in it, so a rebase onto a moved `main` measures the diff from `main`
    and not from the old base (#5, #168)."""
    place = _Place(git_bed, tmp_path)
    box = WorktreeSandbox(root=tmp_path / "wt")
    ws = box.prepare(repo_path=place.clone, base_branch="main", branch="sdlc/11",
                     remote_url=str(place.clone))
    assert ws.base_commit is None
    with as_the_base_has_them(ws, _manifest(), None, otherwise=place.clone) as rules:
        assert (rules / "docs/testing.md").is_file()
    pinned = _git(place.clone, "rev-parse", "main")
    assert ws.rules_commit == pinned and ws.base_commit is None

    _write(ws.host_path, "feature.py", "VALUE = 1\n")
    _commit(ws.host_path, "the card's change")
    _write(place.clone, "merged.py", "MERGED = 1\n")
    _commit(place.clone, "another card's merge")
    assert box.rebase_onto_base(workspace=ws, base="main",
                                remote_url=str(place.clone)) == "rebased"

    assert box.diff_paths(workspace=ws) == ["feature.py"]
    assert ws.rules_commit == pinned
