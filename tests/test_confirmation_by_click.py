# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef

ADMIN, OUTSIDER = "U1", "U9"


KEY = "C0PROD"


def _project():
    return Project(name="books", repo_path="/t", language="pt-BR",
                   tracker=ProviderRef(kind="github", repo="a/b"),
                   forge=ProviderRef(kind="github", repo="a/b"),
                   product=ProductConfig(docs_repo="a/docs", channel_id=KEY,
                                         admins=[ADMIN], agent_name="Nina"))
