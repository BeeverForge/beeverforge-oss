"""One stand-in for each vendor, in the vendor's own shapes, shared by every test that needs it.

EACH KEEPS STATE AND ANSWERS FROM IT, at the one place its adapter meets the outside: `gh` for
GitHub, the REST client for Azure DevOps, `_call` for Jira. The local forge and tracker have no
vendor: theirs are the real ones, over a repository and a board file of the test's own. A request
nothing here answers raises, so no test passes on a call nobody meant to make.

WHERE THE SHAPES COME FROM is said on each answer: RECORDED from a live service by a test this kit
was built from, or DOCUMENTED by the vendor and not seen live by anybody here.

THE SCENES ARE SAID IN NO VENDOR'S WORDS (`build`, `comment`, `status`, `push`…), the same on every
class, so one contract (`conformance/contract.py`) is set up the same way on each of them."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from beeverforge.adapters.azure_devops import AzureDevOpsClient, AzureDevOpsError
from beeverforge.contracts.manifest import CheckDecl
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.testing.local_flow import FakeGh

#: The head the pull request opens at, and the one a push moves it to.
FIRST, SECOND = "a1" * 20, "b2" * 20
BRANCH, BASE = "beeverforge/12", "main"
MARKER = "<!-- review -->"
#: The moment the scene starts; every later one is minutes after it.
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def at(minutes: int) -> datetime:
    return START.replace(hour=9 + minutes // 60, minute=minutes % 60)


def _mail(who: str) -> str:
    """`who` where a name is an address already, else one of theirs."""
    return who if "@" in who else f"{who}@example.invalid"


def review_of(commit: str, text: str) -> str:
    """What a review check publishes: its marker, the commit it read and what it found."""
    return f"{MARKER}\n## Review\n\nCommit: `{commit}`\n\n{text}\n"


def _forge(kind: str, repo: str, *, path: Path | str = "/nowhere", **options):
    """The project's forge as a deployment builds it: through the registry, by its kind."""
    from beeverforge.adapters.forge.registry import build_forge

    return build_forge(_project(kind, repo, path, options), token="t")


def _tracker(kind: str, repo: str, **options):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(_project(kind, repo, "/nowhere", options), token="t")


def _project(kind: str, repo: str, path: Path | str, options: dict[str, str]) -> Project:
    ref = ProviderRef(kind=kind, repo=repo, options=options)
    return Project(name="shop", repo_path=str(path), tracker=ref, forge=ref)


class Declared(SimpleNamespace):
    """A manifest that declares where the findings of the named checks live."""

    def __init__(self, author: str, *names: str) -> None:
        super().__init__(checks={n: CheckDecl(findings="comment", marker=MARKER, author=author)
                                 for n in names})


# ═══ GitHub: `gh` ═══════════════════════════════════════════════════════════════════════════════

class GitHub(FakeGh):
    """The `gh` CLI over one repository, its one pull request and its issues.

    Built on `testing.local_flow.FakeGh`, whose checks and comments were RECORDED from gh 2.102.0.
    The commit's statuses and check runs, the arming, the threads, the rules of a branch and the
    files of a pull request are as the tests of those reads hold them."""

    repo = "testbed/app"
    pr = "https://github.com/testbed/app/pull/1"  # vendor-url-ok: the address a real one has
    its_repository = "testbed/app"
    reviewer, stranger, person = "github-actions", "mallory", "ana"
    #: whether the service can be told to merge a pull request by itself
    arms = True

    def __init__(self, _tmp: Path | None = None) -> None:
        super().__init__(head=FIRST)
        self.reruns: list[str] = []
        self.merged_at: list[str] = []
        self._logs: dict[str, str] = {}
        self._statuses: dict[str, list[dict]] = {}
        self._armed_by = ""
        self._threads: list[dict] = []
        self._files: list[tuple[str, str]] = []
        self._tags: list[dict] = []
        self._dark: tuple[str, ...] = ()
        self.issues: dict[str, dict] = {}
        self.history = [(FIRST, "the-factory")]

    # ── the adapters ────────────────────────────────────────────────────────────────────────────

    def forge(self):
        forge = _forge("github", self.repo)
        vars(forge)["_gh"] = self  # the one place it meets `gh`
        return forge

    def tracker(self):
        tracker = _tracker("github", self.repo)
        vars(tracker)["_gh"] = self
        return tracker

    # ── the scene ───────────────────────────────────────────────────────────────────────────────

    def push(self, by: str = "the-factory") -> str:
        self.head = SECOND
        self.history.append((SECOND, by))
        return self.head

    def tag(self, name: str, *, annotated: bool = False) -> None:
        """A tag of the head. An annotated one is listed the same: with the commit it names."""
        self._tags.append({"name": name, "commit": {"sha": self.head}})

    def build(self, name: str, *, red: bool, log: str = "", step: str = "tests",
              required: bool = True) -> None:
        self.set_check(name, "fail" if red else "pass", workflow="ci")
        if required:
            self.required.add(name)
        run = next(c for c in self.checks if c["name"] == name)["link"].rsplit("/", 1)[-1]
        # `job<TAB>step<TAB>text`, as `gh run view --log-failed` prints it
        self._logs[run] = "".join(f"{name}\t{step}\t{line}\n" for line in log.splitlines())

    def posted(self, name: str, *, red: bool) -> None:
        """A required check another service reports: red or green, and no log."""
        self.set_check(name, "fail" if red else "pass")
        self.required.add(name)

    def status(self, name: str, state: str) -> None:
        """`state` said of `name` on the commit the pull request stands at, newest first."""
        self._statuses.setdefault(self.head, []).insert(0, {"context": name, "state": state})

    def write(self, author: str, text: str) -> None:
        self.comment(text, login=author)

    def thread(self, author: str, text: str, *, path: str, line: int, standing: bool) -> None:
        self._threads.append({"isResolved": not standing, "path": path, "line": line, "comments": {
            "nodes": [{"author": {"login": author}, "body": text, "url": self.pr,
                       "viewerDidAuthor": False}]}})

    def arm(self, who: str) -> bool:
        self._armed_by = {"us": "the-factory"}.get(who, who)
        return True

    def changes(self, *, added: str, changed: str, removed: str) -> None:
        self._files = [("added", added), ("modified", changed), ("removed", removed)]

    def dark(self, *what: str) -> None:
        """The reads of `what` (`comments`, `statuses`, `cards`) stop being answered."""
        self._dark = what

    # ── cards ───────────────────────────────────────────────────────────────────────────────────

    def card(self, title: str) -> str:
        number = str(len(self.issues) + 1)
        self.issues[number] = {"title": title, "said": [], "children": []}
        return number

    def say(self, ref: str, text: str, minute: int) -> None:
        self.issues[ref]["said"].append((at(minute), text))

    def touch(self, ref: str, minute: int) -> None:
        """The card changed, and nobody wrote on it: an issue's comments are read by themselves."""

    def title_of(self, ref: str) -> str:
        return self.issues[ref]["title"]

    # ── what `gh` answers ───────────────────────────────────────────────────────────────────────

    def __call__(self, args: list[str], timeout: int = 120, *,
                 stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        asked = " ".join(args)
        if args[:2] == ["pr", "view"] and "baseRefName" in asked:
            self.calls.append(list(args))
            return self._ok({"headRefName": BRANCH, "baseRefName": BASE, "headRefOid": self.head})
        if args[:2] in (["pr", "checks"], ["pr", "view"]):
            if "comments" in self._dark and "comments" in asked:
                return self._no("HTTP 502")
            done = super().__call__(args, timeout)
            if "-q" in args and done.returncode == 0:     # `-q .headRefOid`: the field's own text
                done.stdout = json.loads(done.stdout)[args[args.index("-q") + 1][1:]] + "\n"
            return done
        self.calls.append(list(args))
        if args[:2] == ["run", "view"]:
            return subprocess.CompletedProcess(args, 0, self._logs[args[2]], "")
        if args[:2] == ["run", "rerun"]:
            self.reruns.append(next(c["name"] for c in self.checks
                                    if c["link"].endswith("/" + args[2])))
            return self._ok("")
        if args[:2] == ["pr", "merge"]:
            if args[args.index("--match-head-commit") + 1] != self.head:
                return self._no("GraphQL: Head branch was modified. Review and try again.")
            self.merged_at.append(self.head)
            return self._ok("")
        if args[:2] == ["issue", "edit"]:
            self.issues[args[2]]["title"] = args[args.index("--title") + 1]
            return self._ok("")
        if args[0] == "api":
            return self._api(args, asked)
        raise AssertionError(f"no answer here for: gh {asked}")

    def _api(self, args: list[str], asked: str) -> subprocess.CompletedProcess[str]:
        path = next((a for a in args[1:] if a.startswith("repos/")), "")
        if "autoMergeRequest" in asked:
            request = {"enabledBy": {"login": self._armed_by}} if self._armed_by else None
            return self._ok({"data": {"viewer": {"login": "the-factory"}, "repository": {
                "pullRequest": {"state": "OPEN", "autoMergeRequest": request}}}})
        if "reviewThreads" in asked:
            return self._ok({"data": {"repository": {"pullRequest": {
                "reviewThreads": {"nodes": self._threads}, "reviews": {"nodes": []}}}}})
        if found := re.search(r"/commits/(\w+)/(statuses|check-runs)", path):
            if "statuses" in self._dark:
                return self._no("HTTP 502")
            return self._ok(self._statuses.get(found.group(1), [])
                            if found.group(2) == "statuses" else {"check_runs": []})
        if "/rules/branches/" in path:
            return self._ok([{"type": "required_status_checks", "parameters": {
                "required_status_checks": [{"context": n} for n in sorted(self.required)]}}])
        if "/tags?" in path:
            return self._ok(self._tags)
        if path.endswith(f"/branches/{BASE}"):
            return self._ok({"protected": True, "protection": {"enabled": False}})
        if "/pulls/1/files" in path:
            return self._ok("\n".join(json.dumps([how, name, None]) for how, name in self._files))
        if "/pulls/1/commits" in path:      # oldest first, a row as the caller's `--jq` makes it
            return self._ok("\n".join(json.dumps([sha, by, by, by, _mail(by), by, _mail(by)])
                                      for sha, by in self.history))
        if "/issues/comments?" in path:
            if "cards" in self._dark:
                return self._no("HTTP 502")
            since = datetime.fromisoformat(re.search(r"since=([^&]+)", path).group(1)
                                           .replace("%3A", ":").replace("%2B", "+"))
            # vendor-url-ok: the `issue_url` GitHub answers a comment with
            return self._ok("\n".join(f"https://api.github.com/repos/{self.repo}/issues/{n}"
                                      for n, i in self.issues.items()
                                      for when, _text in i["said"] if when >= since))
        if found := re.search(r"/issues/(\d+)/sub_issues", path):
            kids = self.issues[found.group(1)]["children"]
            if "POST" in args:
                kids.append(asked.rsplit("sub_issue_id=", 1)[1].removeprefix("900"))
                return self._ok("")
            return self._ok("\n".join(kids))
        if found := re.search(r"/issues/(\d+)$", path):   # an issue's id is not its number
            return self._ok(f"900{found.group(1)}")
        raise AssertionError(f"no answer here for: gh {asked}")

    @staticmethod
    def _ok(answer: object) -> subprocess.CompletedProcess[str]:
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return subprocess.CompletedProcess(["gh"], 0, text, "")

    @staticmethod
    def _no(why: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["gh"], 1, "", f"gh: {why}")


# ═══ Azure DevOps: its REST API ═════════════════════════════════════════════════════════════════

#: The branch policies by their well-known type ids, with the name each type has.
BUILD = ("0609b952-1397-4640-95ec-e00a01b2c241", "Build")
STATUS = ("cbdc66da-9728-4af8-aada-9a5a32e4a226", "Status")


class AzureDevOps:
    """One Azure DevOps project: its repository, one pull request, and its work items, as
    `AzureDevOpsClient` meets them.

    RECORDED from a live organisation by the tests these answers were taken from: the pull request,
    a build's evaluation and its context, the identity, a build's timeline and log, a completion
    that names a commit which is not the head (TF401192), a work item, a WIQL query with a time, a
    work item's comments. DOCUMENTED by Microsoft (REST 7.1), and not seen live by anybody here:
    the statuses of a commit and of a pull request, a pull request's iterations, a status policy's
    settings, a thread by a service's own account, the
    commits of a pull request and who pushed one, the tags of a repository with the commit an
    annotated one names, and `System.CommentCount` asked for by name."""

    repo = "app"
    pr = "https://dev.azure.com/acme/shop/_git/app/pullrequest/7"  # vendor-url-ok: as a real one
    its_repository = "shop/app"
    reviewer, stranger, person = "Build\\5f1c", "mallory@acme.example", "ana@acme.example"
    arms = True

    #: The real client's, over this one's `call`: a route that answers no collection is refused here
    #: as it is there.
    values = AzureDevOpsClient.values

    def __init__(self, _tmp: Path | None = None) -> None:
        self.head = FIRST
        self.calls: list[tuple[str, str]] = []
        self.reruns: list[str] = []
        self.merged_at: list[str] = []
        self.policies: list[dict] = []
        self.threads: list[dict] = []
        self.commit_statuses: dict[str, list[dict]] = {}
        self.pr_statuses: list[dict] = []
        self.iterations = [FIRST]
        self._logs: dict[int, tuple[str, str]] = {}
        self._armed_by = ""
        self._files: list[tuple[str, str]] = []
        self._tags: list[tuple[str, str, bool]] = []
        self._dark: tuple[str, ...] = ()
        self.items: dict[int, dict] = {}
        self.history = [(FIRST, "the-factory")]

    # ── the adapters ────────────────────────────────────────────────────────────────────────────

    def forge(self):
        forge = _forge("azure_devops", self.repo, organization="acme", project="shop")
        vars(forge)["_client"] = lambda: self
        return forge

    def tracker(self):
        tracker = _tracker("azure_devops", "shop", organization="acme", project="shop")
        tracker.ado = self
        return tracker

    # ── the scene ───────────────────────────────────────────────────────────────────────────────

    def push(self, by: str = "the-factory") -> str:
        self.head = SECOND
        self.iterations.append(SECOND)
        self.history.append((SECOND, by))
        return self.head

    def tag(self, name: str, *, annotated: bool = False) -> None:
        self._tags.append((name, self.head, annotated))

    def policy(self, kind: tuple[str, str], status: str, *, required: bool = True,
               context: dict | None = None, **settings) -> dict:
        """One policy of the branch and how it stands on the pull request. The same record answers
        `policy/configurations`, which is what the service evaluates."""
        number = len(self.policies) + 1
        record = {"evaluationId": f"{number:08d}-0000-0000-0000-000000000000", "status": status,
                  "context": context, "configuration": {
                      "id": number, "isEnabled": True, "isBlocking": required, "isDeleted": False,
                      "type": {"id": kind[0], "displayName": kind[1]},
                      "settings": {"scope": [{"refName": f"refs/heads/{BASE}", "matchKind": "Exact",
                                              "repositoryId": "r-1"}], **settings}}}
        self.policies.append(record)
        return record

    def build(self, name: str, *, red: bool, log: str = "", step: str = "tests",
              required: bool = True) -> None:
        number = 40 + len(self.policies)
        self._logs[number] = (step, log)
        self.policy(BUILD, "rejected" if red else "approved", required=required, displayName=name,
                    context={"buildId": number, "buildDefinitionName": name, "isExpired": False,
                             "lastMergeSourceCommitId": self.head, "lastMergeCommitId": "c" * 40})

    def posted(self, name: str, *, red: bool) -> None:
        genre, _, leaf = name.rpartition("/")
        self.policy(STATUS, "rejected" if red else "approved", statusGenre=genre, statusName=leaf)

    def status(self, name: str, state: str) -> None:
        genre, _, leaf = name.rpartition("/")
        rows = self.commit_statuses.setdefault(self.head, [])
        rows.append({"id": len(rows) + 1, "state": {"success": "succeeded", "failure": "failed"}
                     .get(state, state), "context": {"genre": genre, "name": leaf}})

    def write(self, author: str, text: str) -> None:
        self._thread(author, text, status="closed", where=None)

    def thread(self, author: str, text: str, *, path: str, line: int, standing: bool) -> None:
        self._thread(author, text, status="active" if standing else "fixed",
                     where={"filePath": f"/{path}", "rightFileStart": {"line": line}})

    def _thread(self, author: str, text: str, *, status: str, where: dict | None) -> None:
        number = len(self.threads)
        self.threads.append({
            "id": number + 1, "status": status, "isDeleted": False, "threadContext": where,
            "comments": [{"id": 1, "commentType": "text", "content": text,
                          "publishedDate": f"{at(number):%Y-%m-%dT%H:%M:%S}.74Z",
                          "author": {"id": f"id-of-{author}", "displayName": "A Display Name",
                                     "uniqueName": author}}]})

    def arm(self, who: str) -> bool:
        self._armed_by = {"us": "the-factory"}.get(who, who)
        return True

    def changes(self, *, added: str, changed: str, removed: str) -> None:
        self._files = [("add", added), ("edit", changed), ("delete", removed)]

    def dark(self, *what: str) -> None:
        self._dark = what

    # ── cards ───────────────────────────────────────────────────────────────────────────────────

    def card(self, title: str) -> str:
        number = len(self.items) + 1
        self.items[number] = {"title": title, "changed": START, "said": [], "children": []}
        return str(number)

    def say(self, ref: str, text: str, minute: int) -> None:
        self.items[int(ref)]["said"].append((at(minute), text))
        self.touch(ref, minute)

    def touch(self, ref: str, minute: int) -> None:
        item = self.items[int(ref)]
        item["changed"] = max(item["changed"], at(minute))

    def title_of(self, ref: str) -> str:
        return self.items[int(ref)]["title"]

    # ── what the service answers ────────────────────────────────────────────────────────────────

    def call(self, method: str, path: str, *, body=None, params=None, project_scoped: bool = True,
             content_type: str = "application/json", api_version: str | None = None) -> dict:
        self.calls.append((method, path))
        if "comments" in self._dark and path.endswith("/threads") \
                or "statuses" in self._dark and path.endswith("/statuses") \
                or "cards" in self._dark and path.startswith("wit/"):
            raise AzureDevOpsError(f"{method} {path} failed: HTTP 503")
        answer = (self._work(method, path, body, dict(params or {})) if path.startswith("wit/")
                  else self._code(method, path, body, dict(params or {})))
        if answer is None:
            raise AssertionError(f"no answer here for: {method} {path}")
        return answer if isinstance(answer, dict) else {"value": answer, "count": len(answer)}

    def _pull_request(self) -> dict:
        return {"pullRequestId": 7, "status": "active", "mergeStatus": "succeeded",
                "sourceRefName": f"refs/heads/{BRANCH}", "targetRefName": f"refs/heads/{BASE}",
                "lastMergeSourceCommit": {"commitId": self.head},
                "lastMergeTargetCommit": {"commitId": "d" * 40},
                "repository": {"id": "r-1", "name": self.repo,
                               "project": {"id": "p-1", "name": "shop"}},
                **({"autoCompleteSetBy": {"id": self._armed_by, "displayName": self._armed_by}}
                   if self._armed_by else {})}

    def _code(self, method: str, path: str, body, params: dict) -> dict | list | None:
        repo = f"git/repositories/{self.repo}"
        one = f"{repo}/pullrequests/7"
        if method == "PATCH" and path == one:
            if body["lastMergeSourceCommit"]["commitId"] != self.head:
                raise AzureDevOpsError("HTTP 409: TF401192: The source branch has been modified")
            self.merged_at.append(self.head)
            return self._pull_request()
        if path.startswith("policy/evaluations/") and method == "PATCH":
            record = next(p for p in self.policies if path.endswith(p["evaluationId"]))
            self.reruns.append(record["configuration"]["settings"]["displayName"])
            return {**record, "status": "queued"}
        if found := re.fullmatch(rf"{repo}/commits/(\w+)/statuses", path):
            rows = self.commit_statuses.get(found.group(1), [])
            last = {(r["context"].get("genre"), r["context"].get("name")): r for r in rows}
            return list(last.values()) if params.get("latestOnly") == "true" else rows
        if path == f"{one}/commits":        # newest first, and nobody named: a commit's own read
            skip, top = int(params.get("$skip", 0)), int(params.get("$top", 100))   # says who
            return [{"commitId": sha} for sha, _by in self.history[::-1][skip:skip + top]]
        if found := re.fullmatch(rf"{repo}/commits/(\w+)", path):
            n, by = next((n, by) for n, (sha, by) in enumerate(self.history)
                         if sha == found.group(1))
            return {"commitId": found.group(1), "push": {
                "date": at(n).isoformat(),
                "pushedBy": {"id": by, "displayName": by, "uniqueName": _mail(by)}}}
        if path == f"{repo}/refs" and params.get("filter") == f"heads/{BRANCH}":
            # the branch's own tip: a push moves it at once, which the merge's last computed
            # source commit does not do on the real service
            return [{"name": f"refs/heads/{BRANCH}", "objectId": self.head}]
        if path == f"{repo}/refs" and params.get("filter") == "tags/":
            # an annotated tag is an object of its own; its commit is said only when asked for
            peeled = params.get("peelTags") == "true"
            return [{"name": f"refs/tags/{name}", "objectId": "e" * 40 if annotated else sha,
                     **({"peeledObjectId": sha} if annotated and peeled else {})}
                    for name, sha, annotated in self._tags]
        if found := re.fullmatch(r"build/builds/(\d+)/timeline", path):
            step, _log = self._logs[int(found.group(1))]
            return {"records": [{"type": "Task", "name": step, "result": "failed",
                                 "log": {"id": 9}}]}
        if found := re.fullmatch(r"build/builds/(\d+)/logs/9", path):
            return self._logs[int(found.group(1))][1].splitlines()
        return {
            "connectionData": {"authenticatedUser": {"id": "the-factory"}},
            "git/pullrequests/7": self._pull_request(), one: self._pull_request(),
            repo: {"id": "r-1", "name": self.repo},
            "policy/evaluations": self.policies,
            "policy/configurations": [p["configuration"] for p in self.policies],
            f"{one}/threads": self.threads, f"{one}/statuses": self.pr_statuses,
            f"{one}/iterations": [{"id": n, "sourceRefCommit": {"commitId": sha}}
                                  for n, sha in enumerate(self.iterations, 1)],
            f"{repo}/diffs/commits": {"allChangesIncluded": True, "changes": [
                {"changeType": how, "item": {"path": f"/{name}"}} for how, name in self._files]},
        }.get(path)

    def _work(self, method: str, path: str, body, params: dict) -> dict | list | None:
        if path == "wit/wiql":
            since = re.search(r"\[System.ChangedDate\] >= '([^']+)'", body["query"])
            # RECORDED: a time in the query is refused unless the request says it carries one
            if since and params.get("timePrecision") != "true":
                raise AzureDevOpsError("HTTP 400: You cannot supply a time with the date")
            floor = datetime.fromisoformat(since.group(1)) if since else START
            return {"workItems": [{"id": n} for n, i in self.items.items()
                                  if i["changed"] >= floor]}
        if path == "wit/workitems":
            wanted = [int(n) for n in params["ids"].split(",")]
            if len(wanted) > 200:       # DOCUMENTED: more is refused, not cut
                raise AzureDevOpsError("HTTP 400: the maximum number of ids per request is 200")
            return [{"id": n, "fields": {"System.Id": n,
                                         "System.CommentCount": len(self.items[n]["said"])}}
                    for n in wanted]
        if found := re.fullmatch(r"wit/workItems/(\d+)/comments", path):
            said = [{"text": text, "format": "markdown", "createdBy": {"uniqueName": self.person},
                     "createdDate": f"{when:%Y-%m-%dT%H:%M:%S}.00Z"}
                    for when, text in self.items[int(found.group(1))]["said"]]
            rows = said[::-1] if params.get("order") != "asc" else said
            return {"totalCount": len(rows), "comments": rows[:params.get("$top")]}
        if found := re.fullmatch(r"wit/workitems/(\d+)", path):
            number = int(found.group(1))
            for op in body or []:
                if op["path"] == "/fields/System.Title":
                    self.items[number]["title"] = op["value"]
                elif op["path"] == "/relations/-":
                    parent = int(op["value"]["url"].rsplit("/", 1)[-1])
                    self.items[parent]["children"].append(number)
            # vendor-url-ok: the address the service gives a work item
            here = "https://dev.azure.com/acme/_apis/wit/workItems"
            return {"id": number, "url": f"{here}/{number}", "relations": [
                {"rel": "System.LinkTypes.Hierarchy-Forward", "url": f"{here}/{n}"}
                for n in self.items[number]["children"]]}
        return None


# ═══ Jira: its REST API, the tracker alone ══════════════════════════════════════════════════════

class Jira:
    """One Jira project, as `JiraTracker._call` meets it: an issue's edit and the search by parent,
    in the shapes Jira Cloud's REST v3 documents and the tracker's own tests hold."""

    def __init__(self, _tmp: Path | None = None) -> None:
        self.issues: dict[str, dict] = {}

    def tracker(self):
        tracker = _tracker("jira", "SHOP", site="https://acme.example", project_key="SHOP",
                           email="f@acme.example")
        vars(tracker)["_call"] = self._call
        return tracker

    def card(self, title: str) -> str:
        key = f"SHOP-{len(self.issues) + 1}"
        self.issues[key] = {"summary": title}
        return key

    def title_of(self, ref: str) -> str:
        return self.issues[ref]["summary"]

    def _call(self, method: str, path: str, payload: dict | None = None, **_kw) -> dict:
        if method == "PUT" and path.startswith("issue/"):
            self.issues[path.removeprefix("issue/")].update(payload["fields"])
            return {}
        if path == "search/jql" and (found := re.fullmatch(r'parent = "([^"]+)"', payload["jql"])):
            return {"isLast": True, "issues": [{"key": k} for k, f in self.issues.items()
                                               if f.get("parent") == {"key": found.group(1)}]}
        raise AssertionError(f"no answer here for: {method} {path}")


# ═══ the person's own machine ═══════════════════════════════════════════════════════════════════

@dataclass
class Local:
    """The local forge over a real git repository, and the local tracker over a real board file."""

    tmp: Path
    arms = False
    person = "ana"
    its_repository = ""     # the project's own, which is never named

    def __post_init__(self) -> None:
        self.path = self.tmp / "app"
        self.path.mkdir(parents=True, exist_ok=True)
        self.db = self.tmp / "board.db"
        self._git("init", "-q", "-b", BASE)
        (self.path / "kept.py").write_text("kept = 1\n")
        (self.path / "gone.py").write_text("gone = 1\n")
        self._commit("start")
        self._git("checkout", "-q", "-b", BRANCH)
        self._git("commit", "-q", "--allow-empty", "-m", "the change")
        self._git("checkout", "-q", BASE)
        self.pr = self.forge().open_pr(head=BRANCH, base=BASE, title="t", body="b")

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
            cwd=self.path, capture_output=True, text=True, check=True).stdout.strip()

    def _commit(self, message: str) -> None:
        self._git("add", "-A")
        self._git("commit", "-q", "-m", message)

    @property
    def head(self) -> str:
        return self._git("rev-parse", BRANCH)

    def forge(self):
        return _forge("local", "shop", path=self.path, board_db=str(self.db))

    def tracker(self):
        return _tracker("local", "shop", board_db=str(self.db))

    def push(self, by: str = "t") -> str:
        self._git("checkout", "-q", BRANCH)
        self._git("-c", f"user.name={by}", "-c", f"user.email={_mail(by)}",
                  "commit", "-q", "--allow-empty", "-m", "another pass")
        self._git("checkout", "-q", BASE)
        return self.head

    def tag(self, name: str, *, annotated: bool = False) -> None:
        self._git("tag", *(("-a", "-m", name) if annotated else ()), name, BRANCH)

    def arm(self, who: str) -> bool:
        return False            # a merge here is made at once or refused: none waits

    def changes(self, *, added: str, changed: str, removed: str) -> None:
        self._git("checkout", "-q", BRANCH)
        (self.path / added).write_text("added = 1\n")
        (self.path / changed).write_text("kept = 2\n")
        (self.path / removed).unlink()
        self._commit("the files")
        self._git("checkout", "-q", BASE)

    def card(self, title: str) -> str:
        return self.tracker().create_ticket(title=title, body="").lstrip("#")

    def say(self, ref: str, text: str, minute: int) -> None:
        self.tracker().say(ref, text, author=self.person)
        self._at(minute, "comments", "created_at", ref)

    def touch(self, ref: str, minute: int) -> None:
        self._at(minute, "cards", "updated_at", ref)

    def _at(self, minute: int, table: str, column: str, ref: str) -> None:
        from beeverforge.adapters.board_db import connect

        with connect(self.db, write=True) as conn:
            conn.execute(f"UPDATE {table} SET {column} = ? WHERE ref = ?",
                         (at(minute).isoformat(), int(ref)))

    def title_of(self, ref: str) -> str:
        return self.tracker().get_ticket(ref).title

    def dark(self, *what: str) -> None:
        self.db.write_bytes(b"this is no board file")


#: The stand-in of each shipped adapter, by the kind a project names it with.
VENDORS = {"github": GitHub, "azure_devops": AzureDevOps, "jira": Jira, "local": Local}
