# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, urlsplit

from tests.test_a_jira_key_is_a_card_ref import _Answer

KEY = "DAR"


BACKLOG, QUEUE, DOING, DONE = "Backlog", "TO-DO", "Em andamento", "Concluído"


TO_BACKLOG, TO_QUEUE, TO_DOING = "21", "11", "31"


class _Site:
    """A Jira site whose cards wait in `Backlog`, each offered the move into the queue — unless its
    workflow is one that does not offer it (`refuses`).

    AND RANKED AS A JIRA SITE RANKS (#512): one order over the whole project, which a status change
    does not touch, written only through the Agile API's rank endpoint — and a search reads a
    status's cards in it (`ORDER BY Rank`). The cards start ranked in the order they are named."""

    def __init__(self, *cards: str) -> None:
        self.status = dict.fromkeys(cards, BACKLOG)
        self.rank = list(cards)
        self.refuses: set[str] = set()

    def urlopen(self, req, timeout=0):  # noqa: ARG002 — urllib's own signature
        method = req.get_method()
        if "/rest/agile/1.0/" in req.full_url:
            return self._ranked(method, req.full_url.split("/rest/agile/1.0/", 1)[1],
                                json.loads(req.data))
        path = req.full_url.split("/rest/api/3/", 1)[1]
        # THE CARD'S DOOR READS THE BOARD, THEN EACH CARD, BEFORE IT QUEUES ONE (ADR-0055, #414)
        if method == "GET" and path.startswith("search/jql?"):
            jql = parse_qs(urlsplit(path).query)["jql"][0]
            status = re.search(r'status = "([^"]+)"', jql)
            return _Answer({"isLast": True, "issues": [
                {"key": card, "fields": {"status": {"name": self.status[card]}}}
                for card in self.rank
                if status is None or self.status[card] == status.group(1)]})
        read = re.fullmatch(rf"issue/({KEY}-\d+)", path)
        if read and method == "GET":
            return _Answer({"key": read.group(1), "fields": {
                "summary": "Exportar CSV", "description": None, "reporter": None,
                "status": {"name": self.status[read.group(1)], "statusCategory": {"key": "new"}}}})
        moved = re.fullmatch(rf"issue/({KEY}-\d+)/transitions", path)
        names = {TO_BACKLOG: BACKLOG, TO_QUEUE: QUEUE, TO_DOING: DOING}
        if moved and method == "GET":
            card = moved.group(1)
            return _Answer({"transitions": [
                {"id": tid, "name": f"Mover para {to}", "to": {"name": to}}
                for tid, to in names.items() if to != self.status[card]
                and (to != QUEUE or card not in self.refuses)]})
        if moved and method == "POST":
            self.status[moved.group(1)] = names[json.loads(req.data)["transition"]["id"]]
            return _Answer(None)
        raise AssertionError(f"the adapter called {method} {path}, a route this site never had")

    def _ranked(self, method: str, path: str, payload: dict):
        """`PUT /rest/agile/1.0/issue/rank` — the card put right after, or right before, its
        neighbour in the project's one order."""
        assert (method, path) == ("PUT", "issue/rank"), f"{method} {path} on the agile API"
        (card,) = payload["issues"]
        self.rank.remove(card)
        if "rankAfterIssue" in payload:
            self.rank.insert(self.rank.index(payload["rankAfterIssue"]) + 1, card)
        else:
            self.rank.insert(self.rank.index(payload["rankBeforeIssue"]), card)
        return _Answer(None)


def _memory(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))


def _pen(project, tmp_path, *, tracker=None, board=None):
    """The product role's real pen over `project`, holding the row's tracker and board."""
    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext
    from beeverforge.product.module import ProductModule
    from tests.test_card_maintenance import COMMIT, REQUIREMENTS_DIR, _corpus, _Harness

    ctx = ProductContext(link=ProductLink(active=True, docs_repo="acme/acme-docs", kind="ok",
                                          reason="fine"),
                         corpus=_corpus(), docs_path=str(tmp_path), docs_commit=COMMIT,
                         requirements_dir=REQUIREMENTS_DIR)
    return ProductModule(project, context=ctx, agent=_Harness("{}"), tracker=tracker,
                         board=board)
