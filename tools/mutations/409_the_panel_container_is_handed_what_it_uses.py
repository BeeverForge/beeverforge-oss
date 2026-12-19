"""#409: the compose stack hands the container that serves the panel the two credentials it uses.

Run:  .venv/bin/python tools/mutate.py \\
          tools/mutations/409_the_panel_container_is_handed_what_it_uses.py

The first two rows are what the issue proposed, one credential at a time: a blank in `core`'s
`environment:`, which wins over the file. The third is the same loss by the other door, the file
itself. The fourth is the one that shows only without `--env-file`: `${NAME:-}` is empty then, and
an empty value in `environment:` still wins.
"""

TEST = "tests/test_the_panel_container_is_handed_what_it_uses.py"

COMPOSE = "docker-compose.yml"

#: A line `core`'s `environment:` has and no other service's does.
_ROLE = "      BEEVERFORGE_ROLE: panel\n"

MUTATIONS = [
    ("the GitHub App key is blanked for the panel", COMPOSE, _ROLE,
     _ROLE + '      BEEVERFORGE_GH_APP_KEY_CONTENT: ""\n'),
    ("the model credential is blanked for the panel", COMPOSE, _ROLE,
     _ROLE + '      CLAUDE_CODE_OAUTH_TOKEN: ""\n'),
    ("the panel's container reads no file", COMPOSE,
     "    # `tests/test_the_panel_container_is_handed_what_it_uses.py` runs both.\n"
     "    env_file:\n      - path: .env.compose\n        required: false\n", ""),
    ("the key is forwarded by name, which is empty without --env-file", COMPOSE, _ROLE,
     _ROLE + "      BEEVERFORGE_GH_APP_KEY_CONTENT: ${BEEVERFORGE_GH_APP_KEY_CONTENT:-}\n"),
]
