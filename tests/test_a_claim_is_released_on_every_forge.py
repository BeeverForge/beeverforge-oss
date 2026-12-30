"""A card's claim is released on every forge: by its holder only, by an operator whatever its
holder, and a deployment can list the claims it holds (#750).

A claim must never outlive its work silently (#749 took it, nothing released it): a card held by
a job that ended stays unpickable for every deployment that shares the board. These rows run each
forge's REAL row against the fakes of `test_a_card_is_claimed_once_on_every_forge.py`, with the
routes a release and a listing take added:

- GitHub: GraphQL `updateRefs` refuses tag objects, so Git deletes the ref only while
  it still points at the tag read by the caller. Listing uses
  `GET git/matching-refs/beeverforge/claims/`;
- Azure DevOps: `POST git/repositories/<repo>/refs` with `oldObjectId` the claim's own commit and
  `newObjectId` zeroes, which the server refuses when the ref moved;
- the local forge: a `DELETE` from `board.db`'s `claims` that names the holder.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from beeverforge.adapters.azure_devops import AzureDevOpsError
from beeverforge.adapters.forge.base import (
    ClaimFailed,
    HeldBy,
    Holder,
    Released,
    card_of_key,
    claim_card,
    claim_holder_of,
    claim_key,
    claims_held,
    release_card,
)
from tests import the_git_bed
from tests.test_a_card_is_claimed_once_on_every_forge import (
    AzureRepos,
    GitHubRepos,
    NoAtomicCreate,
    _cp,
    _local,
)

git_bed = the_git_bed.git_bed

A = Holder(deployment="deploy-a", run="run-a1")
A_LATER = Holder(deployment="deploy-a", run="run-a2")  # the same deployment, a later job
B = Holder(deployment="deploy-b", run="run-b1")


#: The node id GitHub answers for `acme/app`, which `updateRefs` names the repository by.
REPO_ID = "R_kgDOacmeapp"


class GitHubReleasing(GitHubRepos):
    """Simulate the GitHub tag refusal, conditional Git deletion and claim listing."""

    def __init__(self) -> None:
        super().__init__()
        self.refuse_delete = ""

    def github(self):
        forge = super().github()
        forge._release_tag = self.release_tag
        return forge

    def release_tag(self, target, ref, before):
        assert target == "acme/app"
        with self.lock:
            if self.refs.get(ref) != before:
                return _cp(returncode=1, stderr="stale info")
            del self.refs[ref]
        return _cp()

    def gh(self, args, timeout=120, *, stdin=None):
        if "graphql" in args:
            self.calls.append(list(args))
            fields = dict(a.split("=", 1) for a in args if "=" in a)
            if self.refuse_delete:
                return _cp(returncode=1, stderr=self.refuse_delete)
            assert "updateRefs" in fields["query"] and "0" * 40 in fields["query"], fields
            assert fields["repo"] == REPO_ID, fields
            if fields["before"] in self.tags:
                return _cp(returncode=1, stderr="gh: Invalid object type tag, expected commit")
            with self.lock:
                conditional = "beforeOid: $before" in fields["query"]
                if fields["name"] not in self.refs or (
                        conditional and self.refs[fields["name"]] != fields["before"]):
                    return _cp(json.dumps({"errors": [{"type": "UNPROCESSABLE", "message":
                                                       "Reference cannot be updated"}]}), 1,
                               "gh: Reference cannot be updated\n")
                del self.refs[fields["name"]]
            return _cp(json.dumps({"data": {"updateRefs": {"clientMutationId": None}}}))
        path = next((a for a in args if a.startswith("repos/")), "")
        if path == "repos/acme/app":
            self.calls.append(list(args))
            return _cp(REPO_ID + "\n")
        if path.startswith("repos/acme/app/git/matching-refs/"):
            self.calls.append(list(args))
            prefix = "refs/" + path.removeprefix("repos/acme/app/git/matching-refs/")
            return _cp(json.dumps([{"ref": r, "object": {"sha": s, "type": "tag"}}
                                   for r, s in sorted(self.refs.items()) if r.startswith(prefix)]))
        return super().gh(args, timeout, stdin=stdin)


class AzureReleasing(AzureRepos):
    """`AzureRepos`, answering a ref update that deletes the claim — refused when `oldObjectId`
    is not the ref's commit, as the server refuses it."""

    def call(self, method, path, *, body=None, params=None, project_scoped=True,
             content_type="application/json", api_version=None):
        if method == "POST" and path == "git/repositories/fx-ado/refs":
            self.bodies.append(body)
            out = []
            with self.lock:
                for update in body:
                    if self.refs.get(update["name"]) != update["oldObjectId"]:
                        out.append({"name": update["name"], "success": False,
                                    "updateStatus": "staleOldObjectId"})
                        continue
                    if update["newObjectId"] == self.ZERO:
                        del self.refs[update["name"]]
                    out.append({"name": update["name"], "success": True,
                                "updateStatus": "succeeded"})
            return {"value": out, "count": len(out)}
        return super().call(method, path, body=body, params=params,
                            project_scoped=project_scoped, content_type=content_type,
                            api_version=api_version)


ROWS = {
    "github": lambda tmp_path: GitHubReleasing().github(),
    "azure": lambda tmp_path: AzureReleasing().azure(),
    "local": lambda tmp_path: _local(tmp_path),
}


@pytest.fixture(params=sorted(ROWS))
def forge(request, tmp_path):
    return ROWS[request.param](tmp_path)


def test_the_holder_releases_its_own_claim_and_the_card_can_be_claimed_again(forge):
    claim_card(forge, "12", A)

    assert release_card(forge, "12", A) == Released(holder=A)
    assert claim_holder_of(forge, "12") is None
    assert claim_card(forge, "12", B).holder == B, "released, the card is anybody's to claim"


def test_a_claim_another_deployment_holds_is_never_released_by_this_one(forge):
    claim_card(forge, "12", B)

    assert release_card(forge, "12", A) == HeldBy(holder=B)
    assert claim_holder_of(forge, "12") == B, "the other deployment's claim is untouched"


def test_a_deployment_never_releases_another_deployments_claim_whatever_its_run(forge):
    """The worker's own release (no run) of a card another deployment holds: untouched."""
    claim_card(forge, "12", B)

    assert release_card(forge, "12", Holder(deployment="deploy-a")) == HeldBy(holder=B)
    assert release_card(forge, "12", Holder(deployment="deploy-a", run=B.run)) == HeldBy(holder=B)
    assert claim_holder_of(forge, "12") == B


def test_a_claim_of_this_deployment_by_another_job_is_not_this_jobs_to_release(forge):
    """THE RUN MATCHES TOO: a job ends releasing ITS claim, never the one a later job of its
    own deployment took for the card."""
    claim_card(forge, "12", A_LATER)

    assert release_card(forge, "12", A) == HeldBy(holder=A_LATER)
    assert claim_holder_of(forge, "12") == A_LATER


def test_a_release_names_its_run_and_never_frees_another_run_of_its_deployment(forge):
    """A release names the run it releases, every time: a release that names none (the worker's
    stop, its boot) is not a licence to free whatever run of its deployment holds the card — that
    may be a job working it now."""
    claim_card(forge, "12", A_LATER)

    assert release_card(forge, "12", Holder(deployment="deploy-a")) == HeldBy(holder=A_LATER)
    assert claim_holder_of(forge, "12") == A_LATER


def test_an_operator_releases_a_claim_whatever_its_holder(forge):
    claim_card(forge, "12", B)

    assert release_card(forge, "12", None) == Released(holder=B)
    assert claim_holder_of(forge, "12") is None


def test_a_card_with_no_claim_has_nothing_to_release(forge):
    assert release_card(forge, "12", A) is None
    assert release_card(forge, "12", None) is None


def test_a_deployment_lists_the_claims_held_in_a_repository(forge):
    claim_card(forge, "12", A)
    claim_card(forge, "CONT-4.1", A_LATER)
    claim_card(forge, "13", B)

    held = claims_held(forge)

    assert sorted(held) == sorted([("12", A), ("CONT-4.1", A_LATER), ("13", B)])


def test_a_claim_key_reads_back_as_its_card():
    for card in ["12", "CONT-412", "a.b", "a_b", "a b", "ação", "a--b"]:
        assert card_of_key(claim_key(card)) == card


# ── each row's own words ──────────────────────────────────────────────────────────────────────

def test_a_github_release_is_a_compare_and_delete_of_the_claims_own_object():
    """Both updateRefs and the Git lease use the original tag object. Delete the ref
    only while it still points there. No REST delete, which would delete whatever is there."""
    repo = GitHubReleasing()
    claim_card(repo.github(), "12", A)
    read_at = repo.refs["refs/beeverforge/claims/12"]
    repo.calls.clear()

    assert release_card(repo.github(), "12", A) == Released(holder=A)

    asked = [dict(a.split("=", 1) for a in c if "=" in a) for c in repo.calls if "graphql" in c]
    assert [(f["name"], f["before"], f["repo"]) for f in asked] == [
        ("refs/beeverforge/claims/12", read_at, REPO_ID)]
    assert not [c for c in repo.calls if "DELETE" in c], "a REST delete is not conditional"


@pytest.mark.parametrize("releaser", [A, None], ids=["the-holder", "an-operator"])
def test_a_github_claim_retaken_between_the_read_and_the_delete_is_never_deleted(releaser):
    """The holder released it and another deployment claimed the card between this release's read
    and its delete: the new claim is B's, and stays — and an operator's audit never names A as the
    holder of a claim that was B's."""
    repo = GitHubReleasing()
    claim_card(repo.github(), "12", A)
    forge = repo.github()
    real = repo.gh

    def retaken(args, timeout=120, *, stdin=None):
        if "graphql" in args or "DELETE" in args:
            repo.refs.pop("refs/beeverforge/claims/12", None)
            claim_card(repo.github(), "12", B)
        return real(args, timeout, stdin=stdin)

    forge._gh = retaken  # type: ignore[method-assign]
    with pytest.raises(ClaimFailed, match="changed while it was released"):
        release_card(forge, "12", releaser)
    assert claim_holder_of(repo.github(), "12") == B


def test_each_row_deletes_a_claim_only_while_it_names_the_holder(forge):
    """The row's own guard, beneath `release_card`'s: a claim that names another holder when the
    row is asked to delete it is left, and the row says so."""
    claim_card(forge, "12", A)

    assert forge.unclaim("12", B) is False
    assert claim_holder_of(forge, "12") == A


def test_a_github_claim_already_gone_when_deleted_is_released_not_failed():
    """Two releases racing (the job's own and its worker's boot): the second finds no ref."""
    repo = GitHubReleasing()
    claim_card(repo.github(), "12", A)
    forge = repo.github()
    real = repo.gh

    def gone_first(args, timeout=120, *, stdin=None):
        if "graphql" in args or "DELETE" in args:
            repo.refs.clear()
        return real(args, timeout, stdin=stdin)

    forge._gh = gone_first  # type: ignore[method-assign]
    assert release_card(forge, "12", A) == Released(holder=A)


@pytest.mark.parametrize("refusal", ["gh: Resource not accessible by integration (HTTP 403)\n",
                                     "gh: HTTP 502: Bad Gateway\n"])
def test_a_github_release_refused_is_an_error_naming_the_cause(refusal):
    repo = GitHubReleasing()
    claim_card(repo.github(), "12", A)
    repo.refuse_delete = refusal

    with pytest.raises(ClaimFailed, match="12") as failure:
        release_card(repo.github(), "12", A)
    if "502" in refusal:
        assert "contents: write" not in str(failure.value)
    else:
        assert "contents: write" in str(failure.value)
    assert "refs/beeverforge/claims/12" in repo.refs, "a refused release leaves the claim"


def test_an_azure_release_names_the_claims_own_commit_as_the_old_object():
    repos = AzureReleasing()
    claim_card(repos.azure(), "41", A)
    sha = repos.refs["refs/beeverforge/claims/41"]

    release_card(repos.azure(), "41", A)

    assert repos.bodies[-1] == [{"name": "refs/beeverforge/claims/41", "oldObjectId": sha,
                                 "newObjectId": "0" * 40}]


def test_an_azure_release_the_server_refused_is_an_error_and_the_claim_stays():
    repos = AzureReleasing()
    claim_card(repos.azure(), "41", A)
    real = repos.call

    def refusing(method, path, **kw):
        if method == "POST" and path.endswith("/refs"):
            raise AzureDevOpsError("403: TF401027: You need the Git 'ForcePush' permission",
                                   status=403)
        return real(method, path, **kw)

    repos.call = refusing  # type: ignore[method-assign]
    with pytest.raises(ClaimFailed, match="41"):
        release_card(repos.azure(), "41", A)
    assert "refs/beeverforge/claims/41" in repos.refs


def test_an_azure_claim_that_moved_before_its_release_is_not_released():
    """The ref update is a compare-and-delete: a claim retaken between the read and the delete
    (`staleOldObjectId`) is the new holder's, and is never deleted."""
    repos = AzureReleasing()
    claim_card(repos.azure(), "41", A)
    real = repos.call
    moved: list[str] = []

    def retaken(method, path, **kw):
        if method == "POST" and path.endswith("/refs") and not moved:
            moved.append("x")
            repos.refs["refs/beeverforge/claims/41"] = "9" * 40
        return real(method, path, **kw)

    repos.call = retaken  # type: ignore[method-assign]
    with pytest.raises(ClaimFailed, match="41"):
        release_card(repos.azure(), "41", A)
    assert repos.refs["refs/beeverforge/claims/41"] == "9" * 40


def test_a_local_release_names_the_holder_in_its_delete(tmp_path):
    """The `DELETE` names the deployment and the run, so a claim retaken between the read and the
    delete is never removed."""
    forge = _local(tmp_path)
    claim_card(forge, "3", A)

    assert forge.unclaim("3", B) is False
    assert claim_holder_of(forge, "3") == A
    assert forge.unclaim("3", A) is True
    assert claim_holder_of(forge, "3") is None


def test_a_claim_that_changed_between_the_read_and_the_release_is_refused(tmp_path):
    """The row answered that the claim no longer names the holder read a moment ago: never read
    as released."""
    forge = _local(tmp_path)
    claim_card(forge, "3", A)
    forge.unclaim = lambda card, holder, repo="": False  # type: ignore[method-assign]

    with pytest.raises(ClaimFailed, match="changed while it was released"):
        release_card(forge, "3", A)


def test_a_row_that_cannot_release_says_so_by_name():
    with pytest.raises(ClaimFailed, match="Gitea reports claims: unsupported"):
        release_card(NoAtomicCreate(), "1", A)
    with pytest.raises(ClaimFailed, match="Gitea reports claims: unsupported"):
        claims_held(NoAtomicCreate())


@pytest.mark.parametrize("retaken", [False, True])
def test_github_releases_an_annotated_tag_only_at_the_oid_it_read(git_bed, tmp_path, retaken):
    """Exercise the actual Git lease against a local stand-in for GitHub's receive-pack."""
    remote = the_git_bed.a_card_repository(git_bed, tmp_path / "remote")

    def git(*args):
        return subprocess.run(["git", "-C", str(remote), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    ref = "refs/beeverforge/claims/12"
    for name in ("first", "next"):
        git("tag", "-a", name, "-m", name)
    before = git("rev-parse", "refs/tags/first")
    successor = git("rev-parse", "refs/tags/next")
    git("update-ref", ref, successor if retaken else before)
    forge = GitHubRepos().github()
    forge.clone_url = lambda repo, *, token: str(remote)
    result = forge._release_tag("acme/app", ref, before)
    assert (result.returncode == 0) is (not retaken), result.stderr
    assert git("for-each-ref", "--format=%(objectname)", ref) == (successor if retaken else "")


@pytest.mark.parametrize("git_ca", [None, "/worker/git.pem"])
def test_the_claim_push_keeps_network_settings_and_signs_only_in_the_environment(monkeypatch,
                                                                                git_ca):
    from beeverforge import gitcredential
    from beeverforge.adapters.forge.github import GitHubForge

    forge = GitHubForge("acme/app", token="synthetic-claim-token")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid")
    monkeypatch.setenv("NO_PROXY", "localhost")
    monkeypatch.setenv("SSL_CERT_FILE", "/worker/ca.pem")
    monkeypatch.setenv("SSL_CERT_DIR", "/worker/certs")
    monkeypatch.delenv("GIT_SSL_CAPATH", raising=False)
    monkeypatch.delenv("GIT_SSL_CAINFO", raising=False)
    if git_ca:
        monkeypatch.setenv("GIT_SSL_CAINFO", git_ca)
    monkeypatch.setenv("GIT_SSL_NO_VERIFY", "1")
    monkeypatch.setenv("UNRELATED_SECRET", "must not pass")
    calls = []

    def run(command, *, env, **kwargs):
        calls.append((command, env))
        return _cp()

    monkeypatch.setattr(subprocess, "run", run)
    assert forge._release_tag("acme/app", "refs/beeverforge/claims/12", "a" * 40).returncode == 0
    command, env = calls[-1]
    assert "push" in command
    assert forge.token not in " ".join(command)
    assert env[gitcredential.WORD_VARIABLE] == forge.token
    assert env["HTTPS_PROXY"] == "http://proxy.invalid"
    assert env["NO_PROXY"] == "localhost"
    assert env["GIT_SSL_CAINFO"] == (git_ca or "/worker/ca.pem")
    assert env["GIT_SSL_CAPATH"] == "/worker/certs"
    assert "GIT_SSL_NO_VERIFY" not in env
    assert "UNRELATED_SECRET" not in env
