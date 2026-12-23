# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations


class _Product:
    enabled = True
    slack_channel = "C1"
    agent_name = "Nina"

    def __init__(self, admins):
        self.admins = admins


class _Project:
    name = "books"
    language = "pt-BR"

    def __init__(self, admins=("UADM",)):
        self.product = _Product(list(admins))


class _Base:
    """Only what the plain-message path touches; anything else raising is the point."""

    def __init__(self):
        self.calls: list[dict] = []

    def settle_acceptance(self, text):
        return None

    def confirmed(self, text, *, proposal):
        return None

    def context(self):
        class _Ctx:
            available = True
            reason = ""

        return _Ctx()

    def close_decisions_answered(self, *, channel=""):
        pass
