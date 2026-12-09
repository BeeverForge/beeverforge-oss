"""A card is claimed once on every forge: only one deployment can win it, the deployment that
already holds it wins it again, and a failure is never a win (#749).

Two deployments, each with its own engine namespace, may register one project and its board. A
project that turns `shared_board` on has each job claim its card first, through its forge's row
(`adapters/forge/base.ClaimingForge`). These rows run each forge's REAL row:

- GitHub against a fake `gh` that answers the documented REST contract of `git/tags` and
  `git/refs` — `422 Reference already exists` for a ref that exists, `404 Not Found` for one that
  does not — and refuses any GraphQL call, so a claim is proven to spend no GraphQL points;
- Azure DevOps against a fake client that answers `pushes` the way a ref update does: refused when
  `oldObjectId` is zeroes and the ref exists;
- the local forge against a real `board.db`, where the claim is a unique insert.

And `doctor`: the deployment's id, `shared_board` per project, and a refusal on a forge that
reports `claims: unsupported`.
"""

from __future__ import annotations

import json
import subprocess
import threading

import pytest

from beeverforge.adapters.azure_devops import AzureDevOpsClient, AzureDevOpsError
from beeverforge.adapters.forge.azure_devops import AzureReposForge
from beeverforge.adapters.forge.base import (
    Claimed,
    ClaimFailed,
    HeldBy,
    Holder,
    claim_card,
    claim_holder_of,
    claims_of,
)
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.forge.local import LocalForge

A = Holder(deployment="deploy-a", run="run-a1")
A_AGAIN = Holder(deployment="deploy-a", run="run-a2")  # the same deployment, a later run
B = Holder(deployment="deploy-b", run="run-b1")


# ── GitHub: a fake `gh` holding one repository's refs and tag objects ───────────────────────────

def _cp(stdout: str = "", returncode: int = 0, stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["gh"], returncode=returncode, stdout=stdout,
                                       stderr=stderr)


class GitHubRepos:
    """What GitHub keeps for `acme/app`: its refs and its tag objects. ONE INSTANCE IS ONE
    REPOSITORY, shared by every `gh` that talks to it, so two deployments share it the way they
    share the real one. A create of a ref is atomic, as GitHub's is (the lock)."""

    def __init__(self) -> None:
        self.refs: dict[str, str] = {}
        self.tags: dict[str, str] = {}  # tag object sha → message
        self.calls: list[list[str]] = []
        self.refuse_refs = ""  # stderr GitHub answers every ref create with, when set
        self.refuse_head = ""  # stderr GitHub answers the head read with, when set
        self.answer_after_create = ""  # stderr a ref create that WENT THROUGH answers with
        self.lock = threading.Lock()

    def gh(self, args: list[str], timeout: int = 120, *, stdin: str | None = None):
        self.calls.append(list(args))
        if args[0] != "api" or any("graphql" in a for a in args):
            pytest.fail(f"a claim ran something that is not a REST call: gh {' '.join(args)}")
        fields = dict(a.split("=", 1) for a in args if "=" in a and not a.startswith("repos/"))
        path = next(a for a in args if a.startswith("repos/"))
        post = "--method" in args and args[args.index("--method") + 1] == "POST"
        with self.lock:
            if path == "repos/acme/app/commits/HEAD":
                if self.refuse_head:
                    return _cp(returncode=1, stderr=self.refuse_head)
                return _cp("c0ffee\n")
            if post and path == "repos/acme/app/git/tags":
                sha = f"tag{len(self.tags) + 1}"
                self.tags[sha] = fields["message"]
                return _cp(sha + "\n")
            if post and path == "repos/acme/app/git/refs":
                if self.refuse_refs:
                    return _cp(returncode=1, stderr=self.refuse_refs)
                if fields["ref"] in self.refs:
                    return _cp(json.dumps({"message": "Reference already exists",
                                           "documentation_url": "https://docs.github.com/rest/"
                                                                "git/refs#create-a-reference",
                                           "status": "422"}), 1,
                               "gh: Reference already exists (HTTP 422)\n")
                self.refs[fields["ref"]] = fields["sha"]
                if self.answer_after_create:
                    return _cp(returncode=1, stderr=self.answer_after_create)
                return _cp(json.dumps({"ref": fields["ref"], "object": {"sha": fields["sha"],
                                                                        "type": "tag"}}))
            if path.startswith("repos/acme/app/git/ref/"):
                ref = "refs/" + path.removeprefix("repos/acme/app/git/ref/")
                if ref not in self.refs:
                    return _cp(json.dumps({"message": "Not Found", "status": "404"}), 1,
                               "gh: Not Found (HTTP 404)\n")
                return _cp(json.dumps({"ref": ref, "object": {"sha": self.refs[ref],
                                                              "type": "tag"}}))
            if path.startswith("repos/acme/app/git/tags/"):
                return _cp(self.tags[path.rsplit("/", 1)[-1]])
        pytest.fail(f"an unrouted gh call: gh {' '.join(args)}")

    def github(self) -> GitHubForge:
        forge = GitHubForge("acme/app", token="t")
        forge._gh = self.gh  # type: ignore[method-assign]
        return forge


def test_a_github_claim_creates_the_claim_ref_at_an_annotated_tag_naming_the_holder():
    repo = GitHubRepos()

    said = claim_card(repo.github(), "749", A)

    assert said == Claimed(holder=A)
    # THE REF IS PINNED: outside refs/heads and refs/tags, named by the card
    assert list(repo.refs) == ["refs/beeverforge/claims/749"]
    tag = repo.refs["refs/beeverforge/claims/749"]
    assert Holder.read(repo.tags[tag]) == A, "the tag object's message names deployment and run"
    assert "deploy-a" in repo.tags[tag] and "run-a1" in repo.tags[tag]
    assert all(c[0] == "api" for c in repo.calls), "REST only — no GraphQL point is spent"


def test_a_github_claim_another_deployment_holds_is_held_by_it():
    repo = GitHubRepos()
    assert claim_card(repo.github(), "749", A) == Claimed(holder=A)

    said = claim_card(repo.github(), "749", B)

    assert said == HeldBy(holder=A), "422 Reference already exists is another deployment's claim"
    assert repo.refs["refs/beeverforge/claims/749"] == "tag1", "the holder's claim is untouched"


def test_a_github_claim_the_deployment_already_holds_is_claimed_again():
    """A resume, or its own job started again: another run, the same deployment."""
    repo = GitHubRepos()
    assert claim_card(repo.github(), "749", A) == Claimed(holder=A)

    assert claim_card(repo.github(), "749", A_AGAIN) == Claimed(holder=A)


@pytest.mark.parametrize("refused", [
    "gh: Resource not accessible by integration (HTTP 403)\n",
    "gh: Not Found (HTTP 404)\n",
])
def test_a_github_claim_refused_for_any_other_reason_is_an_error_never_a_win(refused):
    repo = GitHubRepos()
    repo.refuse_refs = refused

    with pytest.raises(ClaimFailed, match="GitHub refused the claim of 749"):
        claim_card(repo.github(), "749", A)


def test_a_github_claim_is_read_back_and_an_absent_one_is_none():
    repo = GitHubRepos()
    forge = repo.github()

    assert claim_holder_of(forge, "749") is None
    claim_card(forge, "749", B)
    assert claim_holder_of(forge, "749") == B


def test_two_github_deployments_racing_for_one_card_get_one_claim():
    """Both ask at once, through one repository: one is claimed, the other held by it."""
    repo = GitHubRepos()
    out: dict[str, object] = {}
    gate = threading.Barrier(2)

    def take(holder: Holder) -> None:
        gate.wait()
        out[holder.deployment] = claim_card(repo.github(), "12", holder)

    threads = [threading.Thread(target=take, args=(h,)) for h in (A, B)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    kinds = sorted(type(v).__name__ for v in out.values())
    assert kinds == ["Claimed", "HeldBy"], out
    winner = next(v.holder for v in out.values() if isinstance(v, Claimed))
    assert all(v.holder == winner for v in out.values())


# A 5xx IS GITHUB NOT ANSWERING, NOT A REFUSAL (review of the first cut): the create may have gone
# through, so the claim is read back; and when nothing is there the claim is asked again, by the
# engine's retry, rather than failing the job on a forge that will answer in a minute.

def test_a_github_claim_whose_create_went_through_but_answered_5xx_is_read_back_as_claimed():
    repo = GitHubRepos()
    repo.answer_after_create = "gh: HTTP 502: Bad Gateway\n"

    assert claim_card(repo.github(), "749", A) == Claimed(holder=A)


def test_a_github_claim_answered_5xx_another_deployment_holds_is_held_by_it():
    repo = GitHubRepos()
    claim_card(repo.github(), "749", B)
    repo.refuse_refs = "gh: HTTP 503: Service Unavailable\n"

    assert claim_card(repo.github(), "749", A) == HeldBy(holder=B)


@pytest.mark.parametrize("where", ["refs", "head"])
def test_a_github_claim_answered_5xx_with_nothing_made_is_asked_again_never_failed(where):
    from beeverforge.adapters.forge.base import ClaimUnanswered

    repo = GitHubRepos()
    setattr(repo, f"refuse_{where}", "gh: HTTP 502: Bad Gateway\n")

    with pytest.raises(ClaimUnanswered, match="GitHub did not answer") as raised:
        claim_card(repo.github(), "749", A)
    assert not isinstance(raised.value, ClaimFailed), "a ClaimFailed is never retried"
    assert repo.refs == {}


def test_a_github_claim_refused_422_stays_held_never_retried():
    from beeverforge.adapters.forge.base import ClaimUnanswered

    repo = GitHubRepos()
    claim_card(repo.github(), "749", B)

    said = claim_card(repo.github(), "749", A)
    assert said == HeldBy(holder=B) and not isinstance(said, ClaimUnanswered)


# ── Azure DevOps: a fake client answering `pushes`, `refs` and `commits` ───────────────────────

class AzureRepos:
    """`fx-ado`'s refs and commits on Azure Repos. A push whose ref update names `oldObjectId` as
    zeroes is refused for a ref that exists, as the server refuses it."""

    ZERO = "0" * 40

    def __init__(self) -> None:
        self.refs: dict[str, str] = {}
        self.comments: dict[str, str] = {}
        self.bodies: list[dict] = []
        self.refuse = ""  # a refusal for every push, whatever the ref
        self.refuse_status: int | None = 403  # the status that refusal carries
        self.answer_after_push: int | None = 0  # a status a push that WENT THROUGH answers with
        self.refuse_reads: int | None = 0  # a status every refs read answers with, when set
        self.lock = threading.Lock()

    def call(self, method, path, *, body=None, params=None, project_scoped=True,
             content_type="application/json", api_version=None):
        with self.lock:
            if method == "POST" and path == "git/repositories/fx-ado/pushes":
                self.bodies.append(body)
                if self.refuse:
                    raise AzureDevOpsError(self.refuse, status=self.refuse_status)
                update = body["refUpdates"][0]
                if update["oldObjectId"] == self.ZERO and update["name"] in self.refs:
                    raise AzureDevOpsError(
                        f"409: TF401028: The reference '{update['name']}' has already been "
                        "updated by another client, so you cannot update it.", status=409)
                sha = f"{len(self.comments) + 1:040d}"
                self.comments[sha] = body["commits"][0]["comment"]
                self.refs[update["name"]] = sha
                if self.answer_after_push != 0:
                    raise AzureDevOpsError("the push's answer was lost",
                                           status=self.answer_after_push)
                return {"pushId": len(self.comments)}
            if method == "GET" and path == "git/repositories/fx-ado/refs":
                if self.refuse_reads != 0:
                    raise AzureDevOpsError("the refs read was not answered",
                                           status=self.refuse_reads)
                prefix = "refs/" + params["filter"]
                return {"value": [{"name": n, "objectId": s} for n, s in sorted(self.refs.items())
                                  if n.startswith(prefix)], "count": 0}
            if method == "GET" and path.startswith("git/repositories/fx-ado/commits/"):
                return {"commitId": path.rsplit("/", 1)[-1],
                        "comment": self.comments[path.rsplit("/", 1)[-1]]}
        raise AssertionError(f"an unrouted Azure DevOps route: {method} {path}")

    values = AzureDevOpsClient.values

    def azure(self) -> AzureReposForge:
        forge = AzureReposForge("fx-ado", organization="acme-ai", project="factory", token="t")
        forge._client = lambda: self  # type: ignore[method-assign]
        return forge


def test_an_azure_claim_creates_the_ref_with_an_old_object_id_of_zeroes():
    repos = AzureRepos()

    assert claim_card(repos.azure(), "41", A) == Claimed(holder=A)

    update = repos.bodies[0]["refUpdates"][0]
    assert update == {"name": "refs/beeverforge/claims/41", "oldObjectId": "0" * 40}
    assert Holder.read(repos.comments[repos.refs["refs/beeverforge/claims/41"]]) == A


def test_an_azure_claim_another_deployment_holds_is_held_by_it_and_its_own_is_claimed():
    repos = AzureRepos()
    claim_card(repos.azure(), "41", A)

    assert claim_card(repos.azure(), "41", B) == HeldBy(holder=A)
    assert claim_card(repos.azure(), "41", A_AGAIN) == Claimed(holder=A)


def test_an_azure_claim_of_a_card_reads_its_own_ref_not_a_longer_one():
    """`filter` is a prefix: the claim of `4` must not be read as `41`'s."""
    repos = AzureRepos()
    claim_card(repos.azure(), "41", B)

    assert claim_holder_of(repos.azure(), "4") is None
    assert claim_card(repos.azure(), "4", A) == Claimed(holder=A)


def test_an_azure_claim_refused_with_no_claim_there_is_an_error_never_a_win():
    repos = AzureRepos()
    repos.refuse = "403: TF401027: You need the Git 'CreateBranch' permission"

    with pytest.raises(ClaimFailed, match="Azure DevOps refused the claim of 41"):
        claim_card(repos.azure(), "41", A)


# A 5XX, OR NO ANSWER, IS AZURE NOT ANSWERING (`AzureDevOpsError.status`, #515): the push may
# have gone through, so the claim is read back; with none there it is asked again
# (`ClaimUnanswered`, retried by the engine). A 4xx is the server refusing: `ClaimFailed`.

@pytest.mark.parametrize("status", [503, 500, None])
def test_an_azure_claim_answered_5xx_with_nothing_there_is_asked_again_never_failed(status):
    from beeverforge.adapters.forge.base import ClaimUnanswered

    repos = AzureRepos()
    repos.refuse, repos.refuse_status = "the server did not answer", status

    with pytest.raises(ClaimUnanswered) as raised:
        claim_card(repos.azure(), "41", A)
    assert not isinstance(raised.value, ClaimFailed), "a ClaimFailed is never retried"


@pytest.mark.parametrize("status", [503, None])
def test_an_azure_claim_whose_push_went_through_but_was_not_answered_is_claimed(status):
    repos = AzureRepos()
    repos.answer_after_push = status

    assert claim_card(repos.azure(), "41", A) == Claimed(holder=A)


@pytest.mark.parametrize("status", [502, None])
def test_an_azure_claim_that_could_not_be_read_for_no_answer_is_asked_again(status):
    from beeverforge.adapters.forge.base import ClaimUnanswered

    repos = AzureRepos()
    repos.refuse_reads = status

    with pytest.raises(ClaimUnanswered):
        claim_holder_of(repos.azure(), "41")


def test_an_azure_claim_refused_4xx_stays_a_failure():
    from beeverforge.adapters.forge.base import ClaimUnanswered

    repos = AzureRepos()
    repos.refuse, repos.refuse_status = "404: the repository is not there", 404

    with pytest.raises(ClaimFailed) as raised:
        claim_card(repos.azure(), "41", A)
    assert not isinstance(raised.value, ClaimUnanswered)


# ── the local forge: a unique insert into board.db ────────────────────────────────────────────

def _local(tmp_path) -> LocalForge:
    return LocalForge("shop", str(tmp_path / "shop"), db_path=tmp_path / "board.db")


def test_a_local_claim_is_a_unique_insert(tmp_path):
    assert claim_card(_local(tmp_path), "#3", A) == Claimed(holder=A)
    assert claim_card(_local(tmp_path), "3", B) == HeldBy(holder=A)
    assert claim_card(_local(tmp_path), "3", A_AGAIN) == Claimed(holder=A)
    assert claim_holder_of(_local(tmp_path), "4") is None


def test_a_local_claim_is_per_repository(tmp_path):
    """Two repositories on one board keep their own `#3`."""
    elsewhere = LocalForge("web", str(tmp_path / "web"), db_path=tmp_path / "board.db")

    assert claim_card(_local(tmp_path), "3", A) == Claimed(holder=A)
    assert claim_card(elsewhere, "3", B) == Claimed(holder=B)


# ── a row without an atomic create ────────────────────────────────────────────────────────────

class NoAtomicCreate:
    """A forge row an add-on wrote before claims existed: nothing to claim with."""

    display_name = "Gitea"


def test_a_row_without_an_atomic_create_reports_claims_unsupported_and_never_claims():
    from unittest.mock import MagicMock

    assert claims_of(NoAtomicCreate()) == "unsupported"
    assert claims_of(MagicMock()) == "unsupported", "a double answering everything is no row"
    assert claims_of(GitHubRepos().github()) == "atomic"
    with pytest.raises(ClaimFailed, match="Gitea reports claims: unsupported"):
        claim_card(NoAtomicCreate(), "1", A)


# ── a claim's key and holder ─────────────────────────────────────────────────────────────────

def test_two_different_cards_never_share_a_claim_key():
    """`a.b` and `a-b` are two cards; one claim ref for both would let one card's holder hold
    the other."""
    from beeverforge.adapters.forge.base import claim_key

    cards = ["a.b", "a-b", "a_b", "a b", "a/b", "a--b", "a-2Eb", "a_2Eb"]
    keys = [claim_key(c) for c in cards]
    assert len(set(keys)) == len(cards), dict(zip(cards, keys, strict=True))
    assert claim_key("12") == "12" and claim_key("CONT-412") == "CONT-412"
    assert claim_key("acme/web#9") == "9"
    assert all(k.replace("-", "").replace("_", "").isalnum() for k in keys), keys


def test_a_holder_cannot_be_changed_once_made():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        A.deployment = "deploy-b"  # type: ignore[misc]


# ── the deployment's id, and doctor ───────────────────────────────────────────────────────────

def test_the_deployment_id_is_configured_or_derived_from_namespace_and_task_queue(monkeypatch):
    from beeverforge.runtime.claims import deployment_id

    monkeypatch.delenv("BEEVERFORGE_DEPLOYMENT", raising=False)
    monkeypatch.setenv("TEMPORAL_NAMESPACE", "acme-eu")
    assert deployment_id() == "acme-eu/beeverforge-jobs"
    assert deployment_id() == deployment_id(), "stable"

    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "eu-west")
    assert deployment_id() == "eu-west"


def _doctor(shared: tuple[bool, str, str]):
    """Every line `doctor` prints for a project whose `shared_board` probe answers `shared`."""
    from beeverforge.doctor import diagnose
    from tests.pinned_probes import a_fully_pinned_probe_set

    report = diagnose(a_fully_pinned_probe_set(shared_board=lambda: shared))
    return {f.check: f for f in report.findings}


def test_doctor_says_the_deployment_and_shared_board_per_project(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_ROLE", "worker")
    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "eu-west")

    off = _doctor((False, "", ""))
    assert off["deployment"].ok and "eu-west" in off["deployment"].message
    assert off["shared_board"].ok and "shared_board is off" in off["shared_board"].message

    on = _doctor((True, "atomic", "GitHub"))["shared_board"]
    assert on.ok and "shared_board is on" in on.message and "eu-west" in on.message


def test_doctor_refuses_shared_board_on_a_derived_deployment_id(monkeypatch):
    """Two engines that both use the namespace `default` derive the same id and would hold each
    other's claims: a shared board wants the id set, and says how."""
    monkeypatch.setenv("BEEVERFORGE_ROLE", "worker")
    monkeypatch.delenv("BEEVERFORGE_DEPLOYMENT", raising=False)
    monkeypatch.setenv("TEMPORAL_NAMESPACE", "default")

    found = _doctor((True, "atomic", "GitHub"))["shared_board"]
    assert not found.ok
    assert "default/beeverforge-jobs" in found.message
    assert "BEEVERFORGE_DEPLOYMENT" in found.remedy

    assert _doctor((False, "", ""))["shared_board"].ok, "off needs no id"


# DOCTOR JUDGES THE ID THE WORKER USES (reviews of the second and third cuts). The claim reads
# `BEEVERFORGE_DEPLOYMENT` on the worker only, and the panel's `doctor` runs in the panel. So a
# doctor that is not the worker ASKS THE LIVE WORKER, through the engine, which id it claims as
# (`claims.the_workers_deployment`); a worker that does not answer leaves the id unknown, and
# doctor fails closed. No record on disk is read: a record a worker could not overwrite (a file of
# another uid, a read-only volume) named an id the worker no longer used, and doctor passed on it.

def _not_the_worker(monkeypatch, *, own: str = "", worker_says=None) -> list[int]:
    """This process is the panel, with `own` as its variable; the live worker answers
    `worker_says` — `(id, configured)`, or an exception for a worker that did not answer."""
    from beeverforge.runtime import claims

    monkeypatch.setenv("BEEVERFORGE_ROLE", "panel")
    if own:
        monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", own)
    else:
        monkeypatch.delenv("BEEVERFORGE_DEPLOYMENT", raising=False)
    asked: list[int] = []

    def ask():
        asked.append(1)
        if isinstance(worker_says, Exception):
            raise worker_says
        return worker_says

    monkeypatch.setattr(claims, "_ask_the_worker", ask, raising=False)
    getattr(claims, "forget_the_workers_answer", lambda: None)()
    return asked


def test_doctor_off_the_worker_refuses_the_workers_derived_id_whatever_its_own_says(monkeypatch):
    """The panel has the variable, the worker does not: the claims name `default/…`, which another
    engine on the namespace `default` derives too — doctor must not pass on the panel's name."""
    _not_the_worker(monkeypatch, own="the-panels-own-name",
                    worker_says=("default/beeverforge-jobs", False))

    found = _doctor((True, "atomic", "GitHub"))
    assert not found["shared_board"].ok
    assert "default/beeverforge-jobs" in found["shared_board"].message
    assert "BEEVERFORGE_DEPLOYMENT" in found["shared_board"].remedy
    assert "worker" in found["shared_board"].remedy
    assert "default/beeverforge-jobs" in found["deployment"].message
    assert "the-panels-own-name" not in found["deployment"].message


def test_doctor_off_the_worker_passes_the_workers_configured_id_whatever_its_own_says(
        monkeypatch):
    """The worker has the variable, the panel does not: a correct setup, passed, naming the
    worker's id — asked once for both lines."""
    asked = _not_the_worker(monkeypatch, worker_says=("eu-west", True))

    found = _doctor((True, "atomic", "GitHub"))
    assert found["shared_board"].ok, found["shared_board"].message
    assert "eu-west" in found["shared_board"].message and "eu-west" in found["deployment"].message
    assert len(asked) == 1, "one round trip to the worker per doctor, not one per line"


def test_doctor_off_the_worker_that_does_not_answer_fails_closed(monkeypatch):
    _not_the_worker(monkeypatch, own="the-panels-own-name",
                    worker_says=TimeoutError("no worker polled the queue"))

    found = _doctor((True, "atomic", "GitHub"))
    assert not found["shared_board"].ok
    assert "BEEVERFORGE_DEPLOYMENT" in found["shared_board"].remedy
    assert "worker" in found["shared_board"].remedy
    assert found["deployment"].ok, "the id line says what it does not know; it refuses nothing"
    assert "the-panels-own-name" not in found["deployment"].message


def test_doctor_with_shared_board_off_never_asks_the_worker(monkeypatch):
    """Off, the id matters to nothing: no round trip, which a worker that is down would make
    every doctor wait on."""
    asked = _not_the_worker(monkeypatch, worker_says=TimeoutError("down"))

    found = _doctor((False, "", ""))
    assert found["shared_board"].ok and found["deployment"].ok
    assert asked == []


def test_a_record_the_worker_could_not_overwrite_never_passes_doctor(monkeypatch, tmp_path):
    """The reviewer's reproduction: a record naming `eu-west` sits in the state directory, and the
    worker — now derived — could neither overwrite nor remove it (a read-only directory). Doctor
    must judge the worker's live answer, not that record."""
    import json
    import os

    stale = tmp_path / "deployment-worker.json"
    stale.write_text(json.dumps({"id": "eu-west", "configured": True}), encoding="utf-8")
    os.chmod(tmp_path, 0o555)
    try:
        monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path))
        _not_the_worker(monkeypatch, worker_says=("default/beeverforge-jobs", False))

        found = _doctor((True, "atomic", "GitHub"))
        assert not found["shared_board"].ok, found["shared_board"].message
        assert "eu-west" not in found["deployment"].message
    finally:
        os.chmod(tmp_path, 0o755)


def test_doctor_refuses_shared_board_on_a_forge_that_cannot_claim(monkeypatch):
    found = _doctor((True, "unsupported", "Gitea"))["shared_board"]

    assert not found.ok
    assert "Gitea reports claims: unsupported" in found.message
    assert "shared_board off" in found.remedy


def test_the_doctor_probe_reads_the_project_and_its_forges_row(tmp_path):
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.doctor import probes_for

    def _shared_board_probe(project):
        return probes_for(project).shared_board()

    def project(shared: bool) -> Project:
        return Project(name="shop", repo_path=str(tmp_path), shared_board=shared,
                       tracker=ProviderRef(kind="github", repo="acme/app"))

    assert _shared_board_probe(project(False)) == (False, "", "")
    assert _shared_board_probe(project(True)) == (True, "atomic", "GitHub")
