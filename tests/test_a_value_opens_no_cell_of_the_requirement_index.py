"""A `|` or a line break in a title, an affected path or a listed field opens no cell and no row
of the role's index of the requirements (#240)."""

from __future__ import annotations

import re

from beeverforge.product.corpus import Corpus, Requirement
from beeverforge.product.role import requirement_index
from beeverforge.product.template import RequirementTemplate, TemplateField


def test_a_pipe_or_a_line_break_in_a_cell_opens_no_cell_and_no_row():
    template = RequirementTemplate(fields=[TemplateField(name="Owner", listed=True)])
    one = Requirement(number=1, slug="x", path="0001-x.md", title="a | b\nc", affects=["x|y"],
                      fields={"Owner": "p|q " * 200}, status="proposed")
    head, _rule, *rows = requirement_index(
        Corpus(requirements=[one], template=template)).splitlines()
    cells = [len(re.split(r"(?<!\\)\|", line)) for line in (head, *rows)]
    assert cells == [cells[0]] * 2 and len(rows[0]) < 600
