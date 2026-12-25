"""Onboarding merges the installation's repositories into the ones a product declares, and reads
`books-lib` and `acme/books-lib` as the one repository they are (#1613)."""

from __future__ import annotations

import pytest
import yaml

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import onboard


def _planned(tmp_path, declared, wanted):
    (tmp_path / ".beeverforge").mkdir()
    if declared is not None:
        (tmp_path / ".beeverforge" / "product.yaml").write_text(yaml.safe_dump(
            {"product": "acme", "sources": declared, "requirements_dir": "requirements"}))
    project = Project(name="acme", repo_path=str(tmp_path),
                      forge=ProviderRef(kind="github", repo="acme/own", options={}),
                      product=ProductConfig(docs_repo="acme/context"))
    plan = onboard.plan(project, tmp_path, sources=wanted)
    assert not plan.refusal
    return yaml.safe_load(plan.product_yaml)["sources"], plan.already_correct


@pytest.mark.parametrize("declared, wanted", [
    (["books-lib"], ["acme/books-lib"]),
    (["acme/books-lib"], ["books-lib"]),
    (["Acme/Books-Lib"], ["acme/books-lib"]),
    (["https://dev.azure.com/acme/shop/_git/books-lib"], ["books-lib"]),
    (["acme/books-lib", "other/books-lib"], ["books-lib"]),
])
def test_a_repository_declared_in_another_spelling_keeps_the_line_the_product_wrote(
        tmp_path, declared, wanted):
    assert _planned(tmp_path, declared, wanted) == (declared, True)


@pytest.mark.parametrize("declared, wanted, sources", [
    (["books-lib"], ["acme/books-api"], ["acme/books-api", "books-lib"]),
    (["one-org/x"], ["another-org/x"], ["another-org/x", "one-org/x"]),
    # a bare line two coordinates match names neither for certain: neither is left out
    (["x"], ["another-org/x", "one-org/x"], ["another-org/x", "one-org/x", "x"]),
    (["one-org/x", "x"], ["another-org/x"], ["another-org/x", "one-org/x", "x"]),
])
def test_a_repository_the_product_does_not_declare_is_added(tmp_path, declared, wanted, sources):
    assert _planned(tmp_path, declared, wanted) == (sources, False)


def test_of_two_spellings_nobody_declared_the_whole_coordinate_is_written(tmp_path):
    assert _planned(tmp_path, None, ["books-lib", "acme/books-lib"])[0] == ["acme/books-lib"]
