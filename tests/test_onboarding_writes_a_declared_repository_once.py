"""Onboarding a product that already declares a repository writes no second line for it (#1613)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import onboard

DOCS = "acme/books-context"


def _onboarded(tmp_path: Path, declared: list[str], wanted: list[str]) -> list[str]:
    docs = tmp_path / "context"
    (docs / ".beeverforge").mkdir(parents=True)
    (docs / ".beeverforge" / "product.yaml").write_text(yaml.safe_dump(
        {"product": "books", "sources": declared, "requirements_dir": "requirements"}))
    project = Project(name="books", repo_path=str(tmp_path / "own"),
                      forge=ProviderRef(kind="github", repo="acme/books", options={}),
                      product=ProductConfig(docs_repo=DOCS))
    planned = onboard.plan(project, docs, sources=wanted)

    assert not planned.refusal, planned.refusal
    return yaml.safe_load(planned.product_yaml)["sources"]


@pytest.mark.parametrize("declared, wanted", [
    ("books-lib", "acme/books-lib"),
    ("acme/books-lib", "books-lib"),
    ("acme/books-lib", "ACME/Books-Lib"),
], ids=["a-name-then-its-coordinate", "a-coordinate-then-its-name", "another-case"])
def test_a_repository_already_declared_keeps_the_line_the_product_wrote(tmp_path, declared,
                                                                        wanted):
    assert _onboarded(tmp_path, [declared], [wanted]) == [declared]


def test_a_repository_not_declared_is_added(tmp_path):
    assert _onboarded(tmp_path, ["books-lib"], ["acme/books-lib", "acme/books-api"]) == [
        "acme/books-api", "books-lib"]


def test_two_coordinates_that_differ_stay_two(tmp_path):
    assert _onboarded(tmp_path, ["one-org/x"], ["another-org/x"]) == ["another-org/x", "one-org/x"]


def test_a_product_that_declares_it_already_is_already_correct(tmp_path):
    docs = tmp_path / "context"
    (docs / ".beeverforge").mkdir(parents=True)
    (docs / ".beeverforge" / "product.yaml").write_text(yaml.safe_dump(
        {"product": "books", "sources": ["books-lib"], "requirements_dir": "requirements"}))
    project = Project(name="books", repo_path=str(tmp_path / "own"),
                      forge=ProviderRef(kind="github", repo="acme/books", options={}),
                      product=ProductConfig(docs_repo=DOCS))

    assert onboard.plan(project, docs, sources=["acme/books-lib"]).already_correct
