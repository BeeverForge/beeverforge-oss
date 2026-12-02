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



# ── the drawer itself, painting a description the platform wrote (the second review of #817) ────

def _a_description_the_platform_wrote() -> str:
    """`JobRunner._pr_body`'s own output, its agent account holding bold, a code span and a `$`."""
    from types import SimpleNamespace

    import test_the_pull_request_says_what_the_card_says as card_says
    import test_walking_skeleton as spine

    from beeverforge.contracts import Manifest, RunResult, ValidationResult
    from beeverforge.orchestrator.machine import JobRunner

    account = "Fixed **the parser** in `parse.py`.\n\nIt costs $5 a month.\n- one\n- two"
    result = RunResult(
        ticket_id="#9", state="validating", branch="beeverforge/9",
        validations=[ValidationResult(name="test", command="true", exit_code=0, passed=True)],
        review=card_says.REJECTED, total_cost_usd=0.05,
        agent_account=account, agent_account_chars=len(account))
    holder = SimpleNamespace(manifest=Manifest(validate={"test": "true"}), _profile=None)
    return JobRunner._pr_body(holder, spine._sizing_ticket_id("#9"), result)


def test_the_drawer_paints_a_description_the_platform_wrote_rendered():
    """The issue's acceptance, run in the panel's own drawer (`paintPR`) under node, with the body
    `_pr_body` writes: headings rendered, the agent's account a quote, no literal escapes and no
    GitHub-only guard showing. (Playwright tests belong in the new panel's repository, ADR-0059
    D6; this drives the page's own functions, as the panel's other tests do.)"""
    from tests.test_a_read_that_failed_is_not_an_empty_floor import _page

    body = _a_description_the_platform_wrote()
    html = _page(f"""
      const drawer={{innerHTML:"",classList:{{add(){{}},remove(){{}}}},setAttribute(){{}}}};
      globalThis.$=s=>s==="#boardview .drawer"?drawer:{{classList:{{add(){{}},remove(){{}}}}}};
      globalThis._bd={{data:{{pr:{{ref:"7",state:"open",diff:"",events:[],body:{json.dumps(body)}}}}}}};
      paintPR();return drawer.innerHTML""")

    assert "<h2>Objective</h2>" in html and "<h2>What the agent says it did</h2>" in html, html
    quote = html[html.index("<blockquote>"):html.index("</blockquote>")]
    # the agent's own markup stays its characters — the platform keeps it inert on purpose — and
    # reads as typed, not as backslashes
    assert "Fixed **the parser** in `parse.py`." in quote, quote
    assert "costs $5" in quote and "<ul><li>one</li><li>two</li></ul>" in quote
    assert "\\`" not in html and "\\*\\*" not in html and "8203" not in html
