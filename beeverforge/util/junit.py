"""A JUnit report, read as the results of its tests — the one format every test runner can leave.

THE REPORT IS SOMEBODY ELSE'S FILE. One that declares a document type or an entity is refused
before it is parsed (no runner writes one, and an entity is how a small file becomes a large one),
and one that is not well formed is refused too: a caller says it could not read it, never that it
held no tests."""

from __future__ import annotations

import re
from xml.etree import ElementTree

_DECLARES = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)", re.IGNORECASE)


class NotAReport(ValueError):
    """The bytes could not be read as XML, or declare what no report does."""


def results(report: bytes) -> list[dict]:
    """`{"name", "result"}` for each test of a JUnit report, in the order written: `passed`,
    `failed` (a failure or an error) or `skipped`; `[]` for XML that is no such report."""
    if _DECLARES.search(report):
        raise NotAReport("the report declares a document type")
    try:
        root = ElementTree.fromstring(report)
    except ElementTree.ParseError as exc:
        raise NotAReport(str(exc)) from exc
    if root.tag.rpartition("}")[2] not in ("testsuites", "testsuite"):
        return []
    out = []
    for case in root.iter():
        if case.tag.rpartition("}")[2] != "testcase":
            continue
        inside = {child.tag.rpartition("}")[2] for child in case}
        out.append({"name": ".".join(x for x in (case.get("classname"), case.get("name")) if x),
                    "result": ("failed" if inside & {"failure", "error"} else
                               "skipped" if "skipped" in inside else "passed")})
    return out


__all__ = ["NotAReport", "results"]
