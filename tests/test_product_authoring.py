# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

DOCS = "AcmeCorp/acme-books-documentation"


class _Forge:
    """A `ForgeAdapter` stand-in for EVERY call this module makes over the DOCUMENTATION repo.

    ONE FAKE NOW, WHERE THERE WERE TWO (#95). The reads — which `req/*` branches exist, and whether
    this one was ever proposed — went through the port already; opening the pull request, merging it
    and reading its state back were a `gh` subprocess, because `open_pr`/`merge_pr`/`pr_status` were
    bound to the adapter's OWN repository and the documentation is a different one. All three take a
    repository now, so the whole ceremony is one interface and this fake can hold the pull request's
    STATE instead of pattern-matching argv.

    `None` is a first-class answer on both reads — "I could not read", as distinct from `[]`/`""`,
    "I read and there is nothing" — and the writer refuses on it rather than minting a number or
    opening a second pull request for work already proposed.
    """

    def __init__(self, branches=(), *, proposed=None, branches_unreadable=False,
                 prs_unreadable=False, opens=True, merges=True, deletes=True):
        self.branches = list(branches)
        self.proposed = dict(proposed or {})
        self.branches_unreadable = branches_unreadable
        self.prs_unreadable = prs_unreadable
        #: `False` = the forge REFUSES to open one, the way `gh pr create` failing does
        self.opens = opens
        #: `False` = the merge is accepted and never lands — a protected branch, or an auto-merge
        #: armed and never fired. The insidious shape: no error, and nothing in the base.
        self.merges = merges
        self.deletes = deletes
        self.asked: list[tuple[str, str]] = []
        self.acted: list[tuple[str, str, str]] = []
        self.bodies: list[str] = []
        self.state: dict[str, str] = {}
        self._next = 1

    def list_branches(self, repo: str = "", *, prefix: str = ""):
        self.asked.append(("list_branches", repo))
        if self.branches_unreadable:
            return None
        return [b for b in self.branches if b.startswith(prefix)]

    def pr_for_head(self, head: str, *, repo: str = ""):
        self.asked.append(("pr_for_head", repo))
        if self.prs_unreadable:
            return None
        return self.proposed.get(head, "")

    def open_pr(self, *, head: str, base: str, title: str, body: str, repo: str = ""):
        self.acted.append(("open_pr", repo, head))
        self.bodies.append(body)
        if not self.opens:
            raise RuntimeError("the forge refused to open a pull request")
        url = f"https://forge/{repo}/pull/{self._next}"
        self._next += 1
        self.proposed[head] = url
        self.state[url] = "open"
        self.branches.append(head)
        return url

    def pr_status(self, *, pr: str, repo: str = ""):
        self.acted.append(("pr_status", repo, pr))
        return self.state.get(pr, "open")

    def merge_pr(self, *, pr: str, repo: str = ""):
        self.acted.append(("merge_pr", repo, pr))
        if self.merges:
            self.state[pr] = "merged"

    def delete_branch(self, name: str, *, repo: str = ""):
        self.acted.append(("delete_branch", repo, name))
        if not self.deletes:
            return False
        self.branches = [b for b in self.branches if b != name]
        return True

    def did(self, what: str) -> list[tuple[str, str, str]]:
        return [row for row in self.acted if row[0] == what]
