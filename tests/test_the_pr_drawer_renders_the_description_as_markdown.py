"""#691 — the pull-request drawer renders the description as Markdown, safely.

The panel's own `mdRender` runs under node here, never read as text. Every piece of text is escaped
before any markup is made, so nothing in a description becomes an element.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from tests.test_a_refusal_is_not_an_answer import _const, _function


def _render(src: str) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH")
    parts = [_const("esc"), _function("mdInline"), _function("mdRender")]
    assert all(parts), "the panel has no Markdown renderer"
    script = "\n".join(parts) + f"\nconsole.log(JSON.stringify(mdRender({json.dumps(src)})))"
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout)


AGENT = ("## Objective\nFix it.\n\n**Bold** and `code` with \\`escaped\\` and \\*\\*kept\\*\\*.\n\n"
         "```\nlet a = '<b>';\n```\n\n- one\n- two\n\n1. first\n")


def test_a_description_renders_with_headings_and_no_literal_escapes():
    html = _render(AGENT)
    assert "<h2>Objective</h2>" in html
    assert "<b>Bold</b>" in html and "<code>code</code>" in html
    assert "<pre><code>let a = &#39;&lt;b&gt;&#39;;</code></pre>" in html
    assert "<ul><li>one</li><li>two</li></ul>" in html and "<ol><li>first</li></ol>" in html
    assert "\\`" not in html and "\\*" not in html
    assert "`escaped`" in html and "**kept**" in html and "<i>" not in html


def test_html_in_a_description_is_text_and_creates_no_element():
    html = _render("<script>alert(1)</script>\n\n<img src=x onerror=alert(1)>\n\n# <b>h</b>")
    assert "<script" not in html and "<img" not in html and "<b>" not in html
    assert "&lt;script&gt;" in html and "&lt;img src=x onerror=alert(1)&gt;" in html


def test_only_http_links_are_links_and_images_stay_text():
    html = _render("[a](https://x.io/p?q=1) [b](javascript:alert(1)) [c](data:text/html,x) "
                   "![pic](https://x.io/i.png)")
    assert '<a href="https://x.io/p?q=1" target="_blank" rel="noopener noreferrer">a</a>' in html
    assert "[b](javascript:alert(1))" in html and "[c](data:text/html,x)" in html
    assert "![pic](https://x.io/i.png)" in html
    assert html.count("<a ") == 1 and "<img" not in html


def test_the_drawer_renders_the_description_through_the_renderer():
    drawer = _function("paintPR")
    assert re.search(r"mdRender\(\s*p\.body", drawer)
    assert "esc(p.body" not in drawer



# ── the account as the platform writes it (the review of #817) ──────────────────────────────────

def _account(text: str) -> str:
    """A description's agent account, written by the platform's own producer (`machine._quoted`),
    not by hand: `> ` rows, `>` for an empty one, every `$` as GitHub's `&#8203;\\$`."""
    from beeverforge.orchestrator.machine import _quoted

    return "## What the agent says it did\n" + "\n".join(_quoted(text)) + "\n"


def test_the_agents_account_renders_as_a_quote_with_its_breaks_and_list():
    html = _render(_account("Fixed the parser.\n\nRoot cause: the `x` row.\n- one\n- two"))

    assert "<blockquote>" in html and "</blockquote>" in html, html
    quote = html[html.index("<blockquote>"):html.index("</blockquote>")]
    assert "&gt;" not in quote, quote
    assert "<p>Fixed the parser.</p>" in quote and "<ul><li>one</li><li>two</li></ul>" in quote


def test_a_dollar_in_the_agents_account_reads_as_a_dollar():
    html = _render(_account("It costs $5 a month."))

    assert "costs $5" in html and "8203" not in html, html
