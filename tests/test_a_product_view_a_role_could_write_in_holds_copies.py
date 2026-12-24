"""A harness that only its instructions keep from writing reads COPIES of the sources: what it
writes in place in its view does not reach the checkout the next turn's view is made from (#168)."""

from __future__ import annotations

import pytest

from beeverforge.product.config import ProductLink
from beeverforge.product.loader import ProductContext
from beeverforge.product.module import ProductModule
from beeverforge.product.workspace import release_turn_view
from tests import index_bed as bed


@pytest.mark.parametrize("harness, kept", [("kimi", "billing = 1\n"),
                                           ("claude_code", "written by the role\n")])
def test_a_write_in_a_view_stays_in_the_view(tmp_path, monkeypatch, harness, kept):
    monkeypatch.setenv("BEEVERFORGE_HARNESS_PRODUCT", harness)
    monkeypatch.delenv("BEEVERFORGE_HARNESS_TECHLEAD", raising=False)
    root = bed.context(tmp_path)
    checkout = tmp_path / "checkouts" / "billing"
    checkout.mkdir(parents=True)
    (checkout / "code.py").write_text("billing = 1\n")
    module = ProductModule(bed.project(tmp_path), context=ProductContext(
        link=ProductLink(active=True, docs_repo="tidewater/context", kind="ok"),
        docs_path=str(root), requirements_dir="requirements"))

    view = module._own_view(str(tmp_path / "tidewater-turns"), docs=root, sources={"billing": checkout})
    try:
        with open(f"{view}/src/billing/code.py", "w") as written:   # in place, as a root worker may
            written.write("written by the role\n")
        assert (checkout / "code.py").read_text() == kept
    finally:
        release_turn_view(view)
