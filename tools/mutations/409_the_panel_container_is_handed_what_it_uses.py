"""#409: the compose stack hands the container that serves the panel the two credentials it uses.

Run:  .venv/bin/python tools/mutate.py \\
          tools/mutations/409_the_panel_container_is_handed_what_it_uses.py

The claims:

  1. the panel's process has the credentials it uses (rows 1-5). Rows 1-3 are what the issue
     proposed, one credential at a time: a blank in `core`'s `environment:`, which wins over the
     file. Row 4 is the same loss by the other door, the file itself. Row 5 shows only without
     `--env-file`: `${NAME:-}` is empty then, and an empty value in `environment:` still wins;
  2. no other credential arrives unseen (rows 6-9): forwarded by `core`, offered by the example
     file, commented there, or brought by a second file. Two of them have a name no rule about
     names would take for a credential's.
"""

TEST = "tests/test_the_panel_container_is_handed_what_it_uses.py"

COMPOSE = "docker-compose.yml"
EXAMPLE = ".env.compose.example"

#: The last line of the comment above `core`'s `env_file:`, and the file it reads.
_LISTED = "    # credential that reaches this container: a new one fails there until it is written down.\n"
_FILE = _LISTED + "    env_file:\n      - path: .env.compose\n        required: false\n"

#: A line `core`'s `environment:` has and no other service's does.
_ROLE = "      BEEVERFORGE_ROLE: panel\n"

MUTATIONS = [
    ("the GitHub App key is blanked for the panel", COMPOSE, _ROLE,
     _ROLE + '      BEEVERFORGE_GH_APP_KEY_CONTENT: ""\n'),
    ("the model credential is blanked for the panel", COMPOSE, _ROLE,
     _ROLE + '      CLAUDE_CODE_OAUTH_TOKEN: ""\n'),
    ("the API key is blanked for the panel", COMPOSE, _ROLE,
     _ROLE + '      ANTHROPIC_API_KEY: ""\n'),
    ("the panel's container reads no file", COMPOSE, _FILE, _LISTED),
    ("the key is forwarded by name, which is empty without --env-file", COMPOSE, _ROLE,
     _ROLE + "      BEEVERFORGE_GH_APP_KEY_CONTENT: ${BEEVERFORGE_GH_APP_KEY_CONTENT:-}\n"),
    ("another credential is forwarded to the panel", COMPOSE, _ROLE,
     _ROLE + "      ACME_LOGIN: ${ACME_LOGIN:-}\n"),
    ("the example file offers another credential", EXAMPLE, "\nANTHROPIC_API_KEY=\n",
     "\nANTHROPIC_API_KEY=\nOPENAI_API_KEY=\n"),
    ("the example file offers one in a comment", EXAMPLE, "\nANTHROPIC_API_KEY=\n",
     "\nANTHROPIC_API_KEY=\n# ACME_LOGIN=\n"),
    ("the panel's container reads a second file", COMPOSE, _FILE,
     _FILE + "      - path: .env.more\n        required: false\n"),
]
