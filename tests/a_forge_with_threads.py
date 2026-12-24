"""A forge in memory that keeps review threads, held to the same contract as the GitHub adapter by
`tests/test_a_review_thread_is_answered_through_the_forge.py` (#1272).

`GitHubThreads` is the other half of that contract: a `GitHubForge` whose `gh` answers the GraphQL
calls it makes from the same `Thread`s, in the shape GitHub's published schema gives them.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field

from beeverforge.adapters.forge.base import CommentsNotListed, ReviewComment, ThreadActFailed
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.contracts import platform_mark

PR = "https://github.com/acme/shop/pull/7"
#: Who the platform's credential is, on either forge.
ME = "beeverforge"


def is_a_bot(who: str) -> bool:
    return who.endswith("[bot]")


@dataclass
class Thread:
    """One review thread: who wrote what on it, oldest first, and whether it is resolved."""

    id: str
    comments: list[tuple[str, str]] = field(default_factory=list)
    resolved: bool = False
    path: str = "app/cart.py"
    line: int = 12
    pr: str = PR


class ForgeWithThreads:
    """The fake. `broken` holds what fails until it is emptied: "list", "reply", "resolve"."""

    display_name = "the fake forge"

    def __init__(self, *threads: Thread) -> None:
        self.threads = {t.id: t for t in threads}
        self.broken: set[str] = set()

    def review_comments(self, *, pr: str) -> list[ReviewComment]:
        if "list" in self.broken:
            raise CommentsNotListed("the forge is down")
        return [ReviewComment(author=who, body=body, path=t.path, line=t.line, thread=t.id,
                              bot=is_a_bot(who))
                for t in self.threads.values() if t.pr == pr and not t.resolved
                for who, body in t.comments if who != ME]

    def _one(self, act: str, pr: str, thread: str) -> Thread:
        if act in self.broken:
            raise ThreadActFailed("the forge is down")
        found = self.threads.get(thread)
        if found is None or found.pr != pr:
            raise ThreadActFailed(f"it is not a review thread of {pr}")
        return found

    def reply_to_thread(self, *, pr: str, thread: str, body: str) -> bool:
        if not body.strip():
            raise ThreadActFailed("an empty reply was asked for")
        found = self._one("reply", pr, thread)
        if (ME, body.strip()) not in found.comments:
            found.comments.append((ME, body.strip()))
        return True

    def resolve_thread(self, *, pr: str, thread: str) -> bool:
        self._one("resolve", pr, thread).resolved = True
        return True


class GitHubThreads(GitHubForge):
    """The real adapter over a `gh` that answers from `threads`."""

    def __init__(self, *threads: Thread) -> None:
        super().__init__("acme/shop", token="t")
        self.threads = {t.id: t for t in threads}
        self.broken: set[str] = set()

    def _gh(self, args, timeout=120, *, stdin=None):
        sent = dict(a.split("=", 1) for flag, a in zip(args, args[1:], strict=False)
                    if flag in ("-f", "-F"))
        query, found = sent["query"], self.threads.get(sent.get("thread", ""))
        act = ("list" if "reviewThreads" in query else "reply" if "addPullRequestReviewThreadReply" in query else
               "resolve" if "resolveReviewThread" in query else "")
        if act in self.broken:
            return subprocess.CompletedProcess(["gh", *args], 1, "", "HTTP 403: the forge is down")
        if act == "list":
            data = {"repository": {"pullRequest": {"reviews": {"nodes": []}, "reviewThreads": {
                "nodes": [{"id": t.id, "isResolved": t.resolved, "path": t.path, "line": t.line,
                           **self._as_github_says(t, t.comments[:50])}
                          for t in self.threads.values()
                          if t.pr == PR]}}}}
        elif act == "reply":
            # signed, and kept as the page shows it: the mark is a comment in markdown (#1471)
            assert platform_mark.carries(sent["body"])
            found.comments.append((ME, platform_mark.unsigned(sent["body"])))
            data = {"addPullRequestReviewThreadReply": {"comment": {"id": "C1"}}}
        elif act == "resolve":
            found.resolved = True
            data = {"resolveReviewThread": {"thread": {"isResolved": True}}}
        else:
            data = {"node": None if found is None else
                    self._as_github_says(found, found.comments[-100:])}
        return subprocess.CompletedProcess(["gh", *args], 0, json.dumps({"data": data}), "")

    @staticmethod
    def _as_github_says(t: Thread, page: list[tuple[str, str]]) -> dict:
        owner, name, _, number = t.pr.split("github.com/", 1)[1].split("/")
        return {"isResolved": t.resolved,
                "pullRequest": {"number": int(number),
                                "repository": {"nameWithOwner": f"{owner}/{name}"}},
                "comments": {"totalCount": len(t.comments), "nodes": [
                    {"body": body, "viewerDidAuthor": who == ME, "url": "",
                     "author": {"__typename": "Bot" if is_a_bot(who) else "User", "login": who}}
                    for who, body in page]}}


#: Every forge the contract is held on.
FORGES = (ForgeWithThreads, GitHubThreads)
