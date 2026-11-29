"""#57: an installation from published images is never told to run `up -d --build`.

One row per new check: each puts `--build` back as the only remedy, or drops the checkout's
half, on one surface (panel banner, panel prompts note, floor cause, doctor, box status). Each
reads `N failed`.
"""

TEST = "tests/test_an_installation_is_never_told_to_build.py"
PANEL = "beeverforge/api/panel.html"
LADDER = "beeverforge/floor/ladder.py"
CLI = "beeverforge/cli.py"
BOX = "beeverforge/box_prove.py"

MUTATIONS = [
    ("the panel's split banner tells everybody to rebuild", PANEL,
     "Replace ALL of them, with no service name after it. An installation from published images: `\n"
     "    +`<code>docker compose --env-file .env.compose pull</code>, then `\n"
     "    +`<code>docker compose --env-file .env.compose up -d</code>. A checkout, to rebuild from its own `\n"
     "    +`source: <code>docker compose --env-file .env.compose up -d --build</code>. Then reload.`;",
     "Rebuild ALL of them — <code>docker compose --env-file .env.compose up -d --build</code>, with `\n"
     "    +`no service name after it — then reload.`;"),
    ("the panel's split banner stops telling a checkout how to rebuild", PANEL,
     "A checkout, to rebuild from its own `\n"
     "    +`source: <code>docker compose --env-file .env.compose up -d --build</code>. Then reload.`;",
     "Then reload.`;"),
    ("the panel's prompts note tells everybody to rebuild", PANEL,
     "          the image is replaced: an installation from published images runs\n"
     "          <code>docker compose --env-file .env.compose pull</code>, then\n"
     "          <code>docker compose --env-file .env.compose up -d</code> (a release carries the new\n"
     "          prompts); a checkout rebuilds from its own source with\n",
     "          "),
    ("the panel's prompts note stops telling a checkout how to rebuild", PANEL,
     "(a release carries the new\n          prompts); a checkout rebuilds from its own source with\n"
     "          <code>docker compose --env-file .env.compose up -d --build</code>.</dd>",
     "(a release carries the new\n          prompts).</dd>"),
    ("the floor's builds-disagree command is the build", LADDER,
     "cmd=\"docker compose --env-file .env.compose pull && \"\n"
     "                             \"docker compose --env-file .env.compose up -d\",",
     "cmd=\"docker compose --env-file .env.compose up -d --build\","),
    ("the floor's builds-disagree cause stops naming the checkout's rebuild", LADDER,
     "detail=\"from a checkout, rebuild from its own source instead: \"\n"
     "                                \"docker compose --env-file .env.compose up -d --build\"))",
     "))"),
    ("doctor's two lines tell a person to rebuild only", CLI,
     "    \"for an installation from published images, `docker compose --env-file .env.compose pull` \"\n"
     "    \"then `docker compose --env-file .env.compose up -d`; for a checkout, to rebuild from its own \"\n"
     "    \"source, `docker compose --env-file .env.compose up -d --build`\")",
     "    \"`docker compose --env-file .env.compose up -d --build`\")"),
    ("doctor's two lines stop telling a checkout how to rebuild", CLI,
     "then `docker compose --env-file .env.compose up -d`; for a checkout, to rebuild from its own \"\n"
     "    \"source, `docker compose --env-file .env.compose up -d --build`\")",
     "then `docker compose --env-file .env.compose up -d`\")"),
    ("box status tells everybody to rebuild the box image", BOX,
     "\"proof — to get one, an installation from published images pulls a \"\n"
     "                           \"newer box image (`docker compose --env-file .env.compose pull`, then \"\n"
     "                           \"`up -d`) and a checkout rebuilds it from its own source \"\n"
     "                           \"(`docker compose --env-file .env.compose up -d --build`)\")",
     "\"proof — rebuild the box image to get one (`up -d --build`)\")"),
    ("box status stops telling a checkout how to rebuild", BOX,
     "`up -d`) and a checkout rebuilds it from its own source \"\n"
     "                           \"(`docker compose --env-file .env.compose up -d --build`)\")",
     "`up -d`)\")"),
]
