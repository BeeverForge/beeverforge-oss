"""A card's claim is released on every forge: by its holder only, by an operator whatever its
holder, and a deployment can list the claims it holds (#750).

A claim must never outlive its work silently (#749 took it, nothing released it): a card held by
a job that ended stays unpickable for every deployment that shares the board. These rows run each
forge's REAL row against the fakes of `test_a_card_is_claimed_once_on_every_forge.py`, with the
routes a release and a listing take added:

- GitHub: `DELETE git/refs/<claim ref>` (204, or 422 "Reference does not exist") and
  `GET git/matching-refs/beeverforge/claims/` — REST only, like the claim;
- Azure DevOps: `POST git/repositories/<repo>/refs` with `oldObjectId` the claim's own commit and
  `newObjectId` zeroes, which the server refuses when the ref moved;
- the local forge: a `DELETE` from `board.db`'s `claims` that names the holder.
"""

from __future__ import annotations

import json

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
from tests.test_a_card_is_claimed_once_on_every_forge import (
    AzureRepos,
    GitHubRepos,
    NoAtomicCreate,
    _cp,
    _local,
)

A = Holder(deployment="deploy-a", run="run-a1")
A_LATER = Holder(deployment="deploy-a", run="run-a2")  # the same deployment, a later job
B = Holder(deployment="deploy-b", run="run-b1")


class GitHubReleasing(GitHubRepos):
    """`GitHubRepos`, answering a ref's delete and the listing of the claim refs."""

    def __init__(self) -> None:
        super().__init__()
        self.refuse_delete = ""

    def gh(self, args, timeout=120, *, stdin=None):
        path = next((a for a in args if a.startswith("repos/")), "")
        method = args[args.index("--method") + 1] if "--method" in args else "GET"
        if method == "DELETE" and path.startswith("repos/acme/app/git/refs/"):
            self.calls.append(list(args))
            if self.refuse_delete:
                return _cp(returncode=1, stderr=self.refuse_delete)
            ref = "refs/" + path.removeprefix("repos/acme/app/git/refs/")
            with self.lock:
                if self.refs.pop(ref, None) is None:
                    return _cp(json.dumps({"message": "Reference does not exist"}), 1,
                               "gh: Reference does not exist (HTTP 422)\n")
            return _cp("")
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


def test_a_release_with_no_run_releases_this_deployments_claim_whatever_its_run(forge):
    """The worker's own release of a job that is gone (a stop, its boot): any run of its own."""
    claim_card(forge, "12", A_LATER)

    assert release_card(forge, "12", Holder(deployment="deploy-a")) == Released(holder=A_LATER)
    assert claim_holder_of(forge, "12") is None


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

def test_a_github_release_deletes_the_claim_ref_over_rest_only():
    repo = GitHubReleasing()
    claim_card(repo.github(), "12", A)
    repo.calls.clear()

    release_card(repo.github(), "12", A)

    deletes = [c for c in repo.calls if "DELETE" in c]
    assert deletes == [["api", "--method", "DELETE",
                        "repos/acme/app/git/refs/beeverforge/claims/12"]]
    assert all(c[0] == "api" for c in repo.calls), "REST only — no GraphQL point is spent"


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
        if "DELETE" in args:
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

    with pytest.raises(ClaimFailed, match="12"):
        release_card(repo.github(), "12", A)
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
