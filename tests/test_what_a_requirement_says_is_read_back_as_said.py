"""A requirement's section is read back as it was said, whatever its lines open with (#241)."""

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.product.authoring import render_requirement
from beeverforge.product.corpus import parse_requirement
from beeverforge.product.role import RequirementDraft
from beeverforge.product.template import RequirementTemplate, TemplateSection

TEMPLATE = RequirementTemplate(sections=[TemplateSection(name="Notes")])


def _read(draft: RequirementDraft):
    text = render_requirement(draft, number=1, template=TEMPLATE)
    one, _findings = parse_requirement(Path("0001-x.md"), text, TEMPLATE)
    return one


@pytest.mark.parametrize("said", [
    "# a heading", "##", "  ## indented", "text\n## Decisions taken during execution\nmore",
    "```\n## setup\n```", r"\# typed with a backslash", r"\\## typed with two", "C# and #12",
    "  \\#\nnext",
])
def test_a_section_is_read_back_as_it_was_said(said):
    one = _read(RequirementDraft(title="T", why="w", must_be_true=["m"], sections={"Notes": said}))
    assert one.sections["Notes"] == said.strip()
