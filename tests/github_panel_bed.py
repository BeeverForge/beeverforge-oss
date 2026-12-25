"""`panel_reads_bed.Bed` on GitHub's OWN adapters, with one job running.

WHAT IS REAL: the API app, the registry, the GitHub tracker, board and forge adapters, the
repositories (bare, on this machine) and the box proof.
WHAT IS STOOD IN FOR: GitHub. `gh` is answered from memory by `Hub`, the clone address of a
repository is its bare copy here, and the engine is `the_engine_double`. Every `gh` call and every
git question to a remote is counted, and so is every parse of the registry file.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import UTC, datetime, timedelta

from tests.panel_reads_bed import ADMIN, PROJECT, Bed, Calls, origin_of
from tests.the_engine_double import Engine

OWNER = "bed"
REPO = f"{OWNER}/{PROJECT}"
JOB = f"beeverforge-{PROJECT}-90"


class Hub:
    """One repository's issues and its Projects board, as `gh` answers them."""

    def __init__(self, calls: Calls, cards: int) -> None:
        from beeverforge.adapters.board.columns import CANONICAL_COLUMNS

        self.calls = calls
        self.columns = list(CANONICAL_COLUMNS.values())
        self.backlog = CANONICAL_COLUMNS["backlog"]
        self.issues: dict[int, dict] = {}
        self._clock = datetime(2026, 1, 1, tzinfo=UTC)
        #: when anything on the board last changed, as the board says it
        self.changed = self._stamp()
        for _ in range(cards):
            self.file(f"card {len(self.issues) + 1}")

    def _stamp(self) -> str:
        self._clock += timedelta(minutes=1)
        return self._clock.strftime("%Y-%m-%dT%H:%M:%SZ")

    # ── what somebody does on GitHub ────────────────────────────────────────────────────────────
    def file(self, title: str, body: str = "## Objective\n\nA change\n") -> int:
        number = len(self.issues) + 1
        self.issues[number] = {
            "number": number, "title": title, "body": body,
            "state": "OPEN", "stateReason": "", "labels": [], "assignees": [],
            "author": {"login": "someone"}, "updatedAt": self._stamp(), "comments": [],
            "status": self.backlog}
        self.changed = self._stamp()
        return number

    def drag(self, number: int, column: str) -> None:
        """Moved on the board alone: the issue says nothing changed, the board says when."""
        self.issues[number]["status"] = column
        self.changed = self._stamp()

    def take_off(self, number: int) -> None:
        """Taken off the board and deleted: nothing left there carries the date of it."""
        del self.issues[number]

    def rename(self, column: str, to: str) -> None:
        self.columns[self.columns.index(column)] = to
        for issue in self.issues.values():
            issue["status"] = to if issue["status"] == column else issue["status"]

    def comment(self, number: int, body: str) -> None:
        self.issues[number]["comments"].append(
            {"author": {"login": "someone"}, "body": body, "createdAt": self._stamp(),
             "viewerDidAuthor": False})
        self.issues[number]["updatedAt"] = self._stamp()

    # ── `gh` ────────────────────────────────────────────────────────────────────────────────────
    def run(self, argv: list[str]) -> subprocess.CompletedProcess:
        args = argv[1:]
        name, answer = self._answer(args)
        self.calls.one(f"gh {name}")
        if answer is None:
            return subprocess.CompletedProcess(argv, 1, "", f"this Hub does not answer {args}")
        return subprocess.CompletedProcess(argv, 0, answer, "")

    def _answer(self, args: list[str]) -> tuple[str, str | None]:
        def after(flag: str) -> str:
            return args[args.index(flag) + 1] if flag in args else ""

        if args[:2] == ["issue", "list"]:
            wanted, search = after("--state"), after("--search")
            since = next((t.removeprefix("updated:>=") for t in search.split()
                          if t.startswith("updated:>=")), "")
            rows = [i for i in self.issues.values()
                    if wanted in ("all", i["state"].lower()) and i["updatedAt"] >= since]
            rows.sort(key=lambda i: i["updatedAt"], reverse=True)
            fields = after("--json").split(",")
            return "issue list", json.dumps(
                [{f: i[f] for f in fields} for i in rows[:int(after("--limit"))]])
        if args[:2] == ["issue", "view"]:
            fields = after("--json").split(",")
            issue = self.issues.get(int(args[2]))
            return (f"issue view {after('--json').split(',')[0]}",
                    None if issue is None else json.dumps({f: issue[f] for f in fields}))
        if args[:2] == ["api", "rate_limit"]:
            pool = {"remaining": 4900, "limit": 5000, "reset": int(time.time()) + 3600}
            return "api rate_limit", json.dumps({"resources": {"core": pool, "graphql": pool}})
        if args[:2] == ["api", f"users/{OWNER}"]:
            return "api users", "Organization\n"
        if args[:2] == ["api", "graphql"]:
            return self._graphql(next(a[6:] for a in args if a.startswith("query=")), args)
        return " ".join(args[:2]), None

    def _graphql(self, query: str, args: list[str]) -> tuple[str, str | None]:
        rate = {"cost": 1, "limit": 5000, "remaining": 4900, "resetAt": "2030-01-01T00:00:00Z"}
        given = dict(a.split("=", 1) for a in args if "=" in a and not a.startswith("query="))
        if "updateProjectV2ItemFieldValue" in query:
            self.drag(int(given["item"].removeprefix("item")),
                      self.columns[int(given["option"].removeprefix("o"))])
            return "graphql move", json.dumps({"data": {}})
        if "addProjectV2ItemById" in query:
            item = {"id": "item" + given["content"].removeprefix("C")}
            return "graphql add", json.dumps({"data": {"addProjectV2ItemById": {"item": item}}})
        if "issue(number: $number) { id }" in query:
            issue = {"id": f"C{given['number']}"}
            return "graphql issue id", json.dumps({"data": {"repository": {"issue": issue}}})
        if "blockedBy" in query:
            return "graphql relations", json.dumps({"data": {"repository": {}}})
        if "projectV2" not in query:
            return "graphql rateLimit", json.dumps({"data": {"rateLimit": rate}})
        if "organization(login" not in query:
            return "graphql board", None
        project = {"id": "P", "updatedAt": self.changed, "field": {"id": "F", "options": [
            {"id": f"o{n}", "name": name} for n, name in enumerate(self.columns)]},
            "items": {"totalCount": len(self.issues)}}
        whole = "items(first:100" in query
        if whole:
            project["items"] |= {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [
                {"id": f"item{n}", "content": {"number": n, "repository": {"nameWithOwner": REPO},
                                               "labels": {"nodes": []}},
                 "fieldValueByName": {"name": i["status"]}} for n, i in self.issues.items()]}
        return ("graphql cards" if whole else
                "graphql changed" if "items(first:1)" in query else "graphql columns",
                json.dumps({"data": {"rateLimit": rate, "organization": {"projectV2": project}}}))


def forget_everything() -> None:
    """Every memory of this process that could answer a read of another test's deployment."""
    from beeverforge.adapters.tracker import github_project
    from beeverforge.api import app
    from beeverforge.floor import reading
    from beeverforge.product.board import forget_board
    from beeverforge.runtime.temporal import view

    forget_board()
    github_project._SHARED_BOARD.drop()
    github_project._KEPT_BOARDS.drop()
    github_project._SHARED_RATE.drop()
    github_project._META_CACHE.clear()
    github_project._HOLD.clear()
    github_project._OWNER_KIND.clear()
    reading.forget_intake()
    reading.forget_budget()
    view.forget_jobs()
    app._box_memo.clear()
    app._SHOWN.clear()


class GitHubBed(Bed):
    def __init__(self, root, monkeypatch, git_bed, *, cards: int = 95) -> None:
        self.parses = 0
        self.engine = Engine()
        self._cards = cards
        monkeypatch.setenv("BEEVERFORGE_BOT_TOKEN", "bed-token")
        for name in ("GH_HOST", "GITHUB_HOST", "BEEVERFORGE_PANEL_TOKEN",
                     "BEEVERFORGE_PANEL_TOKENS", "BEEVERFORGE_IDENTITY"):
            monkeypatch.delenv(name, raising=False)
        forget_everything()
        super().__init__(root, monkeypatch, git_bed, cards=cards)
        self._start_the_engine(monkeypatch)
        self._count_the_parses(monkeypatch)
        self.calls.take()

    def _stand_in_the_forge(self, monkeypatch) -> None:
        from beeverforge import box_prove
        from beeverforge.adapters.forge.github import GitHubForge

        self.hub = Hub(self.calls, self._cards)
        monkeypatch.setattr(GitHubForge, "clone_url", lambda forge, repo="", **_kw: origin_of(
            self.origins, (repo or REPO).split("/")[-1]).as_uri())
        monkeypatch.setattr(box_prove, "_current_digest", lambda image: "sha256:bed")
        real = subprocess.run

        def run(command, *args, **kwargs):
            if isinstance(command, (list, tuple)) and command:
                if command[0] == "gh":
                    return self.hub.run(list(command))
                if command[0] == "docker":
                    return subprocess.CompletedProcess(command, 1, "", "")
                if command[0] == "git":
                    for verb in ("ls-remote", "fetch", "clone"):
                        if verb in command:
                            self.calls.one(f"git {verb}")
            return real(command, *args, **kwargs)

        monkeypatch.setattr(subprocess, "run", run)

    def _register(self):
        from beeverforge.contracts.product import ProductConfig
        from beeverforge.contracts.project import Project, ProviderRef
        from beeverforge.registry import ProjectRegistry

        forge = ProviderRef(kind="github", repo=REPO)
        tracker = ProviderRef(kind="github", repo=REPO,
                              options={"board_owner": OWNER, "board_number": "1"})
        registry = ProjectRegistry()
        registry.add(Project(name=PROJECT, language="en", tracker=tracker, forge=forge,
                             repo_path=origin_of(self.origins, PROJECT).as_uri(),
                             product=ProductConfig(docs_repo="bed/context", admins=[ADMIN])))
        return registry.get(PROJECT)

    def _fill_the_board(self, cards: int) -> None:
        """The hub already holds the cards."""

    def _start_the_engine(self, monkeypatch) -> None:
        from beeverforge.runtime.temporal.schedule import (
            PRODUCT_SCHEDULE_PREFIX,
            SCHEDULE_ID,
            WATCH_SCHEDULE_PREFIX,
        )

        self.engine.job(JOB, title="card 90")
        self.engine.schedule(SCHEDULE_ID, fired_ago=timedelta(seconds=5))
        for prefix in (WATCH_SCHEDULE_PREFIX, PRODUCT_SCHEDULE_PREFIX):
            self.engine.schedule(f"{prefix}-{PROJECT}", every=timedelta(hours=1))

        async def connect(*_a, **_kw):
            return self.engine

        monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", connect)
        monkeypatch.setattr("beeverforge.runtime.temporal.view.temporal_config",
                            lambda: ("engine:7233", "default"))

    def _count_the_parses(self, monkeypatch) -> None:
        from beeverforge.registry import ProjectRegistry

        real = ProjectRegistry._document

        def document(registry):
            self.parses += 1
            return real(registry)

        monkeypatch.setattr(ProjectRegistry, "_document", document)
        # a file written this moment is not remembered (`registry._SETTLED_NS`): age it
        path, then = ProjectRegistry().path, time.time() - 60
        os.utime(path, (then, then))

    def take_parses(self) -> int:
        parses, self.parses = self.parses, 0
        return parses
