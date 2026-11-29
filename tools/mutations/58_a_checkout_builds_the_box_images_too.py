"""#58: every command that tells a checkout to build its own images carries `--profile build`.

One row per new check: each drops the profile from the checkout's build command on one surface
(init's closing line, doctor, the floor, the panel's banner and prompts note, the two guides).
Each reads `N failed`.
"""

TEST = "tests/test_a_checkout_builds_the_box_images_too.py"
PANEL = "beeverforge/api/panel.html"
LADDER = "beeverforge/floor/ladder.py"
CLI = "beeverforge/cli.py"
ONBOARDING = "docs/ONBOARDING.md"
OPERATIONS = "docs/operations.md"

_P = "docker compose --env-file .env.compose"

MUTATIONS = [
    ("init's closing line for a checkout drops the profile", CLI,
     '    profile = " --profile build" if build else ""',
     '    profile = ""'),
    ("doctor tells a checkout to build without the profile", CLI,
     "source, `docker compose --env-file .env.compose --profile build up -d --build`\")",
     "source, `docker compose --env-file .env.compose up -d --build`\")"),
    ("the floor tells a checkout to build without the profile", LADDER,
     '"docker compose --env-file .env.compose "\n'
     '                                "--profile build up -d --build"))',
     '"docker compose --env-file .env.compose "\n'
     '                                "up -d --build"))'),
    ("the panel's split banner tells a checkout to build without the profile", PANEL,
     "source: <code>docker compose --env-file .env.compose --profile build up -d --build</code>. Then",
     "source: <code>docker compose --env-file .env.compose up -d --build</code>. Then"),
    ("the panel's prompts note tells a checkout to build without the profile", PANEL,
     "<code>docker compose --env-file .env.compose --profile build up -d --build</code>.</dd>",
     "<code>docker compose --env-file .env.compose up -d --build</code>.</dd>"),
    ("ONBOARDING's update line builds without the profile", ONBOARDING,
     "> git pull && " + _P + " --profile build up -d --build",
     "> git pull && " + _P + " up -d --build"),
    ("operations builds without the profile", OPERATIONS,
     "The compose stack runs the durable engine, its database, the worker and the panel, each in its\n"
     "own container:\n\n```bash\n" + _P + " --profile build up -d --build",
     "The compose stack runs the durable engine, its database, the worker and the panel, each in its\n"
     "own container:\n\n```bash\n" + _P + " up -d --build"),
]
