"""#691: the pull-request drawer renders the description as Markdown, and renders it safely.

Each row breaks one check of the renderer or of the drawer's use of it; each reads `N failed`.
"""

TEST = "tests/test_the_pr_drawer_renders_the_description_as_markdown.py"
PANEL = "beeverforge/api/panel.html"

MUTATIONS = [
    ("the drawer shows the description as escaped raw text again", PANEL,
     '(mdRender(p.body||"") || "<i>nothing written</i>")',
     '(esc(p.body||"") || "<i>nothing written</i>")'),

    ("a heading is no longer a heading element", PANEL,
     "out.push(`<h${head[1].length}>`", "out.push(`<p${head[1].length}>`"),

    ("a backslash escape stays as a literal backslash", PANEL,
     "if(lit) return keep(lit);", "if(lit) return keep(m);"),

    ("the text is not escaped before it is rendered", PANEL,
     'let t=esc(String(raw).replace(/\\u0000/g,""));', 'let t=String(raw).replace(/\\u0000/g,"");'),

    ("a fenced block's content is no longer escaped", PANEL,
     'out.push("<pre><code>"+esc(body.join("\\n"))+"</code></pre>");',
     'out.push("<pre><code>"+body.join("\\n")+"</code></pre>");'),

    ("a link is made for any target, javascript: included", PANEL,
     "|\\[([^\\]\\n]+)\\]\\((https?:\\/\\/[^\\s)]+)\\)/g",
     "|\\[([^\\]\\n]+)\\]\\(([^\\s)]+)\\)/g"),

    ("an image's Markdown is rendered as a link instead of kept as text", PANEL,
     "if(img) return keep(img);", 'if(img) return keep("<img src=x>");'),
]
