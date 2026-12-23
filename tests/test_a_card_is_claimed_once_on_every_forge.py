# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
import subprocess
import threading

import pytest

from beeverforge.adapters.azure_devops import AzureDevOpsClient, AzureDevOpsError
from beeverforge.adapters.forge.azure_devops import AzureReposForge
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.forge.local import LocalForge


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


def _local(tmp_path) -> LocalForge:
    return LocalForge("shop", str(tmp_path / "shop"), db_path=tmp_path / "board.db")


class NoAtomicCreate:
    """A forge row an add-on wrote before claims existed: nothing to claim with."""

    display_name = "Gitea"
