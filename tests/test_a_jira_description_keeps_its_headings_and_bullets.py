# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

#: KAN-4's `description`, RECORDED FROM A LIVE CALL on 2026-10-19:
#: `GET /rest/api/3/issue/KAN-4?fields=description` on a Jira Cloud site, the issue written by a
#: person in the Jira Cloud browser editor, team-managed project KAN. Redacted: every `localId`
#: (on nearly every node) is removed; the document carried no account id, no other id and no site
#: URL. No key and no text here is invented. What it shows that the schema alone does not: the
#: editor stores an EMPTY paragraph between blocks, the `bold` of a heading is a separate `text`
#: node, a nested list sits inside the `listItem` after its paragraph, and a table's first row is
#: `tableHeader` cells.
KAN_4_DESCRIPTION = {"type": "doc", "version": 1, "content": [
    {"type": "heading", "attrs": {"level": 2}, "content": [
        {"type": "text", "text": "Acceptance "},
        {"type": "text", "text": "criteria", "marks": [{"type": "strong"}]}]},
    {"type": "bulletList", "content": [
        {"type": "listItem", "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "the card 4 is created"}]}]},
        {"type": "listItem", "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "test"}]},
            {"type": "bulletList", "content": [
                {"type": "listItem", "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": "sub list"}]}]}]}]}]},
    {"type": "paragraph"},
    {"type": "orderedList", "attrs": {"order": 1}, "content": [
        {"type": "listItem", "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "test 1"}]}]},
        {"type": "listItem", "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "test 2"}]}]},
        {"type": "listItem", "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "test 3"}]}]}]},
    {"type": "paragraph"},
    {"type": "paragraph", "content": [{"type": "text", "text": (
        "Test paragraph → The reviewer ran the interrupted-add test file on git 2.34.1, 2.43.0, "
        "2.47.3 (the worker image's git) and 2.55.0 (CI's), and it passed on all four. The 746 "
        "mutation checks caught all 29 on both 2.43.0 and 2.55.0.")}]},
    {"type": "paragraph"},
    {"type": "table", "attrs": {"isNumberColumnEnabled": False, "layout": "align-start"},
     "content": [
        {"type": "tableRow", "content": [
            {"type": "tableHeader", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "col1", "marks": [{"type": "strong"}]}]}]},
            {"type": "tableHeader", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "col2", "marks": [{"type": "strong"}]}]}]},
            {"type": "tableHeader", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "col3", "marks": [{"type": "strong"}]}]}]}]},
        {"type": "tableRow", "content": [
            {"type": "tableCell", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "aaa"}]}]},
            {"type": "tableCell", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "bbb"}]}]},
            {"type": "tableCell", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "ccc"}]}]}]},
        {"type": "tableRow", "content": [
            {"type": "tableCell", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "aaa"}]}]},
            {"type": "tableCell", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "bbb"}]}]},
            {"type": "tableCell", "content": [{"type": "paragraph", "content": [
                {"type": "text", "text": "ccc"}]}]}]}]},
    {"type": "paragraph"},
    {"type": "paragraph", "content": [
        {"type": "text", "text": "Line with hard break"},
        {"type": "hardBreak"},
        {"type": "text", "text": "after hard break"}]},
]}


def _doc(*blocks: dict) -> dict:
    return {"type": "doc", "version": 1, "content": list(blocks)}


def _t(text: str, *marks: str) -> dict:
    node: dict = {"type": "text", "text": text}
    if marks:
        node["marks"] = [{"type": m} for m in marks]
    return node


def _p(*inline: dict | str) -> dict:
    return {"type": "paragraph",
            "content": [_t(i) if isinstance(i, str) else i for i in inline]}


def _h(level: int | None, *inline: dict | str) -> dict:
    node = _p(*inline) | {"type": "heading"}
    if level is not None:
        node["attrs"] = {"level": level}
    return node


def _li(*blocks: dict | str) -> dict:
    return {"type": "listItem", "content": [_p(b) if isinstance(b, str) else b for b in blocks]}


def _ul(*items: dict | str) -> dict:
    return {"type": "bulletList", "content": [_li(i) if isinstance(i, str) else i for i in items]}


def _ol(*items: dict | str) -> dict:
    return _ul(*items) | {"type": "orderedList", "attrs": {"order": 1}}
