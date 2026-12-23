# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from test_product_module import ADMIN

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project

REQUESTER = "U0PO"


DOCS = "acmecorp/acme-books-documentation"


def _project(**cfg) -> Project:
    product = {"docs_repo": DOCS, "slack_admins": [ADMIN, REQUESTER], **cfg}
    return Project(name="books", language="pt-BR", repo_path="/work/books",
                   product=ProductConfig(**product))
