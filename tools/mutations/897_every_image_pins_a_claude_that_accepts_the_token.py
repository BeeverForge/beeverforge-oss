"""Every image pins a `claude` that accepts the token 2.1.309 refused (#897).

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/897_every_image_pins_a_claude_that_accepts_the_token.py

Rows 1-3 put one install site back on 2.1.309 alone. Rows 4 and 5 declare the fixtures on 2.1.309,
and on 2.1.325, one version short of the floor; both run only the floor's own test, so they are red
only if the floor holds by itself.
"""

TEST = "tests/test_every_image_pins_one_claude_current_models_accept.py"
FLOOR = TEST + "::test_the_pin_accepts_the_token_2_1_309_refused"

BASE = "docker/base-python.Dockerfile"
WORKER = "docker/worker.Dockerfile"
CLI = "tests/claude_cli_output.py"

MUTATIONS = [
    ("the box's copy stays on 2.1.309, which refuses the token", BASE,
     "RUN npm install -g @anthropic-ai/claude-code@2.1.328",
     "RUN npm install -g @anthropic-ai/claude-code@2.1.309"),

    ("the toolbox's copy stays on 2.1.309, which refuses the token", WORKER,
     "ARG HARNESS_CLAUDE=@anthropic-ai/claude-code@2.1.328",
     "ARG HARNESS_CLAUDE=@anthropic-ai/claude-code@2.1.309"),

    ("the worker's own copy stays on 2.1.309, which refuses the token", WORKER,
     "RUN npm install -g @anthropic-ai/claude-code@2.1.328",
     "RUN npm install -g @anthropic-ai/claude-code@2.1.309"),

    ("the pin goes back to 2.1.309, and only the floor can say so", CLI,
     'PINNED = "2.1.328"',
     'PINNED = "2.1.309"',
     FLOOR),

    ("the pin is 2.1.325, one version short of the floor", CLI,
     'PINNED = "2.1.328"',
     'PINNED = "2.1.325"',
     FLOOR),
]
