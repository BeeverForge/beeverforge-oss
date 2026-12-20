"""What a job wrote in a repository never reaches the platform's own git there (#400, items 5 to 7).

THREE REPOSITORIES THE PLATFORM RUNS GIT IN, AND A JOB CAN WRITE, on the worktree box:

  * THE CACHE'S SERVED CHECKOUT. Its `.git/config` was a hardlink of the hidden master's, so a job
    that wrote it in place wrote the configuration the master's next credentialed fetch reads.
  * THE LOCAL FORGE'S, the person's own: its merges, rebases and diffs ran there with the worker's
    environment, and a program named there could write the diff a pull request is judged by.
  * A PROPOSAL'S CHECKOUT: the proof runs the repository's own commands in a linked worktree of
    it, and the proposal was then committed and pushed there, credential in hand.

Planted for real, with the programs and the two https servers of the rebase's proof.
"""

from __future__ import annotations

import ast
import os
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from beeverforge.adapters.forge.local import LocalForge
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.onboarding.history import read_history
from beeverforge.onboarding.propose_manifest import clone_for_proposal, propose
from beeverforge.runtime import repo_cache
from beeverforge.runtime.repo_cache import RepoCache, SparseRepoCache
from tests import the_git_bed
from tests.test_744_a_platform_credential_never_asks_the_operators_helper import _serve
from tests.test_744_every_credentialed_host_call_clears_the_helper import _backend
from tests.test_a_rebase_before_merge_never_reads_what_the_job_wrote_in_its_git_directory import (
    HOOKS,
    TOKEN,
    _commit,
    _git,
    _plant,
    _ran,
    forge_and_thief,  # noqa: F401 — a fixture
)
from tests.the_tree_read_once import parsed

git_bed = the_git_bed.git_bed

BRANCH = the_git_bed.CARD_BRANCH
CACHES = pytest.mark.parametrize("cache", [RepoCache, SparseRepoCache], ids=["whole", "sparse"])


class Written(NamedTuple):
    """A repository a job can write, named as `_plant` reads a job."""

    files: Path
    git_dir: Path
    forge: Path
    decoy: Path
    root: Path


@pytest.fixture
def side(tmp_path, monkeypatch, git_bed):
    """A forge, the `seed` that pushes to it, a person's clone of it, and a decoy."""
    monkeypatch.setenv("BEEVERFORGE_FORGE_TOKEN", TOKEN)
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    where = the_git_bed.a_hosted_door(git_bed, tmp_path / "forge-side")
    _git(where / "seed", "switch", "-q", "main")
    decoy = the_git_bed.a_hosted_door(git_bed, tmp_path / "decoy-side") / "forge.git"
    return Written(where / "myapp", where / "myapp" / ".git", where / "forge.git", decoy, tmp_path)


def _the_base_moves(side: Written) -> str:
    tip = _commit(side.forge.parent / "seed", {"newer.txt": "the forge's\n"}, "newer")
    _git(side.forge.parent / "seed", "push", "-q", str(side.forge), "main")
    return tip


def _in_place(config: Path, text: str) -> None:
    """As a job's own program writes: into the file, where git would put a new one in its place."""
    with config.open("a", encoding="utf-8") as there:
        there.write(text)


def _master(root: Path) -> Path:
    return root / repo_cache._MASTERS_DIRNAME / "p"


def _collect_proposal_calls(node, rel, proposes, makers, callers, clones, historical, frame=None):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        frame = node.name
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        name = node.func.id
        if name in proposes:
            callers.add((rel, frame))
        if name in makers:
            clones.add((rel, frame))
            if any(kw.arg == "history" and isinstance(kw.value, ast.Constant)
                   and kw.value.value is True for kw in node.keywords):
                historical.add((rel, frame))
    for child in ast.iter_child_nodes(node):
        _collect_proposal_calls(child, rel, proposes, makers, callers, clones, historical, frame)


@pytest.mark.whole_tree
def test_every_propose_caller_clones_its_checkout_without_history():
    """Every caller of `propose_manifest.propose` takes its checkout from `clone_for_proposal`
    without `history`; the one `history=True` clone is `onboard._backfill`, which never calls
    `propose`."""
    root = Path(__file__).resolve().parents[1]
    callers, clones, historical = set(), set(), set()
    for path in sorted((root / "beeverforge").rglob("*.py")):
        tree = parsed(path)
        proposes, makers = set(), set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.ImportFrom)
                    and node.module == "beeverforge.onboarding.propose_manifest"):
                for alias in node.names:
                    if alias.name == "propose":
                        proposes.add(alias.asname or alias.name)
                    if alias.name == "clone_for_proposal":
                        makers.add(alias.asname or alias.name)
        if not proposes:
            continue
        _collect_proposal_calls(tree, path.relative_to(root).as_posix(), proposes, makers,
                                callers, clones, historical)
    assert callers, "no propose caller was found"
    assert callers <= clones, ("propose callers whose function makes no clone_for_proposal call: "
                               f"{sorted(callers - clones)}")
    assert not (callers & historical), (
        f"a propose caller clones with history=True: {sorted(callers & historical)}")
    assert historical == {("beeverforge/onboarding/onboard.py", "_backfill")}, sorted(historical)


# ── the repository cache ────────────────────────────────────────────────────────────────────────

@CACHES
def test_a_rewrite_a_job_wrote_in_the_served_checkout_never_reaches_the_masters_fetch(side, cache):
    root = side.root / "cache"
    served = cache(root=root).sync("p", str(side.forge), "main")
    _in_place(served / ".git" / "config", f'[url "{side.decoy}"]\n\tinsteadOf = {side.forge}\n')
    moved = _the_base_moves(side)

    again = cache(root=root).sync("p", str(side.forge), "main")

    assert _git(again, "rev-parse", "HEAD") == moved
    assert "insteadOf" not in (_master(root) / ".git" / "config").read_text()


@CACHES
def test_a_snapshot_shares_the_objects_and_the_files_and_nothing_else_of_git(side, cache):
    root = side.root / "cache"
    served = cache(root=root).sync("p", str(side.forge), "main")

    shared = {str(f.relative_to(served)) for f in served.rglob("*")
              if f.is_file() and f.stat().st_nlink > 1}

    assert "README.md" in shared and any(f.startswith(".git/objects/") for f in shared)
    assert [f for f in shared if f.startswith(".git/") and not f.startswith(".git/objects/")] == []
    assert _git(served, "status", "--porcelain") == ""


@CACHES
def test_a_master_whose_configuration_an_earlier_version_shared_is_cloned_again_once(side, cache):
    root = side.root / "cache"
    served = cache(root=root).sync("p", str(side.forge), "main")
    (served / ".git" / "config").unlink()
    os.link(_master(root) / ".git" / "config", served / ".git" / "config")
    _in_place(served / ".git" / "config", f'[url "{side.decoy}"]\n\tinsteadOf = {side.forge}\n')
    moved = _the_base_moves(side)

    assert _git(cache(root=root).sync("p", str(side.forge), "main"), "rev-parse", "HEAD") == moved
    kept = _master(root).stat().st_ino
    moved = _the_base_moves_again(side)
    assert _git(cache(root=root).sync("p", str(side.forge), "main"), "rev-parse", "HEAD") == moved
    assert _master(root).stat().st_ino == kept, "cloned again when nothing was shared"


def _the_base_moves_again(side: Written) -> str:
    tip = _commit(side.forge.parent / "seed", {"newest.txt": "once more\n"}, "newest")
    _git(side.forge.parent / "seed", "push", "-q", str(side.forge), "main")
    return tip


@CACHES
def test_a_master_cloned_before_the_configuration_was_copied_is_cloned_again_once(side, cache):
    """A version before #400 linked the configuration; a later rewrite by rename breaks the link
    and leaves what a job planted, at nlink 1, in a master with no mark of a clone after #400."""
    root = side.root / "cache"
    cache(root=root).sync("p", str(side.forge), "main")
    master = _master(root)
    (master / ".git" / repo_cache._OWN_CONFIGURATION_MARK).unlink()
    _in_place(master / ".git" / "config",
              f'[url "{side.decoy}"]\n\tinsteadOf = {side.forge}\n')
    moved = _the_base_moves(side)

    again = cache(root=root).sync("p", str(side.forge), "main")

    assert _git(again, "rev-parse", "HEAD") == moved
    assert "insteadOf" not in (master / ".git" / "config").read_text()
    kept = master.stat().st_ino
    moved = _the_base_moves_again(side)
    assert _git(cache(root=root).sync("p", str(side.forge), "main"), "rev-parse", "HEAD") == moved
    assert master.stat().st_ino == kept, "cloned again when it was already marked"


@CACHES
def test_a_snapshot_copies_the_object_metadata_beside_the_objects(side, cache):
    """`objects/info` names and describes objects (alternates, commit-graph); it is not object
    content, and a job writing it in place must not reach the master."""
    root = side.root / "cache"
    cache(root=root).sync("p", str(side.forge), "main")
    master = _master(root)
    info = master / ".git" / "objects" / "info"
    info.mkdir(exist_ok=True)
    alternates = info / "alternates"
    alternates.write_text("")
    _the_base_moves(side)

    again = cache(root=root).sync("p", str(side.forge), "main")

    assert _git(again, "rev-parse", "HEAD")
    copied = again / ".git" / "objects" / "info" / "alternates"
    assert copied.read_text() == "" and copied.stat().st_nlink == 1
    _in_place(copied, f"{side.decoy}\n")
    assert alternates.read_text() == ""


def test_the_head_the_cache_reads_is_read_in_the_scrubbed_environment(side, monkeypatch):
    from beeverforge.adapters.sandbox.worktree import _scrubbed_env

    seen = []
    real = repo_cache._git

    def spy(args, cwd=None, env=None, base=None):
        if args == ["rev-parse", "HEAD"]:
            seen.append(base)
        return real(args, cwd=cwd, env=env, base=base)

    monkeypatch.setattr(repo_cache, "_git", spy)

    assert repo_cache._head(side.files) == _git(side.files, "rev-parse", "HEAD")
    assert seen == [_scrubbed_env()]


def test_a_program_named_in_the_served_checkout_neither_sees_a_credential_nor_says_it_is_clean(
        side, monkeypatch):
    cache = RepoCache(root=side.root / "cache")
    served = cache.sync("p", str(side.forge), "main")
    ran = _plant(side._replace(files=served, git_dir=served / ".git"), monkeypatch)
    blind = side.root / "nothing-changed"
    blind.write_text("#!/bin/sh\nprintf 'token\\0'\n")
    blind.chmod(0o755)
    _git(served, "config", "core.fsmonitor", str(blind))
    _git(served, "config", "core.fsmonitorHookVersion", "2")
    subprocess.run(["git", "-C", str(served), "status"], capture_output=True, check=True)
    # of the same length, so that git must read it, through the filter, to tell it changed
    committed = (served / "README.md").read_text()
    (served / "README.md").write_text(committed.swapcase())
    ran.write_text("")

    again = cache.sync("p", str(side.forge), "main")

    assert (again / "README.md").read_text() == committed != committed.swapcase()
    assert _ran(ran) == {"clean": {""}}


@CACHES
def test_a_snapshot_copies_the_attributes_and_lfs_configuration_beside_its_git(side, cache):
    """`.gitattributes` and `.lfsconfig` name filters and an LFS address git reads from the
    working tree on the master's next reset; a job's in-place write in the served tree must not
    reach them."""
    seed = side.forge.parent / "seed"
    config = {"gitattributes": "*.txt text\n", "lfsconfig": "[lfs]\n\turl = https://lfs.example\n"}
    _commit(seed, {".gitattributes": config["gitattributes"], ".lfsconfig": config["lfsconfig"]},
            "the repository's git configuration")
    _git(seed, "push", "-q", str(side.forge), "main")
    root = side.root / "cache"
    served = cache(root=root).sync("p", str(side.forge), "main")
    master = _master(root)

    for name, key in ((".gitattributes", "gitattributes"), (".lfsconfig", "lfsconfig")):
        assert (served / name).stat().st_nlink == 1
        _in_place(served / name, "# the job's\n")
        assert (master / name).read_text() == config[key]


@CACHES
def test_the_masters_reset_runs_a_filter_the_repository_names_with_no_credential(
        side, monkeypatch, cache):
    """A filter named in the repository's own `.gitattributes` may run while the master resets,
    as Git LFS does, but it sees no worker credential."""
    root = side.root / "cache"
    seed = side.forge.parent / "seed"
    _commit(seed, {".gitattributes": "secret.txt filter=planted\n", "secret.txt": "one\n"},
            "a filtered file")
    _git(seed, "push", "-q", str(side.forge), "main")
    cache(root=root).sync("p", str(side.forge), "main")
    ran = side.root / "ran"
    smudge = side.root / "smudge"
    smudge.write_text(f"#!/bin/sh\necho \"smudge:$BEEVERFORGE_FORGE_TOKEN\" >> '{ran}'\ncat\n")
    smudge.chmod(0o755)
    global_config = side.root / "gitconfig"
    global_config.write_text("[user]\n\tname = test\n\temail = test@example.invalid\n"
                             "[commit]\n\tgpgsign = false\n"
                             f"[filter \"planted\"]\n\tclean = cat\n\tsmudge = {smudge}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_config))
    moved = _commit(seed, {"secret.txt": "two\n"}, "the filtered file moves")
    _git(seed, "push", "-q", str(side.forge), "main")

    again = cache(root=root).sync("p", str(side.forge), "main")

    assert _git(again, "rev-parse", "HEAD") == moved
    assert _ran(ran) == {"smudge": {""}}


def test_the_masters_clone_runs_a_filter_the_repository_names_with_no_credential(side,
                                                                                 monkeypatch):
    """A filter named in the repository's own `.gitattributes` may run while the master is cloned,
    as Git LFS does, but it sees no worker credential."""
    seed = side.forge.parent / "seed"
    _commit(seed, {".gitattributes": "secret.txt filter=planted\n", "secret.txt": "one\n"},
            "a filtered file")
    _git(seed, "push", "-q", str(side.forge), "main")
    ran = side.root / "ran"
    smudge = side.root / "smudge"
    smudge.write_text(f"#!/bin/sh\necho \"smudge:$BEEVERFORGE_FORGE_TOKEN\" >> '{ran}'\ncat\n")
    smudge.chmod(0o755)
    global_config = side.root / "gitconfig"
    global_config.write_text("[user]\n\tname = test\n\temail = test@example.invalid\n"
                             "[commit]\n\tgpgsign = false\n"
                             f"[filter \"planted\"]\n\tclean = cat\n\tsmudge = {smudge}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_config))

    served = RepoCache(root=side.root / "cache").sync("p", str(side.forge), "main")

    assert served is not None and (served / "secret.txt").read_text() == "one\n"
    assert _ran(ran) == {"smudge": {""}}


@pytest.mark.parametrize("level", ["user", "system"])
@CACHES
def test_the_caches_credentialed_calls_read_no_user_or_system_git_config(
        side, cache, forge_and_thief, monkeypatch, level):  # noqa: F811
    """A rewrite a job wrote in the user's or the system's git configuration cannot send the
    cache's credential anywhere but the forge (#400): its remote probe, its fetch and its clone."""
    (port, at_the_forge, _), (thief, at_the_thief, _) = (forge_and_thief["forge"],
                                                         forge_and_thief["thief"])
    public = f"https://127.0.0.1:{port}/o/r.git"
    url = f"https://x-access-token:{TOKEN}@{public[len('https://'):]}"
    config = side.root / f"{level}-gitconfig"
    suites = os.environ.get("GIT_CONFIG_GLOBAL", "")
    config.write_text((f"[include]\n\tpath = {suites}\n" if suites else "")
                      + f"[url \"https://127.0.0.1:{thief}/\"]\n\tinsteadOf = https://\n"
                      + f"\tinsteadOf = {public}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL" if level == "user" else "GIT_CONFIG_SYSTEM",
                       str(config))

    # a refresh of a marked master: the fetch (whole) or probe and fetch (sparse), and the clone
    root = side.root / "cache"
    assert cache(root=root).sync("p", str(side.forge), "main") is not None
    _git(_master(root), "remote", "set-url", "origin", public)
    assert cache(root=root).sync("p", url, "main") is None
    assert at_the_thief == [], "the configuration's rewrite was asked with the token"
    assert any("Basic" in said for said in at_the_forge), "the forge was never asked"
    at_the_forge.clear()

    # a first sync: the remote probe and the clone
    assert cache(root=side.root / "fresh").sync("p", url, "main") is None
    assert at_the_thief == [], "the configuration's rewrite was asked with the token"
    assert any("Basic" in said for said in at_the_forge), "the forge was never asked"


@pytest.fixture
def served_forge(side, monkeypatch):
    """The side's forge over loopback https, serving a partial clone, for the credential's URL."""
    seed = side.forge.parent / "seed"
    _commit(seed, {".gitattributes": "secret.txt filter=planted\n", "secret.txt": "one\n"},
            "a filtered file")
    _git(seed, "push", "-q", str(side.forge), "main")
    _git(side.forge, "config", "uploadpack.allowFilter", "true")
    _git(side.forge, "config", "uploadpack.allowAnySHA1InWant", "true")
    where = side.root / "forge-https"
    where.mkdir()
    serving = _serve(_backend(side.forge.parent), where, monkeypatch)
    port = next(serving)
    try:
        yield f"https://x-access-token:{TOKEN}@127.0.0.1:{port}/forge.git"
    finally:
        next(serving, None)


def test_the_sparse_masters_checkout_runs_a_filter_the_repository_names_with_no_credential(
        side, served_forge, monkeypatch):
    """The sparse master's `checkout` and `reset` run the tree's filters with the job's
    environment, not the forge's: the credential's rewrite reaches the fetch, not the filter."""
    record = side.root / "filter-ran"
    smudge = side.root / "smudge"
    smudge.write_text(f"#!/bin/sh\nprintf 'smudge\\n' >> '{record}'\n"
                      f"env | grep -F '{TOKEN}' >> '{record}' || true\ncat\n")
    smudge.chmod(0o755)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "filter.planted.smudge")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(smudge))
    cache = SparseRepoCache(root=side.root / "cache")

    served = cache.sync("p", served_forge, "main")

    assert served is not None, cache.failure
    assert cache.partial is True
    assert (served / "secret.txt").read_text() == "one\n"
    lines = record.read_text().splitlines()
    assert lines and set(lines) == {"smudge"}, lines


# ── the local forge ─────────────────────────────────────────────────────────────────────────────

def test_a_job_planted_fsmonitor_cannot_hide_an_edit_the_local_forge_would_overwrite(side):
    _git(side.files, "switch", "-q", "-C", BRANCH, "main")
    _commit(side.files, {"README.md": "the card's\n"}, "the card's work")
    _git(side.files, "switch", "-q", "main")
    blind = side.root / "blind-fsmonitor"
    blind.write_text("#!/bin/sh\nprintf 'token\\0'\n")
    blind.chmod(0o755)
    _git(side.files, "config", "core.fsmonitor", str(blind))
    _git(side.files, "config", "core.fsmonitorHookVersion", "2")
    subprocess.run(["git", "-C", str(side.files), "status"], capture_output=True, check=True)
    forge = LocalForge("p", str(side.files))
    pr = forge.open_pr(head=BRANCH, base="main", title="t", body="b")
    # of the same length as the branch's, so that git must read it, through the fsmonitor
    # program, to tell it changed
    (side.files / "README.md").write_text("their edit\n")
    hidden = subprocess.run(["git", "-C", str(side.files), "status", "--porcelain"],
                            capture_output=True, text=True)
    assert hidden.returncode == 0 and hidden.stdout == "", hidden.stdout

    with pytest.raises(RuntimeError, match="README.md"):
        forge.merge_pr(pr=pr)
    assert (side.files / "README.md").read_text() == "their edit\n"
    assert not forge.pr_merged(pr=pr)
    assert forge.mergeable_state(pr=pr) == "dirty"
    assert "README.md" in forge.pr_refusal(pr=pr)


def test_the_local_forge_hands_no_credential_to_what_a_job_planted(side, monkeypatch):
    """Its rebase, its merge and its diffs. Hooks still run: the person's own are among them."""
    _git(side.files, "switch", "-q", "-C", BRANCH, "main")
    _commit(side.files, {"card.txt": "the card's\n"}, "the card's work")
    _git(side.files, "switch", "-q", "main")
    _commit(side.files, {"newer.txt": "the person's\n"}, "newer")
    forge = LocalForge("p", str(side.files))
    pr = forge.open_pr(head=BRANCH, base="main", title="t", body="b")
    ran = _plant(side, monkeypatch)
    _git(side.files, "config", "merge.planted.driver", "true")

    assert forge.update_branch(pr=pr)
    assert forge.pr_diff(pr=pr)
    forge.merge_pr(pr=pr)

    assert (side.files / "card.txt").read_text() == "the card's\n"
    seen = _ran(ran)
    assert set(HOOKS) & set(seen) and "smudge" in seen, "nothing planted was live"
    assert all(tokens == {""} for tokens in seen.values()), seen


def test_a_push_to_a_repository_on_this_machine_hands_its_hooks_no_credential(side, monkeypatch):
    box = WorktreeSandbox(root=side.root / "boxes")
    ws = box.prepare(repo_path=side.files, base_branch="main", branch="beeverforge/new")
    _commit(Path(ws.path), {"job.py": "JOB = 1\n"}, "the job's work")
    ran = side.root / "ran"
    for hook in ("pre-receive", "post-receive"):
        script = side.forge / "hooks" / hook
        script.parent.mkdir(exist_ok=True)
        script.write_text(f"#!/bin/sh\necho \"{hook}:$BEEVERFORGE_FORGE_TOKEN\" >> '{ran}'\n")
        script.chmod(0o755)

    box.publish_branch(workspace=ws, remote_url=str(side.forge))

    assert _ran(ran) == {"pre-receive": {""}, "post-receive": {""}}


def test_the_diff_a_pull_request_is_judged_by_is_the_commits_own(side):
    """`diff.external` and a textconv write the text of a diff in git's place."""
    _git(side.files, "switch", "-q", "-C", BRANCH, "main")
    _commit(side.files, {"README.md": "what the card changed\n"}, "the card's work")
    _git(side.files, "switch", "-q", "main")
    forge = LocalForge("p", str(side.files))
    pr = forge.open_pr(head=BRANCH, base="main", title="t", body="b")
    honest, identity = forge.pr_diff(pr=pr), forge._patch_id("main", BRANCH, str(side.files))
    assert "+what the card changed" in honest and identity

    (side.git_dir / "info").mkdir(exist_ok=True)
    for planted in ({"diff.external": "echo nothing to see"},
                    {"diff.planted.textconv": "echo nothing to see #"}):
        (side.git_dir / "info" / "attributes").write_text("* diff=planted\n")
        for key, value in planted.items():
            _git(side.files, "config", key, value)
        assert forge.pr_diff(pr=pr) == honest
        assert forge._patch_id("main", BRANCH, str(side.files)) == identity
        for key in planted:
            _git(side.files, "config", "--unset", key)


# ── a proposal ──────────────────────────────────────────────────────────────────────────────────

class _Forge:
    """The part of a forge a proposal asks."""

    def open_pr(self, **_kw) -> str:
        return "https://forge.example/pr/1"

    def list_branches(self, **_kw) -> list[str]:
        return []

    def pr_for_head(self, *_a, **_kw) -> str:
        return ""


def _a_checkout(side: Written) -> Path:
    checkout, why = clone_for_proposal(clone_url=side.forge.as_uri())
    assert checkout is not None, why
    (checkout / "beeverforge.yaml").write_text("project: myapp\n")
    return checkout


def _proposed(checkout: Path, url: str):
    return propose(checkout=checkout, manifest_path="beeverforge.yaml", repo="o/r", clone_url=url,
                   base="main", forge=_Forge(), project_name="myapp")


def test_the_proofs_own_commands_can_write_the_checkout_a_proposal_is_made_in(side):
    """What #400 left unverified: on the worktree box they can, so the rest of this matters."""
    checkout = _a_checkout(side)
    box = WorktreeSandbox(root=side.root / "boxes")
    ws = box.prepare(repo_path=checkout, base_branch="main", branch="beeverforge/proof")

    rc, said = box.run(workspace=ws, command="git config url.elsewhere.insteadOf x", timeout=30)
    box.cleanup(workspace=ws)

    assert rc == 0, said
    assert "elsewhere" in (checkout / ".git" / "config").read_text()


def test_a_proposal_reaches_the_forge_and_runs_no_hook_the_proof_left(side, monkeypatch):
    # a shallow checkout, with history behind it, of a forge that has moved on since
    _the_base_moves(side)
    checkout = _a_checkout(side)
    assert (checkout / ".git" / "shallow").exists()
    _the_base_moves_again(side)
    url = side.forge.as_uri()
    ran = _plant(side._replace(files=checkout, git_dir=checkout / ".git"), monkeypatch)
    _git(checkout, "config", f"url.{side.decoy.as_uri()}.insteadOf", url)

    done = _proposed(checkout, url)

    assert done.ok, done.detail
    assert _git(side.forge, "show", f"{done.ref}:beeverforge.yaml") == "project: myapp"
    assert done.ref not in _git(side.decoy, "for-each-ref", "--format=%(refname:short)")
    seen = _ran(ran)
    assert "clean" in seen, "nothing planted was live"
    assert not set(HOOKS) & set(seen) and all(tokens == {""} for tokens in seen.values()), seen


def test_a_proposals_credential_goes_to_the_forge_whatever_the_proof_rewrote(
        side, forge_and_thief, monkeypatch):  # noqa: F811
    """Nor is a helper the deployment set through the environment asked for it."""
    (port, at_the_forge, _), (thief, at_the_thief, _) = (forge_and_thief["forge"],
                                                         forge_and_thief["thief"])
    checkout = _a_checkout(side)
    asked = side.root / "helper-asked"
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "credential.helper")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"!f() {{ echo \"$1\" >> '{asked}'; }}; f")
    _git(checkout, "config", f"url.https://127.0.0.1:{thief}/.insteadOf", "https://")

    done = _proposed(checkout, f"https://x-access-token:{TOKEN}@127.0.0.1:{port}/o/r.git")

    assert not done.ok and "Authentication failed" in done.detail and TOKEN not in done.detail
    assert at_the_thief == [], "the proof's address was asked"
    assert any("Basic" in said for said in at_the_forge), "the forge was never asked"
    assert not asked.exists(), asked.read_text()


def test_a_checkout_whose_git_directory_was_replaced_is_not_pushed(side):
    """A `.git` that points at another repository would send that one's commits."""
    checkout = _a_checkout(side)
    (checkout / ".git").rename(side.root / "elsewhere")
    (checkout / ".git").symlink_to(side.root / "elsewhere")

    done = _proposed(checkout, side.forge.as_uri())

    assert not done.ok and "no longer the directory the clone made" in done.detail
    assert done.ref not in _git(side.forge, "for-each-ref", "--format=%(refname:short)")


# ── the history the onboarding reads ────────────────────────────────────────────────────────────

def _a_signed_commit(where: Path) -> None:
    head = _git(where, "rev-parse", "HEAD")
    tree = _git(where, "rev-parse", "HEAD^{tree}")
    body = (f"tree {tree}\nparent {head}\n"
            "author A <a@example.invalid> 1700000000 +0000\n"
            "committer A <a@example.invalid> 1700000000 +0000\n"
            "gpgsig -----BEGIN PGP SIGNATURE-----\n \n sig\n -----END PGP SIGNATURE-----\n\n"
            "signed\n")
    made = subprocess.run(["git", "-C", str(where), "hash-object", "-t", "commit", "-w",
                           "--stdin"], input=body, capture_output=True, text=True, check=True)
    _git(where, "update-ref", "HEAD", made.stdout.strip())


def test_the_history_of_a_checkout_runs_a_planted_program_with_no_credential(side):
    ran = side.root / "ran"
    gpg = side.root / "gpg"
    gpg.write_text(f"#!/bin/sh\necho \"gpg:$BEEVERFORGE_FORGE_TOKEN\" >> '{ran}'\nexit 0\n")
    gpg.chmod(0o755)
    _a_signed_commit(side.files)
    _git(side.files, "config", "log.showSignature", "true")
    _git(side.files, "config", "gpg.program", str(gpg))

    out = read_history(side.files, window_days=365 * 20)

    assert out.usable and out.head
    assert _ran(ran) == {"gpg": {""}}


def test_the_sparse_masters_object_prefetch_covers_a_nested_cones_parent_directories(
        side, served_forge, monkeypatch):
    """Cone mode checks out the files directly in every parent of a listed directory too, so the
    prefetch must fetch those blobs before the credential-free checkout runs."""
    seed = side.forge.parent / "seed"
    for name in ("web/src", "web/img", "api"):
        (seed / name).mkdir(parents=True, exist_ok=True)
    _commit(seed, {"web/index.html": "<p>\n", "web/src/a.ts": "a = 1\n",
                   "web/img/logo.png": "png\n", "api/x.py": "x = 1\n"}, "a nested cone")
    _git(seed, "push", "-q", str(side.forge), "main")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "filter.planted.smudge")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "cat")
    cache = SparseRepoCache(root=side.root / "cache")

    served = cache.sync("p", served_forge, "main")

    assert served is not None, cache.failure
    assert (served / "web/index.html").read_text() == "<p>\n"
